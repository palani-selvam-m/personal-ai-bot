"""The steps of a question as one text, which is then sealed like any other."""

from pydantic import TypeAdapter

from assistant.domain.entities.timeline import Step

_STEPS = TypeAdapter(list[Step])


def write_steps(steps: list[Step]) -> str:
    return _STEPS.dump_json(steps).decode() if steps else ""


def read_steps(text: str) -> list[Step]:
    return _STEPS.validate_json(text) if text else []
