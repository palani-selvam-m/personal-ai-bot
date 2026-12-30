"""What AI models cost at list price, in US dollars per million tokens.

From https://aistudio.google.com/docs/pricing and https://developers.openai.com/api/docs/pricing,
read on 2026-12-30. When a price changes, add a line with its date and keep the old one: the
cost is worked out once, when the model is used, and stored.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Price:
    model: str
    since: datetime
    input: Decimal
    output: Decimal  # thinking is paid as output
    cached: Decimal


def _price(model: str, since: str, input: str, output: str, cached: str) -> Price:
    start = datetime.fromisoformat(since).replace(tzinfo=UTC)
    return Price(model, start, Decimal(input), Decimal(output), Decimal(cached))


PRICES = [
    _price("gemini-3.5-flash-lite", "2026-01-01", "0.30", "2.50", "0.03"),
    # Up to 272,000 tokens in one request, far more than the app sends.
    _price("gpt-6-luna", "2026-01-01", "0.10", "0.50", "0.01"),
    _price("text-embedding-3-small", "2026-01-01", "0.02", "0", "0.02"),
]


def cost(
    model: str,
    at: datetime,
    input_tokens: int | None,
    output_tokens: int | None,
    cached_tokens: int | None = None,
    prices: list[Price] = PRICES,
) -> Decimal | None:
    """None when the price or the number of tokens is not known: that is not the same as free."""
    valid = [p for p in prices if p.model == model.removeprefix("models/") and p.since <= at]
    if not valid or input_tokens is None or output_tokens is None:
        return None
    price = max(valid, key=lambda p: p.since)
    cached = min(cached_tokens or 0, input_tokens)  # they are among the input tokens
    paid = (input_tokens - cached) * price.input + cached * price.cached
    return (paid + output_tokens * price.output) / MILLION
