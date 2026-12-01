---
name: project-conventions
description: This repository's conventions for the Python-to-pi setup. Use when editing src/pi_client.py, src/mcp_server.py, or .pi/agent/extensions/hooks.ts, or when adding tools, hooks, or subagents.
---

# Project conventions

This repo drives pi (the TypeScript coding agent) from Python. Control flow lives in JS inside
pi's process; data access lives in Python. No custom bridge protocol: Python speaks pi's official
RPC mode.

## Layout

- `src/pi_client.py` — Python entry point. Spawns `pi --mode rpc`, speaks JSONL, prints events.
  Process management and protocol only: no agent logic, no business rules.
- `.pi/agent/extensions/hooks.ts` — every hook. pi loads it with jiti at startup, no build step.
  Return `undefined` to leave pi's default behaviour alone.
- `src/mcp_server.py` — Python tools exposed over MCP. Business logic only, no protocol code.
- `.pi/agent/mcp.json` — tells pi how to start the MCP server (`exposure: "direct"`).
- `.pi/agent/settings.json` — `packages` list (currently `npm:pi-subagents`).
- `.pi/skills/*/SKILL.md` — project skills, discovered automatically.

## Rules

- Never reimplement a pi built-in tool (read/bash/edit/write) in Python. Use pi's.
- Hooks belong in `.pi/agent/extensions/`, not behind a cross-process call. A hook that needs
  Python logic is a sign the logic belongs in an MCP tool the model calls.
- Protocol notes for `pi_client.py`: split stdout on LF only (JSON strings may contain U+2028),
  keep stdout for protocol records and log to stderr, answer every `extension_ui_request` dialog
  with `{"cancelled": true}` so pi never blocks waiting for input.
- A `prompt` response means "accepted", not "finished". Wait for `agent_settled`, then call
  `get_last_assistant_text`.
- After editing a `.py` file run `.venv/bin/python -m py_compile <file>`. `hooks.ts` needs no build.

## Running

```bash
python3 src/pi_client.py "<prompt>"        # uses .pi/agent as the agent dir
python3 src/pi_client.py --persistent "…"  # keep the session file
```
