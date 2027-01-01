import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.routing import Mount, Router

from assistant.application.tracing import TraceNumber
from assistant.container import Container, build_container
from assistant.domain.errors import DomainError
from assistant.infrastructure.a2a.client import ADDRESS
from assistant.infrastructure.a2a.server import routes as a2a_routes
from assistant.interfaces.http.middleware.access import Only, is_trusted
from assistant.interfaces.http.pages import Pages
from assistant.interfaces.http.routes import (
    access,
    actions,
    activity,
    admin,
    arrivals,
    ask,
    auth,
    changes,
    connections,
    conversations,
    desktop,
    events,
    health,
    jobs,
    memories,
    queue,
    requests,
    runs,
    temporal,
)
from assistant.interfaces.http.stopping import when_told_to_stop


def create_app(container: Container | None = None) -> FastAPI:
    container = container or build_container()
    trace_number = TraceNumber()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        container.trace_writer.open()
        logging.getLogger("assistant").addFilter(trace_number)
        container.scheduler.open()
        container.cleanup.open()
        container.quiet_chats.open()
        if container.settings.onboarding_enabled:
            container.gmail_push.open()
            container.keeper.open()
            container.teams_watch.open()
        if container.settings.onboarding_enabled:
            await container.orchestrator.resume()
        with when_told_to_stop(container.live.close):
            yield
        await container.run_answers.close()
        await container.gmail_push.close()
        await container.keeper.close()
        await container.teams_watch.close()
        await container.quiet_chats.close()
        await container.close_notes()
        await container.cleanup.close()
        await container.scheduler.close()
        await container.chain.close()
        await container.orchestrator.close()
        await container.network.close()
        await app.state.temporal.aclose()
        await container.trace_writer.close()
        logging.getLogger("assistant").removeFilter(trace_number)
        await container.postgres.close()
        await asyncio.to_thread(container.vault.close)

    hosted = bool(container.settings.public_url)
    docs = {"openapi_url": None} if hosted else {}  # nobody outside needs the list of addresses
    app = FastAPI(title="Autobot", lifespan=lifespan, **docs)
    app.state.container = container
    app.state.temporal = temporal.client()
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
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        logging.getLogger("assistant").exception("Request failed")
        return JSONResponse({"detail": ask.spoken(error, request)}, status_code=500)

    for module in (
        health,
        auth,
        desktop,
        connections,
        memories,
        conversations,
        actions,
        changes,
        access,
        jobs,
        ask,
        runs,
        queue,
        events,
        arrivals,
        requests,
        admin,
        activity,
        temporal,
    ):
        app.include_router(module.router, prefix="/api")
    if container.settings.onboarding_enabled:  # without sign-in there is nobody else to ask
        entrance = a2a_routes(container.orchestrator, container.passes, ADDRESS)
        app.router.routes.append(Mount("/a2a", app=Only(Router(entrance))))
        container.network.connect(app)
    if hosted:
        app.add_middleware(Only, allowed=is_trusted)
        app.router.routes.append(Mount("/", app=Pages(container.settings.pages_dir)))
    return app


app = create_app()
