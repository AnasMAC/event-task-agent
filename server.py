import os
from mcp.server.fastmcp import FastMCP
from db import init_db
from tools import register_all_tools

init_db()
mcp = FastMCP("task-agent")
register_all_tools(mcp)

if __name__ == "__main__":
    transport = os.getenv("MCP_TRANSPORT", "stdio").lower()
    mcp.run(transport=transport)
