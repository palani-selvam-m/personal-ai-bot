import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from assistant.container import Container, build_container
from assistant.domain.errors import DomainError
from assistant.interfaces.http.routes import ask, auth, connections, health, requests


def create_app(container: Container | None = None) -> FastAPI:
    container = container or build_container()
    app = FastAPI(title="TL Agent")
    app.state.container = container
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[container.settings.frontend_origin],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(DomainError)
    async def domain_error(_: Request, error: DomainError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, error: Exception) -> JSONResponse:
        logging.getLogger("assistant").exception("Request failed")
        return JSONResponse({"detail": f"{type(error).__name__}: {error}"}, status_code=500)

    for module in (health, auth, connections, ask, requests):
        app.include_router(module.router, prefix="/api")
    return app


app = create_app()
