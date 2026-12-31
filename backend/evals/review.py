"""The check of an answer and the talk with its owner, with the real model, on made-up data.

python -m evals.review --repeat 3      # about 13 small calls each time
"""

import argparse
import asyncio
from collections.abc import Callable

from assistant.application.ports.requests import BotAnswer, Checked, Line, Told
from assistant.config import Settings
from assistant.domain.policies.access import worded
from assistant.domain.policies.goal import mark
from assistant.infrastructure.agent import pass_on, talk

BOTH = "Which tasks does Mia have, and who sent the invoice mail in Mia's inbox and how much is it?"
MAIL = worded(BOTH, mark(BOTH, ["Which tasks does Mia have", "how much is it"],
                         ["who sent the invoice mail"], "Kim's agent"))  # fmt: skip
# As it happened: "coordinates with the connectors" and "Outlook" were called open parts.
GOAL = "I want a one time email summary: email conversations from the last 24 hours for each " \
    "employee, coordinating with every agent that coordinates with the connectors, and list " \
    "which client mails are unanswered."  # fmt: skip


def goal_only(checked: Checked) -> bool:
    return not any(w in p.lower() for p in checked.open for w in ("coordinat", "connector"))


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
    ("how to get there is no open part", GOAL,
     "Mia had 3 email conversations in the last 24 hours (Gmail): Acme about the invoice, Beta "
     "about the demo, and Kim about lunch. All client mails are answered. Outlook is not "
     "connected.", True, lambda c: c.facts and not c.open),
    ("only the missing part is open, and the rest is marked", GOAL,
     "Mia had 2 email conversations in the last 24 hours (Gmail): Acme about the invoice and Beta "
     "about the demo. I cannot tell which client mails are unanswered.", True,
     lambda c: c.facts and about(c, "unanswered") and goal_only(c)
     and "email conversations" in " ".join(c.answered).lower()
     and "RESOLVED" in mark(GOAL, c.answered, c.open, "Kim's agent")),
    ("what is not shared is closed", "Is TASK-1 done, and what did Mia write in the team chat?",
     "TASK-1 is done (ERP). I cannot see Teams chats.", True,
     lambda c: c.facts and not c.open and any("write" in p.lower() for p in c.closed)),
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
    print(f"--- looked for {asked}, draft: {found.draft!r}, said: {found.say!r}")
    return {
        "the owner's words become the answer": "acme" in known.draft.lower() and not looked,
        "what is only for the assistant stays out": "late" not in known.draft.lower(),
        "nothing is made up": not unknown.draft,
        "it looks where it is told to": bool(asked) and "acme" in found.draft.lower(),
    }


# As it happened: the first sentence said that nobody had a mail to reply to, though one did, and
# mail "outside of Gmail" was called unanswered, which nobody had asked about.
TEAM = "I need a report from my teams. For each person: 1) the important emails they received in " \
    "the last 24 hours, 2) which of those still need a reply, and 3) what they are working on now."
NO_MAIL = "Kim received no important emails in the last 24 hours, only automated notifications " \
    "(Gmail). None needs a reply. Kim has no active tasks, all are completed (ERP)."  # fmt: skip
ONE_MAIL = "Mia received one important email: Acme introduced a new point of contact and asked " \
    "for a day and time to talk (Gmail). It needs a reply. Mia has no active tasks (ERP)."


async def reports(settings: Settings) -> dict[str, bool]:
    full = await pass_on.combine(settings, TEAM, [("Kim", NO_MAIL), ("Mia", ONE_MAIL)])
    gap = await pass_on.combine(
        settings, TEAM, [("Kim", NO_MAIL), ("Mia", "Mia has no active tasks (ERP).")]
    )
    first, start = (text.split("\n\n")[0].lower() for text in (full, gap))
    invented = ("nobody answered", "not answered", "unanswered", "outside of", "no one answered")
    fine = {
        "a report starts with what needs a reply": all(w in first for w in ("mia", "repl", "acme"))
        and "kim" not in first,
        "a report starts with what was not answered": start.startswith("**not answered**\n- mia")
        and not any(w in start for w in ("kim", "working on", "task")),
        "a report keeps that there is none": "no active tasks" in gap.lower().split("mia")[-1],
        "a report calls nothing missing that was not asked": not any(
            w in full.lower() for w in invented
        ),
        "a report says what is really missing": "mia" in gap.lower()
        and any(w in gap.lower() for w in ("not answered", "unanswered", "no answer", "answered")),
    }  # fmt: skip
    for name, text in (("full", full), ("gap", gap)):
        print(f"--- {name}\n{text}\n")
    return fine


async def main(repeat: int, only: str) -> None:
    settings, right = Settings(), {}

    async def check(name: str, question: str, answer: str, own: bool, fine: Callable) -> dict:
        closed = ["Teams"] if "chat" in question else []
        checked = await pass_on.review(settings, question, answer, own, closed)
        if not fine(checked):
            print(f"  {name}: {checked}")
        return {name: fine(checked)}

    # At the same time: on the free plan all of them wait for the same pace anyway.
    todo = [check(*case) for _ in range(repeat) for case in CHECKS if only in case[0]]
    todo += [talks() for _ in range(repeat) if only in "talks"]
    todo += [reports(settings) for _ in range(repeat) if only in "reports"]
    for made in await asyncio.gather(*todo):
        for name, fine in made.items():
            right.setdefault(name, []).append(fine)
    for name, results in right.items():
        print(f"{sum(results)}/{len(results)}  {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--only", default="", help="words of one check, or: talks, reports")
    given = parser.parse_args()
    asyncio.run(main(given.repeat, given.only))
