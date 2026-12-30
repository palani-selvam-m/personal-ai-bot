"""Temporal's own page, for signed-in people and only for looking.

That page has no sign-in and could stop anyone's job. So it listens on this computer alone, and
this passes on nothing but reading. It shows everyone's jobs, but only their IDs and times.
"""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser

router = APIRouter(prefix="/temporal", dependencies=[Depends(require_trusted)])

ASKED = ("accept", "accept-encoding", "if-none-match", "if-modified-since")  # never the cookies
ANSWERED = (
    "content-type",
    "content-encoding",
    "content-length",
    "cache-control",
    "etag",
    "last-modified",
    "location",
    "vary",
)
# Temporal leaves these out when its page has a path of its own. It shares our address, so it may
# load and reach nothing else.
PROTECTION = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
    "object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}



def client() -> httpx.AsyncClient:
    """One for all: the page consists of many files, and making a client is slow."""
    limits = httpx.Limits(max_keepalive_connections=0)
    return httpx.AsyncClient(
        timeout=httpx.Timeout(10, read=90), limits=limits, trust_env=False, follow_redirects=False
    )


@router.get("/{path:path}", include_in_schema=False)
async def look(path: str, request: Request, _: CurrentUser) -> StreamingResponse:
    address = request.app.state.container.scheduler.ui
    if not address:
        raise HTTPException(404, "Temporal's page is not running.")
    client = request.app.state.temporal
    url = httpx.URL(address, path=request.url.path, query=request.url.query.encode())
    headers = {name: request.headers[name] for name in ASKED if name in request.headers}
    try:
        answer = await client.send(client.build_request("GET", url, headers=headers), stream=True)
    except httpx.HTTPError as error:
        raise HTTPException(502, "Temporal's page does not answer.") from error

    kept = {name: answer.headers[name] for name in ANSWERED if name in answer.headers}
    return StreamingResponse(
        answer.aiter_raw(),
        answer.status_code,
        kept | PROTECTION,
        background=BackgroundTask(answer.aclose),
    )
