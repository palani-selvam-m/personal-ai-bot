from urllib.parse import urlsplit

from fastapi import HTTPException, Request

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
        raise HTTPException(403, "Connections can only be changed on the computer running the app.")
