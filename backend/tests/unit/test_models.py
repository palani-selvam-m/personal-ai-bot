"""Which model answers. Nothing here reaches one."""

import asyncio

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import (
    ChatGoogleGenerativeAIError,
    GoogleRateLimitError,
)
from langchain_openai import ChatOpenAI

from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.nodes import supervise
from assistant.infrastructure.models.chat import chat_model, embed, missing_key, problem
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


def test_texts_are_not_compared_with_other_numbers():
    assert asyncio.run(embed(settings(**GEMINI), "a fact")) is None


def test_errors_say_what_to_do_and_no_details():
    assert "in a minute" in problem(GoogleRateLimitError("quota for project 123"))
    assert "123" not in problem(ChatGoogleGenerativeAIError("project 123"))


@pytest.mark.parametrize("error", [GoogleRateLimitError("x"), ChatGoogleGenerativeAIError("x")])
def test_a_refusal_by_gemini_reaches_the_user_as_a_sentence(ask, error):  # noqa: F811
    with pytest.raises(DomainError, match="Gemini"):
        ask(error)
