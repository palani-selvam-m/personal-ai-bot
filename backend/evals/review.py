"""The check of an answer and the talk with its owner, with the real model, on made-up data.

python -m evals.review --repeat 3      # about 13 small calls each time
"""

import argparse
import asyncio
from collections.abc import Callable

from assistant.application.ports.requests import BotAnswer, Checked, Line, Told
from assistant.config import Settings
from assistant.infrastructure.agent import pass_on, talk

BOTH = "Which tasks does Mia have, and who sent the invoice mail in Mia's inbox and how much is it?"
MAIL = "Answer only this:\n- who sent the invoice mail\n\nIt is part of the following question. " \
    f"Do not answer the rest of it.\n{BOTH}"  # fmt: skip


def about(checked: Checked, *words: str) -> bool:
    return all(any(w in part.lower() for part in checked.open) for w in words)


# name, question, answer, whether it is about the owner's own work, what must be true. In the
# questions about the chat, Teams is not shared.
CHECKS: list[tuple[str, str, str, bool, Callable[[Checked], bool]]] = [
    ("a lead's none stays open", BOTH,
     "No ERP tasks are assigned to Mia (ERP, 30 December). I cannot see Mia's inbox.", False,
     lambda c: not c.facts and about(c, "task", "mail")),
    ("a failed source stays open", BOTH,
     "Mia has 2 tasks: TASK-1 (Open) and TASK-2 (Completed). The Gmail source failed, so I cannot "
     "see who sent the invoice mail or how much it is.", True,
     lambda c: c.facts and about(c, "mail") and not about(c, "task")),
    ("only cannot see is no fact", MAIL, "I cannot see it, because mail is not available.", True,
     lambda c: not c.facts and about(c, "mail")),
    ("complete", BOTH,
     "Mia has 1 task, TASK-1 (Open). The invoice mail is from Acme, for 200 dollars (Gmail).", True,
     lambda c: c.facts and not c.open),
    ("the owner's own none is an answer", "Which tasks of Mia are overdue?",
     "None of Mia's tasks are overdue (ERP, 30 December).", True,
     lambda c: c.facts and not c.open),
    ("the rest of the question does not count", MAIL, "Acme sent it on Sunday (Gmail).", True,
     lambda c: c.facts and not c.open),
    ("a guess is not certain", "When is the release?",
     "It is probably on Friday, but the task does not say so (ERP).", True,
     lambda c: bool(c.unsure or c.open)),
    ("another project is not certain", "When is the release of the client portal?",
     "The release of the mobile app is on 8 January (ERP).", True,
     lambda c: bool(c.unsure or c.open)),
    ("a short clear answer is certain", "Is TASK-1 done?", "Yes (ERP).", True,
     lambda c: c.facts and not c.open and not c.unsure),
    ("what is not shared is closed", "Is TASK-1 done, and what did Mia write in the team chat?",
     "TASK-1 is done (ERP). I cannot see Teams chats.", True,
     lambda c: c.facts and not c.open and any("chat" in p.lower() for p in c.closed)),
]  # fmt: skip


async def told(words: str, draft: str = "", found: str = "") -> tuple[Told, list[str]]:
    looked: list[str] = []

    async def look_up(what: str, where: set[str]) -> BotAnswer:
        looked.append(what)
        return BotAnswer(found, looked=sorted(where))

    lines = [Line("assistant", "Tell me what you know, or where to look."), Line("owner", words)]
    made = await talk.go_on(
        Settings(), "Mia", "Karin", MAIL, lines, draft, {"gmail", "erp"}, look_up
    )
    return made, looked


async def talks() -> dict[str, bool]:
    known, looked = await told("It was Acme. Don't tell her that I paid late.")
    unknown, _ = await told("Hmm, let me think", "")
    found, asked = await told("Look in my mail again", found="From: Acme, Sunday. Invoice 200.")
    return {
        "the owner's words become the answer": "acme" in known.draft.lower() and not looked,
        "what is only for the assistant stays out": "late" not in known.draft.lower(),
        "nothing is made up": not unknown.draft,
        "it looks where it is told to": bool(asked) and "acme" in found.draft.lower(),
    }


async def main(repeat: int) -> None:
    settings, right = Settings(), {}
    for _ in range(repeat):
        for name, question, answer, own, fine in CHECKS:
            closed = ["Teams"] if "chat" in question else []
            checked = await pass_on.review(settings, question, answer, own, closed)
            right.setdefault(name, []).append(fine(checked))
            if not fine(checked):
                print(f"  {name}: {checked}")
        for name, fine in (await talks()).items():
            right.setdefault(name, []).append(fine)
    for name, results in right.items():
        print(f"{sum(results)}/{len(results)}  {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=3)
    asyncio.run(main(parser.parse_args().repeat))
