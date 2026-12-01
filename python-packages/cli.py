"""Command line entry point: one-shot prompt or interactive REPL."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from client import ROOT, PiSession

DEFAULT_PROMPT = "Use bash to count the .py files under python-packages, then explain the GIL in one sentence."


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pi-demo",
        description="Drive pi from Python (official RPC mode).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            '  python3 main.py "list the files here, then summarise in one sentence"\n'
            "  python3 main.py --repl\n"
            '  python3 main.py --json "count the .py files"\n'
        ),
    )
    parser.add_argument("prompt", nargs="*", help="prompt to send; omit to use the built-in example")
    parser.add_argument("--repl", action="store_true", help="interactive mode, one prompt per line")
    parser.add_argument("--persistent", action="store_true", help="keep the session file (default: --no-session)")
    parser.add_argument("--cwd", default=str(ROOT), help="working directory for the agent (default: repo root)")
    parser.add_argument("--agent-dir", default=None, help="override the agent dir (default: this repo's .pi)")
    parser.add_argument("--pi-bin", default=None, help="pi executable (default: $PI_BIN or pi on PATH)")
    parser.add_argument("--json", action="store_true", help="print one JSON line instead of streaming text")
    parser.add_argument("--quiet", action="store_true", help="only print the final answer")
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds to wait for one run")
    return parser


async def run_once(args: argparse.Namespace, text: str, session: PiSession) -> str:
    if not (args.json or args.quiet):
        print(f"\n>>> {text}\n", flush=True)
    answer = await session.prompt(text, timeout=args.timeout)
    if not (args.json or args.quiet):
        print(f"\n--- final answer (deltas were streamed above) ---\n{answer}", flush=True)
    return answer


async def run_repl(args: argparse.Namespace, session: PiSession) -> int:
    print("pi-demo REPL. Blank line or Ctrl-D exits; :quit also works.", flush=True)
    while True:
        try:
            line = await asyncio.to_thread(input, "\n> ")
        except EOFError:
            break
        text = line.strip()
        if not text or text in {":quit", ":q", "exit"}:
            break
        try:
            answer = await run_once(args, text, session)
        except Exception as error:  # noqa: BLE001 - one failure should not end the REPL
            print(f"\n[error] {error}", file=sys.stderr, flush=True)
            continue
        if args.json:
            print(json.dumps(answer, ensure_ascii=False))
    return 0


async def amain(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    session = PiSession(
        cwd=args.cwd,
        agent_dir=args.agent_dir,
        pi_bin=args.pi_bin,
        persistent=args.persistent,
        verbose=not (args.json or args.quiet),
    )

    async with session:
        if args.repl:
            return await run_repl(args, session)

        text = " ".join(args.prompt).strip() or DEFAULT_PROMPT
        answer = await run_once(args, text, session)
        if args.json:
            print(json.dumps({"text": answer}, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return asyncio.run(amain(argv))
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except Exception as error:  # noqa: BLE001 - CLI boundary
        print(f"[error] {error}", file=sys.stderr)
        return 1
