"""The built pages, served by the backend itself when the app is hosted."""

from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

HEADERS = {
    "Content-Security-Policy": "frame-ancestors 'none'; object-src 'none'; base-uri 'self'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


class Pages(StaticFiles):
    """An address such as /communication is a page of the app, so it gets index.html."""

    def __init__(self, folder: Path) -> None:
        super().__init__(directory=folder, html=True)

    async def get_response(self, path: str, scope: Scope) -> Response:
        name = path.replace("\\", "/")
        page = "." not in name.rsplit("/", 1)[-1] and not name.startswith(("api/", "a2a"))
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or not page:
                raise
            response = await super().get_response("index.html", scope)
        # The names of these files change with their content; the page itself must stay fresh.
        lasting = name.startswith("assets/")
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if lasting else "no-cache"
        )
        response.headers.update(HEADERS)
        return response
