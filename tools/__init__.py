from mcp.server.fastmcp import FastMCP
from tools.note_tools import register_note_tools
from tools.task_tools import register_task_tools


def register_all_tools(mcp: FastMCP) -> None:
    register_note_tools(mcp)
    register_task_tools(mcp)


__all__ = ["register_all_tools"]
