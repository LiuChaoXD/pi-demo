#!/usr/bin/env python3
"""Outermost entry point.

    python3 main.py "use bash to list this directory, then summarise in one sentence"
    python3 main.py --repl
    python3 main.py --help

Implementation lives in python-packages/:
    client.py      official pi RPC client
    cli.py         argument parsing and REPL
    doctor.py      environment check (make doctor)
    mcp_server.py  Python tools exposed to pi over MCP (started by pi itself)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "python-packages"))

import cli  # noqa: E402  (must follow the sys.path change)


if __name__ == "__main__":
    raise SystemExit(cli.main())
