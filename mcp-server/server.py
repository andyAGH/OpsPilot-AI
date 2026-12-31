"""Read-only OpsPilot MCP server. stdout belongs to the protocol."""
import sys
from pathlib import Path
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "investigator-agent"))
from agent import dispatch, TOOLS

server = FastMCP("OpsPilot diagnostics")


@server.tool(description=TOOLS["http_metrics"][0])
def http_metrics() -> dict[str, str]:
    return dispatch("http_metrics")


@server.tool(description=TOOLS["pool_metrics"][0])
def pool_metrics() -> dict[str, str]:
    return dispatch("pool_metrics")


@server.tool(description=TOOLS["jdbc_errors"][0])
def jdbc_errors() -> dict[str, str]:
    return dispatch("jdbc_errors")


if __name__ == "__main__":
    server.run(transport="stdio")
