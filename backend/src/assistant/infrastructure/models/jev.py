import httpx

from assistant.application import tracing

URL = "https://api.typesafe.ai/v1/systemone"
THRESHOLD = 0.3  # low on purpose: a missed source is worse than an extra one

DESCRIPTIONS = {
    "gmail": "emails, client communication, commitments, approvals, invoices sent by mail",
    "outlook": "emails, client communication, commitments, approvals, invoices sent by mail",
    "erp": "projects, tasks, assignments, status, pending items, invoices, customers",
    "teams": "team chat messages, follow-ups, employee updates, discussions",
}


class JevRouter:
    """Asks Jev how well each choice fits a question: sources, or people."""

    def __init__(
        self, api_key: str, model: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    async def choose(self, question: str, sources: list[str]) -> list[str]:
        scores = await self.score(
            question,
            {
                name: "Would this source help answer the question? "
                f"The {name} source holds: {DESCRIPTIONS[name]}."
                for name in sources
            },
        )
        return [name for name in sources if scores[name] >= THRESHOLD] or sources

    async def score(self, state: str, questions: dict[str, str]) -> dict[str, float]:
        payload = {
            "model": self._model,
            "state": state,
            "questions": {
                key: {"type": "noul", "instructions": text} for key, text in questions.items()
            },
        }
        with tracing.step("ai", "decide") as made:
            made.provider, made.model = "typesafe", self._model
            async with httpx.AsyncClient(transport=self._transport, timeout=10) as client:
                response = await client.post(
                    URL, json=payload, headers={"Authorization": f"Bearer {self._api_key}"}
                )
                response.raise_for_status()
        answers = response.json()["answers"]
        return {key: float(answers[key]["noul"]) for key in questions}
