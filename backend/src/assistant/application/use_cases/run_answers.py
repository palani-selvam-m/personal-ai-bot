"""Makes answers on the server's own time, so that a page can be closed, refreshed or cut off.

They are in the memory of this one process. What a restart cuts off is not started again by itself,
because every attempt costs AI calls: its question is shown, and the user can ask it again.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import replace

from assistant.application.ports.live import LivePort, RunPart
from assistant.application.ports.runs import RunStorePort
from assistant.domain.entities.answer import Answer, AnswerEvent, Progress, TextDelta, TextReset
from assistant.domain.entities.run import Run
from assistant.domain.errors import DomainError

AT_ONCE = 3  # answers for one user
LONGEST = 15 * 60  # seconds for one answer
KEEP = 10 * 60  # seconds after its end, for a page that was away meanwhile
log = logging.getLogger("assistant")


class RunAnswers:
    def __init__(self, live: LivePort) -> None:
        self._live = live
        self._runs: dict[str, dict[str, Run]] = {}  # by user
        self._tasks: dict[tuple[str, str], asyncio.Task] = {}
        self._closing = False

    async def start(
        self,
        user_id: str,
        run: Run,
        events: Callable[[], AsyncGenerator[AnswerEvent, None]],
        store: RunStorePort,
        explain: Callable[[Exception], str] = str,
        after: Callable[[Run], Awaitable[None]] | None = None,  # when it has ended, however
    ) -> None:
        """The page chooses the ID, so a question that arrives twice is answered once."""
        mine = self._runs.setdefault(user_id, {})
        if run.id in mine:
            return
        running = [r for r in mine.values() if r.status == "running"]
        if run.conversation_id and any(r.conversation_id == run.conversation_id for r in running):
            raise DomainError("Autobot is still answering in this chat.")
        if not self.room(user_id):
            raise DomainError(
                f"You can have up to {AT_ONCE} answers in progress. Wait for one to finish."
            )
        mine[run.id] = run
        self._live.run(user_id, run.as_it_stands())
        key = user_id, run.id
        self._tasks[key] = asyncio.create_task(
            self._make(user_id, run, events, store, explain, after)
        )
        self._tasks[key].add_done_callback(lambda _: self._tasks.pop(key, None))

    def knows(self, user_id: str, run_id: str) -> bool:
        return run_id in self._runs.get(user_id, {})

    def room(self, user_id: str) -> bool:
        """Whether this user can have one more answer written."""
        return sum(r.status == "running" for r in self._runs.get(user_id, {}).values()) < AT_ONCE

    async def _make(self, user_id, run, events, store, explain, after) -> None:
        try:
            await self._quietly(store, store.add, run)
            async with asyncio.timeout(LONGEST), aclosing(events()) as parts:
                async for part in parts:
                    self._take(user_id, run, part)
            if run.status == "running":
                raise RuntimeError("Autobot couldn't generate an answer. Please try again.")
        except asyncio.CancelledError:
            if self._closing:
                raise  # its row stays, and says after the start that it was cut off
            self._end(user_id, run, "stopped")
        except TimeoutError:
            said = "This took too long and was stopped. Please try again."
            self._end(user_id, run, "failed", said)
        except DomainError as error:
            self._end(user_id, run, "failed", str(error))
        except Exception as error:
            log.exception("Request failed")
            self._end(user_id, run, "failed", explain(error))
        await self._quietly(store, store.remove, run.id)
        if after:
            await after(run)

    def _take(self, user_id: str, run: Run, part: AnswerEvent) -> None:
        match part:
            case Progress(text):
                run.steps.append(text)
            case TextDelta(text):
                run.text += text
            case TextReset():
                run.text = ""
            case Answer():
                run.answer = part
                self._end(user_id, run, "done")
                return
        self._live.run(user_id, RunPart(run.id, part))

    def _end(self, user_id: str, run: Run, status: str, problem: str = "") -> None:
        if run.status != "running":
            return
        run.status, run.problem = status, problem
        self._live.run(user_id, run.as_it_stands())
        asyncio.get_running_loop().call_later(KEEP, self._forget, user_id, run.id)

    def _forget(self, user_id: str, run_id: str) -> None:
        mine = self._runs.get(user_id, {})
        mine.pop(run_id, None)
        if not mine:
            self._runs.pop(user_id, None)

    @staticmethod
    async def _quietly(store: RunStorePort, change: Callable[..., Awaitable], value) -> None:
        """The answer matters more than the note that it is being made."""
        if not store.configured:
            return
        try:
            await change(value)
        except DomainError as error:
            log.warning("A question under way was not noted: %s", error)

    def now(self, user_id: str) -> list[Run]:
        """Those being made and those that ended lately, as they stand at this moment."""
        return [run.as_it_stands() for run in self._runs.get(user_id, {}).values()]

    async def cut_off(self, user_id: str, store: RunStorePort) -> list[Run]:
        if not store.configured:
            return []
        try:
            left = await store.left()
        except DomainError:
            return []
        known = self._runs.get(user_id, {})
        return [replace(run, status="interrupted") for run in left if run.id not in known]

    def stop(self, user_id: str, run_id: str) -> None:
        run = self._runs.get(user_id, {}).get(run_id)
        task = self._tasks.get((user_id, run_id))
        if run and task and run.status == "running":
            task.cancel()

    async def dismiss(self, user_id: str, run_id: str, store: RunStorePort) -> None:
        """The user has seen that it was cut off. One that is being made is left alone."""
        run = self._runs.get(user_id, {}).get(run_id)
        if run and run.status == "running":
            return
        self._forget(user_id, run_id)
        await self._quietly(store, store.remove, run_id)

    async def close(self) -> None:
        self._closing = True
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
