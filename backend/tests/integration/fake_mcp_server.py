from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

server = FastMCP("fake")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def get_tasks(project: str) -> str:
    """List tasks of a project."""
    return f"{project}: T-1 done, T-2 pending"


@server.tool(annotations=ToolAnnotations(readOnlyHint=False))
def delete_task(task_id: str) -> str:
    """Delete a task."""
    return "deleted"


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def get_current_user() -> str:
    """Who is signed in."""
    return '{"status": "success", "data": {"full_name": "Jane Doe"}}'


server.run()
