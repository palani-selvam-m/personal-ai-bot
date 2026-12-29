from assistant.application.ports.agent import AgentPort
from assistant.domain.entities.answer import Answer, Message
from assistant.domain.errors import DomainError

MAX_HISTORY = 10


class AskAgent:
    def __init__(self, agent: AgentPort) -> None:
        self._agent = agent

    async def __call__(self, question: str, history: list[Message]) -> Answer:
        question = question.strip()
        if not question:
            raise DomainError("The question is empty.")
        return await self._agent.ask(question, history[-MAX_HISTORY:])
