from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

LOCAL = {"localhost", "127.0.0.1", "::1"}


def is_local(request: Request) -> bool:
    """True only for a browser on this machine talking to the app directly.

    Tunnels such as ngrok add forwarding headers and use a public host name.
    The Origin check stops other websites from changing settings on localhost.
    """
    headers = request.headers
    if "x-forwarded-for" in headers or "forwarded" in headers:
        return False
    if request.client is None or request.client.host not in LOCAL:
        return False
    if urlsplit(f"//{headers.get('host', '')}").hostname not in LOCAL:
        return False
    origin = headers.get("origin")
    return origin is None or urlsplit(origin).hostname in LOCAL


def require_local(request: Request) -> None:
    if not is_local(request):
        raise HTTPException(403, "This is only available on the computer running the app.")


class LocalOnly:
    """The same for a part of the app that has no FastAPI routes."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not is_local(Request(scope)):
            await JSONResponse({"detail": "Not available here."}, 403)(scope, receive, send)
            return
        await self._app(scope, receive, send)
