"""Expose the registered MetroPT-3 report queries to a local MCP client over stdio."""
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from report_tools import REPORT_TOOLS


def create_server():
    server = MCPServer("MetroPT-3")
    for query in REPORT_TOOLS:
        server.add_tool(query.func, name=query.name, description=query.description,
                        structured_output=True, annotations=ToolAnnotations(read_only_hint=True))
    return server


if __name__ == "__main__":
    create_server().run(transport="stdio")
