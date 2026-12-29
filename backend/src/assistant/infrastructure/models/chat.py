"""The model behind the answers: OpenAI, or Gemini while AI_PROVIDER=gemini."""

from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import GoogleGenerativeAIError, GoogleRateLimitError
from openai import APIError

from assistant.config import Settings
from assistant.infrastructure.models import openai

MODEL_ERRORS = (APIError, GoogleGenerativeAIError)


def missing_key(settings: Settings) -> str:
    """The name of the setting without which nothing can be answered, or ""."""
    if settings.ai_provider == "gemini":
        return "" if settings.gemini_api_key else "GEMINI_API_KEY"
    return "" if settings.openai_api_key else "OPENAI_API_KEY"


def chat_model(settings: Settings) -> BaseChatModel:
    if settings.ai_provider == "gemini":
        return ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            api_key=settings.gemini_api_key,
            timeout=60,
            max_retries=3,
        )
    return openai.chat_model(settings)


async def embed(settings: Settings, text: str) -> list[float] | None:
    """None while Gemini is used: its numbers cannot be compared with those already stored."""
    return None if settings.ai_provider == "gemini" else await openai.embed(settings, text)


def problem(error: Exception) -> str:
    if isinstance(error, APIError):
        return f"OpenAI could not answer: {error.message}"
    if isinstance(error, GoogleRateLimitError):
        return (
            "The free Gemini limit is reached. Try again in a minute. If it still fails, "
            "today's requests are used up."
        )
    return f"Gemini could not answer ({type(error).__name__})."
