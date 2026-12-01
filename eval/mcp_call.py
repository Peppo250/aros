"""Call one AROS MCP tool from the command line, through the real MCP protocol (stdio).

Useful for testing and for agents that cannot attach an MCP server directly.

    python eval/mcp_call.py list_tools
    python eval/mcp_call.py research_topic '{"topic": "graph neural networks"}'
    python eval/mcp_call.py get_synthesis_task '{"run_id": "..."}'
    python eval/mcp_call.py submit_synthesis --args-file sections.json

Prints the tool result (JSON when the tool returns JSON). Exit code 1 on a tool error.
AROS_API_URL / AROS_API_KEY are passed through to the server.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().parents[1] / "src" / "mcp" / "aros_mcp.py"


async def run(tool: str, args: dict) -> int:
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=dict(os.environ))
    async with stdio_client(params, errlog=open(os.devnull, "w")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if tool == "list_tools":
                tools = await session.list_tools()
                for t in tools.tools:
                    print(f"{t.name}: {(t.description or '').splitlines()[0]}")
                return 0
            result = await session.call_tool(tool, args)
            text = "".join(getattr(c, "text", "") for c in result.content)
            try:
                print(json.dumps(json.loads(text), indent=2, ensure_ascii=False))
            except ValueError:
                print(text)
            return 1 if result.is_error else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tool")
    ap.add_argument("args", nargs="?", default="{}", help="JSON object of tool arguments")
    ap.add_argument("--args-file", help="read the JSON arguments from a file instead")
    ns = ap.parse_args()
    raw = Path(ns.args_file).read_text(encoding="utf-8") if ns.args_file else ns.args
    return asyncio.run(run(ns.tool, json.loads(raw)))


if __name__ == "__main__":
    sys.exit(main())
