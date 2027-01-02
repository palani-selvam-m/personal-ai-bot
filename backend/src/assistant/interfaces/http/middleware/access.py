"""From where the app may be used. Who someone is, is decided by the sign-in, in current_user.py."""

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


def is_hosted(request: Request) -> bool:
    """At the address in PUBLIC_URL, and from a page of that address. Sign-in is required there."""
    public = request.app.state.container.settings.public_url
    if not public or request.headers.get("host", "").lower() != urlsplit(public).netloc.lower():
        return False
    origin = request.headers.get("origin")
    if origin is not None:
        return origin.lower() == public.lower()
    # A browser says where a change comes from. Reading and coming back from a sign-in may lack it.
    return (
        request.method in ("GET", "HEAD")
        or request.headers.get("sec-fetch-site", "same-origin") == "same-origin"
    )


def is_trusted(request: Request) -> bool:
    return is_local(request) or is_hosted(request)


def require_trusted(request: Request) -> None:
    if not is_trusted(request):
        raise HTTPException(403, "This can’t be done from here. Contact your administrator.")


class Only:
    """The same for the whole app, or a part of it that has no FastAPI routes."""

    def __init__(self, app: ASGIApp, allowed=is_local) -> None:
        self._app = app
        self._allowed = allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not self._allowed(Request(scope)):
            await JSONResponse({"detail": "Not available here."}, 403)(scope, receive, send)
            return
        await self._app(scope, receive, send)
