"""Environment check used by `make doctor`. Starts one RPC process, never calls the model."""

from __future__ import annotations

import asyncio
import sys

from client import AGENT_DIR, ROOT, PiSession


def check_agent_dir() -> bool:
    """The agent dir is this repository's .pi; everything pi needs lives there."""
    expected = [
        "settings.json",
        "auth.json",
        "models-store.json",
        "mcp.json",
        "extensions/hooks.ts",
        "skills/project-conventions/SKILL.md",
        "agents/reviewer.md",
    ]
    print(f"agent dir = {AGENT_DIR}")
    print()
    ok = True
    for relative in expected:
        exists = (AGENT_DIR / relative).exists()
        ok = ok and exists
        print(f"  {'OK ' if exists else 'MISSING'} .pi/{relative}")

    packages = sorted((AGENT_DIR / "npm" / "node_modules").glob("pi-*")) if (AGENT_DIR / "npm").exists() else []
    if packages:
        print(f"  OK  .pi/npm installed: {', '.join(p.name for p in packages)}")
    else:
        print("  MISSING .pi/npm is empty (run make extension)")
        ok = False
    return ok


def check_repo() -> bool:
    print("\nrepository:")
    has_main = (ROOT / "main.py").exists()
    has_pkg = (ROOT / "python-packages").is_dir()
    print(f"  {'OK ' if has_main else 'MISSING'} main.py")
    print(f"  {'OK ' if has_pkg else 'MISSING'} python-packages/")
    return has_main and has_pkg


async def check_rpc() -> bool:
    try:
        async with PiSession(verbose=False) as session:
            state = await session.state()
            model = state.get("model") or {}
            label = f"{model.get('provider')}/{model.get('id')}" if model else "(none selected)"
            print("\nRPC:")
            print(f"  OK  pi started, model={label} thinking={state.get('thinkingLevel')}")
            commands = await session.commands()
            has_subagents = any(c.get("name") == "subagents" for c in commands)
            print(f"  {'OK ' if has_subagents else 'MISSING'} pi-subagents ({len(commands)} commands)")
            return True
    except Exception as error:  # noqa: BLE001 - doctor only reports
        print(f"\nRPC:\n  FAILED {error}")
        return False


def main() -> int:
    print(f"python    : {sys.executable}")
    print()
    results = [check_agent_dir(), check_repo(), asyncio.run(check_rpc())]
    print()
    if all(results):
        print('All set. Try: make run PROMPT="list the files in this directory"')
        return 0
    print("Something is missing. Run make install.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
