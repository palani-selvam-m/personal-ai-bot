"""The A2A entrance. It only finds out who is asking and passes the question to the orchestrator.

The kit keeps unfinished work in memory, so it is used for the messages alone: a question that
waits is a row in our database.
"""

import uuid

from a2a.auth.user import User
from a2a.server.context import ServerCallContext
from a2a.server.request_handlers.request_handler import RequestHandler
from a2a.server.request_handlers.response_helpers import agent_card_to_dict
from a2a.server.routes.common import DefaultServerCallContextBuilder
from a2a.server.routes.rest_routes import create_rest_routes
from a2a.types import a2a_pb2 as a2a
from a2a.utils.errors import InvalidRequestError, TaskNotFoundError, UnsupportedOperationError
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import BaseRoute, Route

from assistant.application.use_cases.orchestrator import Orchestrator
from assistant.domain.errors import DomainError
from assistant.infrastructure.a2a.messages import as_task, card, read_question, read_until
from assistant.infrastructure.a2a.passes import Passes

CARD = "/{bot_id}/.well-known/agent-card.json"


class PassHolder(User):
    """Not yet known to be anyone: which bot the pass is for shows only later in the call."""

    def __init__(self, given: str) -> None:
        self.given = given

    @property
    def is_authenticated(self) -> bool:
        return False

    @property
    def user_name(self) -> str:
        return ""


class _Context(DefaultServerCallContextBuilder):
    def build_user(self, request: Request) -> User:
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        return PassHolder(given if scheme.lower() == "bearer" else "")


class Entrance(RequestHandler):
    def __init__(self, orchestrator: Orchestrator, passes: Passes) -> None:
        self._orchestrator = orchestrator
        self._passes = passes

    async def _caller(self, context: ServerCallContext) -> str:
        return (await self._read(context))[0]

    async def _read(self, context: ServerCallContext) -> tuple[str, str]:
        requester, leg = await self._passes.read(context.user.given, context.tenant)
        if not requester:
            raise InvalidRequestError(message="The pass is missing, used up or not for this bot.")
        return requester, leg

    async def on_message_send(
        self, params: a2a.SendMessageRequest, context: ServerCallContext
    ) -> a2a.Task:
        requester, leg = await self._read(context)
        text, wanted, topics = read_question(params.message)
        try:
            if topics is None:
                reply = await self._orchestrator.ask(requester, context.tenant, text, leg, wanted)
            else:
                reply = await self._orchestrator.ask_owner(
                    requester, context.tenant, text, topics, params.message.message_id, leg,
                    wanted, read_until(params.message),
                )  # fmt: skip
        except DomainError as error:
            raise InvalidRequestError(message=str(error)) from error
        return as_task(reply, str(uuid.uuid4()))

    async def on_get_task(self, params: a2a.GetTaskRequest, context: ServerCallContext) -> a2a.Task:
        return await self._task(await self._caller(context), context.tenant, params.id)

    async def on_cancel_task(
        self, params: a2a.CancelTaskRequest, context: ServerCallContext
    ) -> a2a.Task:
        """The asker needs it no more. An answer they have picked up is deleted this way too."""
        requester = await self._caller(context)
        await self._task(requester, context.tenant, params.id)
        await self._orchestrator.withdraw(requester, params.id)
        return await self._task(requester, context.tenant, params.id)

    async def _task(self, requester: str, bot_id: str, task_id: str) -> a2a.Task:
        try:
            reply = await self._orchestrator.standing(requester, bot_id, task_id)
        except DomainError as error:
            raise InvalidRequestError(message=str(error)) from error
        if reply is None:
            raise TaskNotFoundError()
        return as_task(reply, task_id)

    # What our bots do not offer

    async def on_list_tasks(self, params, context):
        raise UnsupportedOperationError()

    async def on_message_send_stream(self, params, context):
        raise UnsupportedOperationError()
        yield

    async def on_subscribe_to_task(self, params, context):
        raise UnsupportedOperationError()
        yield

    async def on_create_task_push_notification_config(self, params, context):
        raise UnsupportedOperationError()

    async def on_get_task_push_notification_config(self, params, context):
        raise UnsupportedOperationError()

    async def on_list_task_push_notification_configs(self, params, context):
        raise UnsupportedOperationError()

    async def on_delete_task_push_notification_config(self, params, context):
        raise UnsupportedOperationError()

    async def on_get_extended_agent_card(self, params, context):
        raise UnsupportedOperationError()


def routes(orchestrator: Orchestrator, passes: Passes, address: str) -> list[BaseRoute]:
    async def agent_card(request: Request) -> JSONResponse:
        return JSONResponse(agent_card_to_dict(card(request.path_params["bot_id"], address)))

    return [
        Route(CARD, agent_card),
        *create_rest_routes(Entrance(orchestrator, passes), _Context()),
    ]
