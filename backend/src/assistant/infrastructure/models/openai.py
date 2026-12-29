from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from assistant.config import Settings


def chat_model(settings: Settings) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.openai_model, api_key=settings.openai_api_key, use_responses_api=True
    )


async def embed(settings: Settings, text: str) -> list[float]:
    model = OpenAIEmbeddings(
        model=settings.openai_embedding_model, api_key=settings.openai_api_key, timeout=10
    )
    return await model.aembed_query(text)
