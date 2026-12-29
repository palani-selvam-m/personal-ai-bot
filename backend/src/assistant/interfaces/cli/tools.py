"""List every tool of the configured MCP servers, to fill in the allow-lists.

    python -m assistant.interfaces.cli.tools
"""

import asyncio

from assistant.container import build_container


async def main() -> None:
    mcp = build_container().mcp
    if not mcp.configured:
        print("No MCP server is configured in .env.")
    for server in mcp.configured:
        print(f"\n== {server}")
        try:
            for tool in await mcp.all_tools(server):
                summary = (tool.description or "").strip().split("\n")[0]
                print(f"{tool.name}: {summary[:100]}")
        except Exception as error:
            print(f"failed: {error}")


if __name__ == "__main__":
    asyncio.run(main())
