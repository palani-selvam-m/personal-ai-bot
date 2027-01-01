"""Which new messages are worth telling someone about. Decided by rules, never by a model."""

from collections.abc import Collection
from datetime import timedelta

from assistant.domain.entities.arrival import Channel, Watch

KEEP = timedelta(days=30)  # like chats
PREVIEW = 300  # characters
AT_ONCE = 100  # new messages in one look. Whoever was away for long hears of the latest

# Only for those who switch it on: Microsoft has no official way for personal accounts, so all the
# asking could get an account limited or blocked.
ONLY_IF_ASKED: frozenset[Channel] = frozenset({"teams"})

# Gmail's own names. The categories are its tabs next to the main one.
ELSEWHERE = {
    "SENT", "DRAFT", "SPAM", "TRASH",
    "CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_UPDATES", "CATEGORY_FORUMS",
}  # fmt: skip


def not_chosen(channel: Channel) -> Watch:
    """How it is for someone who has not said whether they want to hear of new messages."""
    return Watch(channel, on=channel not in ONLY_IF_ASKED)


def gmail_counts(labels: Collection[str]) -> bool:
    """Mail in the main inbox that somebody else sent."""
    return "INBOX" in labels and not ELSEWHERE & set(labels)
