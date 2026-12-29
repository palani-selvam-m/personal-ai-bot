"""Plain words for the technical failures a user can act on."""

MESSAGES = {
    "McpError": "The connector stopped unexpectedly. Check that it is installed.",
    "FileNotFoundError": "A program it needs was not found. Check the installation.",
    "ConnectError": "Could not connect. Check the address and the internet connection.",
}


def explain(error: BaseException) -> str:
    """The MCP client wraps failures in exception groups, so the real one is looked for."""
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    name = type(error).__name__
    return MESSAGES.get(name) or str(error)[:300] or name
