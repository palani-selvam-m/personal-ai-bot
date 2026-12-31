from dataclasses import replace

from assistant.application import tracing
from assistant.application.ports.actions import ActionRunnerPort, ActionStorePort
from assistant.domain.entities.action import Action
from assistant.domain.errors import DomainError
from assistant.domain.policies.actions import MAX_AT_ONCE


class DecideActions:
    """Carries out what the user confirmed. No model is involved from here on."""

    most = MAX_AT_ONCE

    def __init__(
        self,
        store: ActionStorePort,
        runner: ActionRunnerPort,
        tracer: tracing.Tracer | None = None,
    ) -> None:
        self._store = store
        self._runner = runner
        self._tracer = tracer or tracing.Tracer()

    async def confirm(self, ids: list[str]) -> list[Action]:
        """Returns all of them as they are now, including those that could not be claimed."""
        if len(ids) > self.most:
            raise DomainError(f"At most {self.most} can be confirmed at once.")
        with self._tracer.trace("approval", "confirm"):
            return await self._confirm(ids)

    @staticmethod
    def _called(action: Action) -> str:
        return action.decision

    async def _confirm(self, ids: list[str]) -> list[Action]:
        unlogged = {}
        async for action, outcome in self._runner.run(await self._store.claim(ids)):
            with tracing.step("change", self._called(action)) as made:
                if outcome.status != "done":
                    tracing.fail(made, outcome.status)
            try:
                await self._store.finish(action.id, outcome)
            except DomainError:
                # The change may well have been made, so the user has to hear about it.
                note = f"{outcome.result} (This could not be written to the log.)"
                unlogged[action.id] = replace(action, status=outcome.status, result=note)
        try:
            actions = await self._store.get(ids)
        except DomainError:
            if not unlogged:
                raise
            return list(unlogged.values())
        return [unlogged.get(action.id, action) for action in actions]

    async def dismiss(self, ids: list[str]) -> list[Action]:
        with self._tracer.trace("approval", "dismiss"):
            await self._store.dismiss(ids)
        return await self._store.get(ids)
