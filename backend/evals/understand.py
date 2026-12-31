"""Whether the agent knows what a short message such as "check it" is about. Uses the real model,
one or two calls a case: the specialists and the answer are left out, and only what the specialists
are told counts.

python -m evals.understand                       # every case, 3 times
python -m evals.understand --only colleague
"""

import argparse
import asyncio
import re
import sys
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace

from assistant.config import Settings
from assistant.domain.entities.answer import Answer
from assistant.domain.entities.note import Note
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.nodes.specialist import SpecialistNode
from assistant.infrastructure.agent.nodes.write import WriteNode
from assistant.infrastructure.agent.take_notes import TakeNotes
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.sources.own_data import OwnMcp
from evals import cases
from evals.sources import FakeGmail, FakeMcp, FakeMemory, FakeOwnData, FakePeople


@dataclass
class Seen:
    tasks: dict[str, str] = field(default_factory=dict)
    asked: str = ""
    answer: Answer | None = None

    def told(self, *words: str) -> bool:
        """Whether a specialist was told all of these."""
        return any(all(w in t.lower() for w in words) for t in self.tasks.values())


NAMES = {
    "check-it-after-other-talk": lambda s: s.told("falcon"),
    "check-it-after-long-other-talk": lambda s: s.told("falcon"),
    "a-playbook-meant-long-ago": lambda s: s.answer.playbook == cases.REVIEW.title,
    "a-colleague-is-asked-what-was-meant-long-ago": lambda s: "login" in s.asked.lower(),
    "two-open-matters-are-asked-back": lambda s: not s.tasks
    and all(w in s.answer.text for w in ("Falcon", "Nova", "?")),
    "a-new-subject-is-not-tied-to-an-old-one": lambda s: s.told("meena")
    and not s.told("falcon"),
    "shorten-previous-answer": lambda s: not s.tasks,
    "agreeing-to-a-recommendation-prepares-it": None,  # needs real answers before it
}
CASES: list[tuple[cases.Case, Callable[[Seen], bool]]] = [
    (case, NAMES[case.name]) for case in cases.CASES if NAMES.get(case.name)
]


async def look(case: cases.Case, settings: Settings, notes: list[Note] = ()) -> Seen:
    seen = Seen()
    memory, people = FakeMemory(case.memories), FakePeople(case.people, case.leads)
    agent = LangGraphAgent(
        settings, FakeGmail(), FakeMcp(), JevRouter("", ""), memory, ask_people=people,
        user_id=memory.USER, own=OwnMcp(FakeOwnData()), **cases.OPTIONS,
    )  # fmt: skip

    async def specialist(_, state):
        item = state["assignment"]
        seen.tasks[item["specialist"]] = item["task"]
        return {"findings": [{**item, "text": "Looked up."}]}

    async def write(_, state):
        return {"text": state.get("unclear") or "Written."}

    SpecialistNode.__call__, WriteNode.__call__ = specialist, write
    history = cases.in_the_app(case.history, settings)
    seen.answer = await agent.ask(
        case.question, history, True, True, True, bool(case.people), (), notes
    )
    seen.asked = " ".join(q.question for q in people.asked)
    return seen


async def notes(settings: Settings) -> dict[str, bool]:
    """One chat becomes notes, and a new chat leans on them."""
    take, me = TakeNotes(settings), FakeMemory.USER
    chat = [*cases.ERP_MATTER, *cases.SMALL_TALK, *cases.LOGIN_MATTER, *cases.MORE_TALK]
    made = [replace(n, id=str(i), user_id=me) for i, n in enumerate(await take([], chat))]
    for note in made:
        print(f"  note: {note.title}: {note.text}")
    texts = [f"{n.title} {n.text}".lower() for n in made]
    since = cases.said("Ravi told me the Falcon crash reports date is fixed.", "Good to know.")
    changed = await take(made, list(since))
    asked = cases.Case("", "What happened with that Falcon date thing?", ())
    seen = await look(asked, settings, made)
    new = await look(replace(asked, question="Who is on leave tomorrow?"), settings, made)
    return {
        "each matter has a note of its own": sum("falcon" in t for t in texts) == 1
        and sum("login" in t for t in texts) == 1,
        "small talk has none": not any(w in t for t in texts for w in ("spanish", "farewell")),
        "a matter that goes on keeps its note": len(changed) == 1
        and "falcon" in (next((n.title for n in made if n.id == changed[0].id), "")).lower(),
        "a new chat finds the matter and looks it up again": seen.told("falcon"),
        "another question is not tied to a note": new.told("leave") and not new.told("falcon"),
    }


async def main(repeat: int, only: str) -> bool:
    settings, right = Settings(), {}
    print(f"Model: {settings.ai_provider}")
    for _ in range(repeat):  # one by one, because both nodes above are replaced for all of them
        for case, fine in CASES:
            if only not in case.name:
                continue
            seen = await look(case, settings)
            right.setdefault(case.name, []).append(fine(seen))
            if not fine(seen):
                said = re.sub(r"\s+", " ", seen.answer.text)[:200]
                print(f"  {case.name}: told {seen.tasks}, asked {seen.asked!r}, said {said!r}")
    for _ in range(repeat if only in "notes" else 0):
        for name, good in (await notes(settings)).items():
            right.setdefault(name, []).append(good)
    for name, results in right.items():
        print(f"{sum(results)}/{len(results)}  {name}")
    return all(all(r) for r in right.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--only", default="", help="words of one name, or: notes")
    given = parser.parse_args()
    with suppress(AttributeError):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(0 if asyncio.run(main(given.repeat, given.only)) else 1)
