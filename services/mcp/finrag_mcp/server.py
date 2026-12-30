"""MCP server entry point. Tools will be registered in the implementation phase."""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("FINRAG Financial Research")


@mcp.tool()
def finrag_status() -> dict[str, str]:
    """Return the basic status of the FINRAG research tool service."""
    return {
        "service": "finrag-mcp",
        "status": "scaffold",
        "message": "Research tools have not been registered yet.",
    }
