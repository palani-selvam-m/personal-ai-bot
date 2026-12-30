import logging
from dataclasses import replace

from langgraph.config import get_stream_writer

from assistant.application.use_cases.ask_people import NOBODY, AskPeople, PeopleQuestion
from assistant.config import Settings
from assistant.domain.entities.answer import Progress, Source
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent import pass_on
from assistant.infrastructure.agent.state import AgentState, Finding, findings_text

COLLEAGUE = "colleague"
log = logging.getLogger("assistant")


class ColleaguesNode:
    """Has other people's assistants asked. Whom, and what they may say, is decided elsewhere."""

    def __init__(self, settings: Settings, ask_people: AskPeople | None) -> None:
        self._settings = settings
        self._ask_people = ask_people

    async def __call__(self, state: AgentState) -> AgentState:
        send = get_stream_writer()
        questions = state.get("people") or []
        if later := state.get("ask_later"):
            send(Progress("Checking what is still missing"))
            questions = [await self._missing(item, state["findings"]) for item in later]
        if tell := state.get("tell"):
            told = await self._prepare(tell)
            if not questions:
                return {"ask_later": [], **told}
        else:
            told = {"findings": [], "jobs": []}
        try:
            asked = await self._ask_people(questions, lambda text: send(Progress(text)))
        except Exception as error:
            warning = f"Other people's assistants could not be asked: {error}"
            return {"ask_later": [], **told, "warnings": [warning]}
        return {
            "ask_later": [],
            "findings": [
                *told["findings"],
                *({"specialist": s.who, "task": s.question, "text": s.text} for s in asked.said),
            ],
            "jobs": [*told["jobs"], *asked.jobs],
            "sources": [
                Source(COLLEAGUE, f"Asked {s.who}'s assistant", s.question)
                for s in asked.said
                if s.reached
            ],
            "warnings": asked.warnings,
        }

    async def _prepare(self, tell: list) -> AgentState:
        """A card with a message for people the user named. Nothing is sent."""
        findings, jobs = [], []
        for message, people in tell:
            try:
                prepared = await self._ask_people.prepare(message, people)
                text = prepared.text
                jobs += [prepared.job] if prepared.job else []
            except DomainError as error:
                text = f"Nothing was prepared. {error}"
            findings.append({"specialist": NOBODY, "task": f"tell them: {message}", "text": text})
        return {"findings": findings, "jobs": jobs}

    async def _missing(self, item: PeopleQuestion, findings: list[Finding]) -> PeopleQuestion:
        """Only what the user's own sources left open, and what is meant for this person anyway.
        If they told nothing, or that cannot be judged, all of it."""
        if item.team:  # what the user can see is no reason to leave out what each of them says
            return item
        found = findings_text(findings)
        try:
            checked = await pass_on.review(self._settings, item.question, found, own=False)
        except Exception as error:
            log.warning("What is missing could not be told: %s", type(error).__name__)
            return replace(item, wanted="")
        open_ = [*checked.open, *checked.unsure]
        if not checked.facts or not open_:
            return replace(item, wanted="")
        parts = dict.fromkeys([*item.wanted.splitlines(), *(f"- {part}" for part in open_)])
        return replace(item, wanted="\n".join(parts))
