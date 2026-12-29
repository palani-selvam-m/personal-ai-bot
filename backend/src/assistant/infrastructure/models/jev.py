import httpx

URL = "https://api.typesafe.ai/v1/systemone"
THRESHOLD = 0.3  # low on purpose: a missed source is worse than an extra one

DESCRIPTIONS = {
    "gmail": "emails, client communication, commitments, approvals, invoices sent by mail",
    "outlook": "emails, client communication, commitments, approvals, invoices sent by mail",
    "erp": "projects, tasks, assignments, status, pending items, invoices, customers",
    "teams": "team chat messages, follow-ups, employee updates, discussions",
}


class JevRouter:
    """Asks Jev which sources a question needs."""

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
        payload = {
            "model": self._model,
            "state": question,
            "questions": {
                name: {
                    "type": "noul",
                    "instructions": "Would this source help answer the question? "
                    f"The {name} source holds: {DESCRIPTIONS[name]}.",
                }
                for name in sources
            },
        }
        async with httpx.AsyncClient(transport=self._transport, timeout=10) as client:
            response = await client.post(
                URL, json=payload, headers={"Authorization": f"Bearer {self._api_key}"}
            )
            response.raise_for_status()
        answers = response.json()["answers"]
        chosen = [name for name in sources if answers[name]["noul"] >= THRESHOLD]
        return chosen or sources
