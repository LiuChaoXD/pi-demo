"""Official pi RPC client.

Architecture (control plane in JS, data plane in Python):

    main.py
      └─ PiSession
           └─ spawn: pi --mode rpc --no-session
                ├─ .pi/extensions/hooks.ts                     hooks (inside pi)
                ├─ .pi/mcp.json -> python-packages/mcp_server.py
                └─ AgentSession (official agent loop, tools, sessions)

Protocol notes (docs/rpc.md, docs/json.md, docs/rpc-commands.md):
  - commands go to stdin; stdout carries two record kinds: response (with id) and session events (no id)
  - a command response means "accepted", not "finished"; completion is the agent_settled event
  - split records on LF only; a generic line reader is wrong (JSON strings may contain U+2028/U+2029)
  - stdout is reserved for protocol records, diagnostics go to stderr
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]  # python-packages/ -> repository root
# The project's .pi doubles as the agent dir: settings, credentials, model store,
# extensions, MCP config, packages and sessions all live there.
AGENT_DIR = ROOT / ".pi"


class PiRpcError(RuntimeError):
    """A pi command response with success=false."""


class PiSession:
    """One pi RPC subprocess = one session."""

    def __init__(
        self,
        *,
        cwd: str | Path | None = None,
        agent_dir: str | Path | None = None,
        pi_bin: str | None = None,
        persistent: bool = False,
        verbose: bool = True,
    ) -> None:
        self.cwd = Path(cwd).resolve() if cwd is not None else ROOT
        # Default to the project's .pi so ~/.pi/agent is never touched.
        self.agent_dir = Path(agent_dir).expanduser().resolve() if agent_dir is not None else AGENT_DIR
        self.pi_bin = pi_bin or os.environ.get("PI_BIN") or "pi"
        self.persistent = persistent
        self.verbose = verbose

        self._process: asyncio.subprocess.Process | None = None
        self._next_id = 0
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._settled: asyncio.Future[None] | None = None
        self._tasks: list[asyncio.Task[None]] = []

    # ---------------------------------------------------------------- lifecycle

    async def __aenter__(self) -> "PiSession":
        await self.start()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    async def start(self) -> None:
        executable = shutil.which(self.pi_bin)
        if executable is None:
            raise RuntimeError(f"pi binary not found: {self.pi_bin} (install pi or pass --pi-bin)")

        env = dict(os.environ)
        if self.agent_dir is not None:
            env["PI_CODING_AGENT_DIR"] = str(self.agent_dir)

        command = [executable, "--mode", "rpc"]
        if not self.persistent:
            command.append("--no-session")

        self._process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(self.cwd),
            env=env,
        )
        self._tasks = [
            asyncio.create_task(self._read_stdout()),
            asyncio.create_task(self._read_stderr()),
        ]

    async def close(self) -> None:
        process = self._process
        if process is None:
            return

        try:
            await self._request("abort", timeout=10)
        except Exception:
            pass

        if process.stdin is not None and not process.stdin.is_closing():
            process.stdin.close()

        try:
            await asyncio.wait_for(process.wait(), timeout=10)
        except asyncio.TimeoutError:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                process.kill()

        for task in self._tasks:
            task.cancel()
        self._process = None

    # ---------------------------------------------------------------- public API

    async def prompt(self, text: str, *, timeout: float = 600) -> str:
        """Run one full run and return the final assistant text (deltas already streamed)."""
        if self._process is None:
            await self.start()

        # Create the future before sending: the event can arrive before the response.
        self._settled = asyncio.get_running_loop().create_future()

        data = await self._request("prompt", timeout=60, message=text)
        if data.get("disposition") == "handled":
            return ""  # an extension command or input hook consumed it, no run starts

        try:
            await asyncio.wait_for(asyncio.shield(self._settled), timeout=timeout)
        except asyncio.TimeoutError:
            await self._request("abort", timeout=10)
            raise TimeoutError(f"pi did not settle within {timeout:.0f}s") from None

        final = await self._request("get_last_assistant_text", timeout=30)
        return final.get("text") or ""

    async def state(self) -> dict[str, Any]:
        return await self._request("get_state", timeout=30)

    async def commands(self) -> list[dict[str, Any]]:
        data = await self._request("get_commands", timeout=30)
        return data.get("commands") or []

    # ---------------------------------------------------------------- protocol

    async def _request(self, command: str, *, timeout: float = 30, **fields: Any) -> dict[str, Any]:
        process = self._process
        if process is None or process.stdin is None:
            raise RuntimeError("pi subprocess is not running")

        self._next_id += 1
        request_id = f"req-{self._next_id}"
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future

        payload: dict[str, Any] = {"id": request_id, "type": command}
        for key, value in fields.items():
            if value is not None:
                payload[key] = value

        await self._send(payload)

        try:
            return await asyncio.wait_for(future, timeout=timeout)
        finally:
            self._pending.pop(request_id, None)

    async def _send(self, payload: dict[str, Any]) -> None:
        process = self._process
        if process is None or process.stdin is None:
            return
        process.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())
        await process.stdin.drain()

    async def _read_stdout(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        buffer = b""
        while True:
            chunk = await self._process.stdout.read(65536)
            if not chunk:
                break
            buffer += chunk
            # Split on LF only (docs/json.md: a generic line reader would also split on U+2028/U+2029)
            while b"\n" in buffer:
                raw, buffer = buffer.split(b"\n", 1)
                line = raw.rstrip(b"\r").decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    self._log(f"[non-JSON stdout] {line[:200]}")
                    continue
                self._handle_record(record)

    async def _read_stderr(self) -> None:
        assert self._process is not None and self._process.stderr is not None
        async for raw in self._process.stderr:
            line = raw.decode("utf-8", errors="replace").rstrip()
            if line:
                self._log(line)

    def _handle_record(self, record: dict[str, Any]) -> None:
        kind = record.get("type")

        if kind == "response":
            request_id = record.get("id")
            future = self._pending.get(request_id) if isinstance(request_id, str) else None
            if future is None or future.done():
                return
            if record.get("success") is False:
                message = record.get("error") or record.get("message") or "command failed"
                future.set_exception(PiRpcError(f"{record.get('command')}: {message}"))
            else:
                future.set_result(record.get("data") or {})
            return

        if kind == "extension_ui_request":
            asyncio.create_task(self._handle_ui_request(record))
            return

        self._handle_event(record)

    def _handle_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")

        if kind == "message_update":
            inner = event.get("assistantMessageEvent") or {}
            if inner.get("type") == "text_delta" and self.verbose:
                sys.stdout.write(inner.get("delta", ""))
                sys.stdout.flush()
            return

        if kind == "tool_execution_start":
            self._log(f"\n[tool] {event.get('toolName')}")
            return

        if kind == "tool_execution_end":
            state = "error" if event.get("isError") else "ok"
            self._log(f"[tool {state}] {event.get('toolName')}")
            return

        if kind == "agent_end":
            if event.get("willRetry"):
                self._log("[agent_end] will retry automatically")
            return

        if kind == "agent_settled":
            if event.get("aborted"):
                self._log("[agent_settled] aborted")
            if self._settled is not None and not self._settled.done():
                self._settled.set_result(None)
            return

        if kind == "auto_retry_start":
            self._log(f"[retry] attempt {event.get('attempt')} in {event.get('delayMs')}ms")
            return

        if kind == "compaction_start":
            self._log(f"[compact] started ({event.get('reason')})")

    async def _handle_ui_request(self, record: dict[str, Any]) -> None:
        """Headless client: print notifications, cancel every dialog so pi never blocks."""
        method = record.get("method")
        if method == "notify":
            self._log(f"[pi] {record.get('message')}")
            return
        if method in {"select", "confirm", "input", "editor"}:
            self._log(f"[ui] {method} cancelled (headless): {record.get('title')}")
            await self._send({"type": "extension_ui_response", "id": record.get("id"), "cancelled": True})
            return
        if method in {"setStatus", "setWidget", "setTitle", "set_editor_text"}:
            return

    def _log(self, text: str) -> None:
        if self.verbose:
            print(text, file=sys.stderr, flush=True)
