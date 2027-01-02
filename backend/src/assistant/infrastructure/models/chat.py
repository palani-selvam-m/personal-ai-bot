"""The model behind the answers: OpenAI, or Gemini while AI_PROVIDER=gemini."""

import time
from typing import Any

from langchain_core.exceptions import ModelAPIError, ModelError, ModelRateLimitError
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import GoogleGenerativeAIError, GoogleRateLimitError
from openai import APIConnectionError, APIError, InternalServerError, RateLimitError

from assistant.application import tracing
from assistant.application.patience import waiting
from assistant.config import Settings
from assistant.infrastructure.models import openai


class Paced(InMemoryRateLimiter):
    async def aacquire(self, *, blocking: bool = True) -> bool:
        began = time.perf_counter()
        try:
            with waiting():
                return await super().aacquire(blocking=blocking)
        finally:
            tracing.waited(time.perf_counter() - began)


# The free plan allows 15 requests a minute, for everyone together. Waiting a little is better than
# failing: at most 5 at once and 10 more over a minute.
FREE_PACE = Paced(
    requests_per_second=10 / 60, check_every_n_seconds=0.2, max_bucket_size=5
)

MODEL_ERRORS = (APIError, GoogleGenerativeAIError, ModelError)
# The limit is reached, or the service is away: the same request can work later. Never add what
# comes from the request itself, such as a text that is too long: that fails again, for money.
UNAVAILABLE = (
    RateLimitError,
    APIConnectionError,
    InternalServerError,
    ModelRateLimitError,
    ModelAPIError,
)


def with_items(schema: Any) -> Any:
    """Gemini refuses the whole request if any list does not say what it holds. Some ERP tools
    leave that out."""
    if isinstance(schema, list):
        return [with_items(part) for part in schema]
    if not isinstance(schema, dict):
        return schema
    schema = {key: with_items(value) for key, value in schema.items()}
    if schema.get("type") == "array" and not schema.get("items"):
        schema["items"] = {"type": "string"}
    return schema


class Gemini(ChatGoogleGenerativeAI):
    def bind_tools(self, tools, *args, **kwargs):
        # Copies, only for describing them: the originals are the ones that run.
        tools = [
            tool.model_copy(update={"args_schema": with_items(tool.args_schema)})
            if isinstance(tool, BaseTool) and isinstance(tool.args_schema, dict)
            else tool
            for tool in tools
        ]
        return super().bind_tools(tools, *args, **kwargs)


def missing_key(settings: Settings) -> str:
    """The name of the setting without which nothing can be answered, or ""."""
    if settings.ai_provider == "gemini":
        return "" if settings.gemini_api_key else "GEMINI_API_KEY"
    return "" if settings.openai_api_key else "OPENAI_API_KEY"


def chat_model(settings: Settings) -> BaseChatModel:
    if settings.ai_provider == "gemini":
        return Gemini(
            model=settings.gemini_model,
            api_key=settings.gemini_api_key,
            timeout=60,
            max_retries=3,
            rate_limiter=FREE_PACE,
        )
    return openai.chat_model(settings)


async def embed(settings: Settings, text: str, size: int | None = None) -> list[float] | None:
    """None while Gemini is used: its numbers cannot be compared with those already stored.

    `size`: how many numbers, if fewer than usual are wanted."""
    return None if settings.ai_provider == "gemini" else await openai.embed(settings, text, size)


def problem(error: Exception) -> str:
    if isinstance(error, APIError):
        return _unavailable(error.message)
    if isinstance(error, GoogleRateLimitError):
        return (
            "AI usage limit reached. Try again in a minute. If it still fails, "
            "the daily limit has been reached."
        )
    return _unavailable(type(error).__name__)


def _unavailable(reason: str) -> str:
    return f"The AI service is unavailable. Please try again. ({reason})"
