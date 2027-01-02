from dataclasses import replace

from assistant.application import tracing
from assistant.application.ports.actions import ActionRunnerPort, ActionStorePort
from assistant.domain.entities.action import Action
from assistant.domain.errors import DomainError
from assistant.domain.policies.actions import MAX_AT_ONCE

CHECKED = "You looked there yourself: it was done."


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

    async def settle(self, ids: list[str]) -> list[Action]:
        """It was unclear whether these were done, and the user found out that they were."""
        with self._tracer.trace("approval", "settle"):
            await self._store.settle(ids, CHECKED)
        return await self._store.get(ids)

    async def reopen(self, ids: list[str]) -> list[Action]:
        """It failed or was unclear, and the user wants it again. Nothing is done here: the card
        waits for a click of its own, so that one click can never do a thing twice."""
        with self._tracer.trace("approval", "reopen"):
            await self._store.reopen(ids)
        return await self._store.get(ids)
