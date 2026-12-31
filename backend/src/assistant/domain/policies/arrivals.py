"""Which new messages are worth telling someone about. Decided by rules, never by a model."""

from collections.abc import Collection
from datetime import timedelta

KEEP = timedelta(days=30)  # like chats
PREVIEW = 300  # characters
AT_ONCE = 100  # new messages in one look. Whoever was away for long hears of the latest

# Gmail's own names. The categories are its tabs next to the main one.
ELSEWHERE = {
    "SENT", "DRAFT", "SPAM", "TRASH",
    "CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "CATEGORY_UPDATES", "CATEGORY_FORUMS",
}  # fmt: skip


def gmail_counts(labels: Collection[str]) -> bool:
    """Mail in the main inbox that somebody else sent."""
    return "INBOX" in labels and not ELSEWHERE & set(labels)
