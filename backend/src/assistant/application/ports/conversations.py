from typing import Protocol

from assistant.domain.entities.answer import Message
from assistant.domain.entities.conversation import Conversation, SavedMessage


class ConversationPort(Protocol):
    """One user's past chats. Implementations delete them some time after their last message."""

    @property
    def configured(self) -> bool: ...

    async def all(self) -> list[Conversation]: ...

    async def messages(self, conversation_id: str) -> list[SavedMessage]: ...

    async def said(self, conversation_id: str) -> list[Message]:
        """Only the latest texts, oldest first. Empty for a new chat."""
        ...

    async def append(self, conversation_id: str, messages: list[SavedMessage]) -> None:
        """Adds to the conversation, starting it if it is new."""
        ...

    async def rename(self, conversation_id: str, title: str) -> None:
        """Gives it a title of the user's own, which later messages leave as it is."""

    async def delete(self, conversation_id: str) -> None: ...
