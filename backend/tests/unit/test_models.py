"""Which model answers. Nothing here reaches one."""

import asyncio

import openai
import pytest
from langchain_core.tools import StructuredTool
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai import chat_models as google
from langchain_google_genai.chat_models import (
    ChatGoogleGenerativeAIError,
    GoogleRateLimitError,
)
from langchain_openai import ChatOpenAI

from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.nodes import supervise
from assistant.infrastructure.models.chat import (
    MODEL_ERRORS,
    UNAVAILABLE,
    chat_model,
    embed,
    missing_key,
    problem,
)
from tests.unit.test_agent_graph import ask  # noqa: F401  (a fixture)

GEMINI = {"ai_provider": "gemini", "gemini_api_key": "test"}


def settings(**values):
    return Settings(_env_file=None, **{"openai_api_key": "test", **values})


def test_one_setting_decides_who_answers():
    assert isinstance(chat_model(settings()), ChatOpenAI)
    model = chat_model(settings(**GEMINI))
    assert isinstance(model, ChatGoogleGenerativeAI)
    assert "flash-lite" in model.model


def test_the_missing_key_is_named():
    assert missing_key(settings()) == ""
    assert missing_key(settings(ai_provider="gemini", gemini_api_key="")) == "GEMINI_API_KEY"
    assert missing_key(settings(openai_api_key="")) == "OPENAI_API_KEY"


def test_gemini_accepts_the_plan_with_everything_in_it():
    schema = supervise.plan_schema(["mail", "erp", "teams"], ["1"], True, True, True, True)
    chat_model(settings(**GEMINI)).with_structured_output(schema)


def test_gemini_is_told_what_every_list_holds():
    """As the ERP describes `or_filters`: without this, Gemini refuses every ERP question."""
    schema = {
        "type": "object",
        "properties": {
            "or_filters": {"type": "array", "items": {"type": "array"}},
            "fields": {"type": "array", "items": {"type": "integer"}},
        },
    }

    async def run(**args):
        return args

    tool = StructuredTool(name="get_list", description="x", args_schema=schema, coroutine=run)
    bound = chat_model(settings(**GEMINI)).bind_tools([tool]).kwargs["tools"][0]
    found = bound["function"]["parameters"]["properties"]
    assert found["or_filters"]["items"]["items"] == {"type": "string"}
    assert found["fields"]["items"] == {"type": "integer"}
    assert "items" not in tool.args_schema["properties"]["or_filters"]["items"]


def test_texts_are_not_compared_with_other_numbers():
    assert asyncio.run(embed(settings(**GEMINI), "a fact")) is None


def test_errors_say_what_to_do_and_no_details():
    assert "in a minute" in problem(GoogleRateLimitError("quota for project 123"))
    assert "123" not in problem(ChatGoogleGenerativeAIError("project 123"))


@pytest.mark.parametrize("error", [GoogleRateLimitError("x"), ChatGoogleGenerativeAIError("x")])
def test_a_refusal_by_gemini_reaches_the_user_as_a_sentence(ask, error):  # noqa: F811
    with pytest.raises(DomainError, match="Gemini"):
        ask(error)


def test_only_an_unavailable_model_counts_as_busy():
    """What comes from the request itself, such as its length, must not be tried again."""
    away = (
        GoogleRateLimitError,
        google.GoogleConnectionError,
        google.GoogleTimeoutError,
        google.GoogleAPIError,
        openai.RateLimitError,
        openai.APITimeoutError,
        openai.InternalServerError,
    )
    lasting = (
        google.GoogleContextOverflowError,
        google.GoogleInteractionsContextOverflowError,
        google.GoogleInvalidRequestError,
        google.GoogleAuthenticationError,
        openai.BadRequestError,
        openai.AuthenticationError,
    )
    assert all(issubclass(e, UNAVAILABLE) and issubclass(e, MODEL_ERRORS) for e in away)
    assert all(issubclass(e, MODEL_ERRORS) and not issubclass(e, UNAVAILABLE) for e in lasting)
