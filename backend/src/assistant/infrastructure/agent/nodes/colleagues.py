from langgraph.config import get_stream_writer

from assistant.application.use_cases.ask_people import AskPeople
from assistant.domain.entities.answer import Progress, Source
from assistant.infrastructure.agent.state import AgentState

COLLEAGUE = "colleague"


class ColleaguesNode:
    """Has other people's assistants asked. Whom, and what they may say, is decided elsewhere."""

    def __init__(self, ask_people: AskPeople | None) -> None:
        self._ask_people = ask_people

    async def __call__(self, state: AgentState) -> AgentState:
        send = get_stream_writer()
        try:
            asked = await self._ask_people(state["people"], lambda text: send(Progress(text)))
        except Exception as error:
            return {"warnings": [f"Other people's assistants could not be asked: {error}"]}
        return {
            "findings": [
                {"specialist": s.who, "task": s.question, "text": s.text} for s in asked.said
            ],
            "jobs": asked.jobs,
            "sources": [
                Source(COLLEAGUE, f"Asked {s.who}'s assistant", s.question)
                for s in asked.said
                if s.reached
            ],
            "warnings": asked.warnings,
        }
