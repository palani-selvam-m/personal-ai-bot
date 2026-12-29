from mcp.server.fastmcp import FastMCP

server = FastMCP("fake")


@server.tool()
def get_tasks(project: str) -> str:
    """List tasks of a project."""
    return f"{project}: T-1 done, T-2 pending"


@server.tool()
def delete_task(task_id: str) -> str:
    """Delete a task."""
    return "deleted"


server.run()
