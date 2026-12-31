from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI

from assistant.application import tracing
from assistant.config import Settings


def chat_model(settings: Settings) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.openai_model, api_key=settings.openai_api_key, use_responses_api=True
    )


async def embed(settings: Settings, text: str, size: int | None = None) -> list[float]:
    # OpenAI's own client, because LangChain's does not say how many tokens were used.
    with tracing.step("ai", "embeddings") as made:
        made.provider, made.model = "openai", settings.openai_embedding_model
        async with AsyncOpenAI(api_key=settings.openai_api_key, timeout=10) as client:
            shorter = {"dimensions": size} if size else {}
            reply = await client.embeddings.create(input=[text], model=made.model, **shorter)
        made.input_tokens, made.output_tokens = reply.usage.prompt_tokens, 0
    return reply.data[0].embedding
