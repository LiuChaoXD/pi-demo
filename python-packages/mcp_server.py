"""A minimal MCP server: expose plain Python functions as pi tools.

The split is clean:
  - protocol (initialize / tools/list / tools/call), JSON Schema generation,
    concurrency, cancellation and timeouts are handled by the mcp SDK;
  - you only write business functions and return ordinary Python values.

Run by pi through .pi/mcp.json in stdio mode:

    .venv/bin/python python-packages/mcp_server.py

You can also probe it by hand:

    echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}' \
      | .venv/bin/python python-packages/mcp_server.py
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

server = MCPServer(
    name="pydemo",
    instructions="Small Python toolkit: text statistics plus an in-process memory that survives tool calls.",
)

# An MCP server is a long-lived process: this dict survives across tools/call.
# It is scoped to one connection, so a new pi session starts with an empty memory.
_MEMORY: dict[str, str] = {}


@server.tool(description="Count characters, words and lines in a piece of text. Pure computation, no side effects.")
def text_stats(text: str) -> dict[str, int]:
    return {
        "characters": len(text),
        "words": len(text.split()),
        "lines": len(text.splitlines()),
    }


@server.tool(description="Store a key/value pair in the process memory and report how many entries exist.")
def remember(key: str, value: str) -> str:
    _MEMORY[key] = value
    return f"remembered {key}={value} ({len(_MEMORY)} entries)"


@server.tool(description="Look up a value previously stored with remember.")
def recall(key: str) -> str:
    if key not in _MEMORY:
        return f"no memory named {key}; stored keys: {sorted(_MEMORY) or 'none'}"
    return _MEMORY[key]


@server.tool(description="List every key currently in memory (demonstrates a tool without parameters).")
def memory_keys() -> list[str]:
    return sorted(_MEMORY)


if __name__ == "__main__":
    server.run("stdio")
