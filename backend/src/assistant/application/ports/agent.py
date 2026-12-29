from typing import Protocol

from assistant.domain.entities.answer import Answer, Message


class AgentPort(Protocol):
    async def ask(self, question: str, history: list[Message]) -> Answer: ...
