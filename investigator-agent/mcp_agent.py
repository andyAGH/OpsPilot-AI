"""Run from repo root with .venv/Scripts/python.exe investigator-agent/mcp_agent.py"""
import argparse
import json
from pathlib import Path
import sys
import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import agent

SERVER = Path(__file__).resolve().parents[1] / "mcp-server" / "server.py"


async def main(mode):
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        with anyio.fail_after(15):
            await session.initialize()
            tools = (await session.list_tools()).tools
        catalog = {t.name: t.description for t in tools}
        expected = {name: spec[0] for name, spec in agent.TOOLS.items()}
        if catalog != expected or any(t.inputSchema.get("properties") for t in tools):
            raise ValueError("Unexpected tool catalog")
        for name, description in catalog.items():
            print(f"{name}: {description}")
        if mode == "list":
            return

        async def call(name):
            if name not in catalog:
                raise ValueError("Denied")
            with anyio.fail_after(5):
                result = await session.call_tool(name, arguments={})
            data = result.structuredContent
            if result.isError or not isinstance(data, dict) or not set(data) <= set(agent.TOOLS[name][2]):
                raise ValueError("Invalid MCP result")
            if not all(isinstance(v, str) and len(v) < 512 for v in data.values()):
                raise ValueError("Invalid evidence")
            return data

        if mode == "check":
            for name in catalog:
                print(name, await call(name))
            return

        if mode in ("graph", "rag"):
            from investigation_graph import run
            print(json.dumps(await run(call, catalog, use_memory=mode == "rag"), indent=2))
            return

        # Keep stdio responsive while the synchronous Qwen loop runs in a worker.
        def investigate():
            return agent.run(read=lambda name: anyio.from_thread.run(call, name))

        report = await anyio.to_thread.run_sync(investigate)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["list", "check", "run", "graph", "rag"], default="run", nargs="?")
    anyio.run(main, parser.parse_args().mode)
