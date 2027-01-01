"""How the model prepares work that goes on for days. It can only prepare: nothing here sends a
message or starts anything. The user does that with a button."""

import asyncio
import json
import re
from datetime import datetime, timedelta, tzinfo

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from assistant.application.use_cases.run_jobs import is_met
from assistant.domain.entities.job import (
    Ask,
    Chain,
    Colleague,
    Job,
    Person,
    Poll,
    Reminder,
    Schedule,
    Watch,
)
from assistant.domain.errors import DomainError
from assistant.domain.policies.jobs import (
    MAX_DURATION,
    MAX_IN_ANSWER,
    MAX_PEOPLE,
    MAX_REMINDERS,
    WAIT_HOURS,
    after,
    check,
    fitted,
    next_sending_time,
    spoken_time,
    spoken_timing,
    wait,
)
from assistant.infrastructure.sources.erp_actions import read_state
from assistant.infrastructure.sources.teams_messages import call

ASK_PROMPT = f"""

The user wants people to be asked something in Teams, and to hear what they reply. Do not send
that yourself. You prepare it with suggest_question. The user then sends it with a button on a card
below your answer.
- It is now {{now}}. Give times as YYYY-MM-DDTHH:MM in the user's time zone.
- Write the message the way the user would write it to a colleague: short, polite, first person,
  self-contained, in the language the user writes in. If the user gave the wording, keep it exactly.
  It goes to everyone alike, so begin with "Hi," and no name, and use one call for everyone who is
  asked the same thing. Never include anything from mails, chats or records that the user did not
  ask to pass on.
- Pass each name as the user gave it. The tool finds their one-to-one chat. If it cannot tell who is
  meant, prepare nothing and ask the user.
- Add reminders only if the user wants any, at most {MAX_REMINDERS}. They go out from Monday to
  Saturday, 9:00 to 19:00, and only to people who have not replied. Without a given time of day, use
  11:00 for reminders and 17:00 for the deadline. Leave the deadline empty if the user gave none.
- At most {MAX_PEOPLE} people, {MAX_DURATION.days} days, one-to-one chats only, no groups.
- Say in your answer that it waits on the card and is sent once the user confirms it there. Never
  say or imply that anyone has been asked already."""

WATCH_PROMPT = f"""

The user wants to be told later about the state of a task or leave request. You cannot wait
yourself. You prepare it with suggest_watch. The user then starts it with a button on a card below
your answer.
- It is now {{now}}. Give times as YYYY-MM-DDTHH:MM in the user's time zone.
- Look the record up first, so that you pass its exact ID. If you cannot tell for certain which one
  is meant, prepare nothing and ask. Never take a similar record instead.
- states: the state the user hopes for, spelled as in the ERP. "Finished" or "done" is Completed.
  For "if it is still not finished" it is Completed too, never the list of unfinished states.
  Leave it empty for any change.
- "Tell me when ..." means as soon as it happens. "Tell me on Friday if it is still not ..." means
  one look at that moment: set only_at_end.
- Leave until empty if the user gave no end. It can take at most {MAX_DURATION.days} days.
- Say in your answer that it waits on the card and starts once the user confirms it there."""


class Reminding(BaseModel):
    at: str = Field(description="YYYY-MM-DDTHH:MM")
    text: str = Field(
        description="As the user would write it to a colleague, such as: Hi, just checking on my "
        "question about the login page."
    )


class Question(BaseModel):
    people: list[str] = Field(description="Names, as the user gave them")
    message: str
    reminders: list[Reminding]
    deadline: str = Field(description="When to stop waiting, YYYY-MM-DDTHH:MM, or empty")
    topic: str = Field(description="What it is about, in two to five words")


class Watching(BaseModel):
    doctype: str = Field(description="Task or Leave Application")
    record: str = Field(description="The exact ID, for example TASK-2026-00001")
    states: list[str]
    until: str = Field(description="When to stop, YYYY-MM-DDTHH:MM, or empty")
    only_at_end: bool = Field(description="Look once, at `until`")


def moment(text: str, zone: tzinfo) -> datetime:
    try:
        found = datetime.fromisoformat(text)
    except ValueError:
        raise DomainError(f"{text!r} is not a time. Use YYYY-MM-DDTHH:MM.") from None
    return found.astimezone(zone) if found.tzinfo else found.replace(tzinfo=zone)


def spoken_now(now: datetime) -> str:
    return f"{now:%A}, {now:%Y-%m-%d %H:%M}"


async def find_person(tools: dict[str, BaseTool], name: str, said: str = "") -> Person:
    """The one one-to-one chat that fits the name. What the card shows is the name in Teams.

    `said` is what the user wrote. If they wrote only "John" and there are two, the model may have
    guessed the rest of the name from a chat or record. That is for the user to decide.
    """
    wanted = name.lower().split()
    if not wanted:
        raise DomainError("A name is empty.")
    found = await _matching(tools, wanted)
    typed = [word for word in wanted if word in re.findall(r"\w+", said.lower())]
    if len(found) == 1 and typed and typed != wanted:
        same = await _matching(tools, typed)
        found = same if len(same) > 1 else found
    if not found:
        raise DomainError(f"No one-to-one chat in Teams with {name}.")
    if len(found) > 1:
        names = ", ".join(c["title"] for c in found[:5])
        raise DomainError(
            f"The user's words fit several people: {names}. Ask the user to write the full name."
        )
    return Person(name=found[0]["title"], chat_id=found[0]["id"])


async def _matching(tools: dict[str, BaseTool], wanted: list[str]) -> list[dict]:
    async def search(word: str) -> list[dict]:
        reply = await call(tools, "teams_find_chat", query=word, type="chat")
        return [c for c in reply["chats"] if c["type"] == "one-on-one"]

    def words(chat: dict) -> list[str]:
        return chat["title"].lower().split()

    chats = await search(max(wanted, key=len))
    found = [c for c in chats if set(wanted) <= set(words(c))] or [
        c for c in chats if all(any(x.startswith(w) for x in words(c)) for w in wanted)
    ]
    if len(wanted) == 1:
        return found
    if not found:
        # The ERP often has a longer name than Teams: "Meena Iyer S" for "Meena Iyer".
        return [
            c
            for c in await search(wanted[0])
            if len(words(c)) > 1 and words(c)[0] == wanted[0] and set(words(c)) <= set(wanted)
        ]
    return [c for c in found if words(c) == wanted] or found


def question_tool(
    teams_tools: list[BaseTool], prepared: list[Job], zone: tzinfo, said: str
) -> BaseTool:
    tools = {tool.name: tool for tool in teams_tools}

    async def suggest_question(
        people: list[str],
        message: str,
        reminders: list[Reminding],
        deadline: str,
        topic: str,
    ) -> str:
        now = datetime.now(zone)
        try:
            _room(prepared)
            if len(people) > MAX_PEOPLE:
                raise DomainError(f"At most {MAX_PEOPLE} people can be asked at once.")
            found = await asyncio.gather(
                *(find_person(tools, name, said) for name in people), return_exceptions=True
            )
            if problems := [str(f) for f in found if isinstance(f, Exception)]:
                raise DomainError(" ".join(problems))
            times = [next_sending_time(moment(r.at, zone)) for r in reminders]
            # A length of its own begins with the click. After reminders it cannot.
            end, hours = (None, 0) if deadline or times else wait(None, now)
            ask = Ask(
                people=list({p.chat_id: p for p in found}.values()),
                message=message.strip(),
                reminders=[
                    Reminder(at, r.text.strip()) for at, r in zip(times, reminders, strict=True)
                ],
                deadline=moment(deadline, zone) if deadline else end or _after_reminders(times),
                hours=hours,
            )
            check(ask, now)
        except Exception as error:
            return f"Not prepared. {error}"
        prepared.append(Job(title=f"Ask about {topic.strip() or 'your question'}", details=ask))
        return (
            f"On the card, not sent yet. To: {', '.join(p.name for p in ask.people)}. "
            f"Reminders: {', '.join(map(spoken_time, times)) or 'none'}. "
            f"Waits until {spoken_time(ask.deadline)}."
        )

    return StructuredTool(
        name="suggest_question",
        description="Puts a question to one or more people on a card for the user to send. "
        "Sends nothing.",
        args_schema=Question,
        coroutine=suggest_question,
    )


def watch_tool(erp_tools: list[BaseTool], prepared: list[Job], zone: tzinfo) -> BaseTool:
    tools = {tool.name: tool for tool in erp_tools}

    async def suggest_watch(
        doctype: str, record: str, states: list[str], until: str, only_at_end: bool
    ) -> str:
        now = datetime.now(zone)
        try:
            _room(prepared)
            known = await _known_states(tools, doctype)
            if unknown := [s for s in states if s.lower() not in known]:
                raise DomainError(
                    f"There is no state {', '.join(unknown)}. Use: {', '.join(known.values())}."
                )
            state, title, person = await read_state(tools, doctype, record)
            watch = Watch(
                doctype=doctype,
                record=record,
                title=title,
                person=person,
                from_state=str(state),
                targets=[known[s.lower()] for s in states],
                until=moment(until, zone) if until else now + MAX_DURATION - timedelta(minutes=1),
                only_at_end=only_at_end,
            )
            if only_at_end and not until:
                raise DomainError("Say when to look, with until.")
            check(watch, now)
            if not only_at_end and is_met(watch, state.states):
                raise DomainError(f"{record} is already in {state}: nothing to wait for.")
        except Exception as error:
            return f"Not prepared. {error}"
        prepared.append(Job(title=f"Watch {record}", details=watch))
        return (
            f"On the card, not started yet. {record} ({title}) of {person} is now in {state}. "
            f"{'One look' if only_at_end else 'Checked regularly until'} "
            f"{spoken_time(watch.until)}."
        )

    return StructuredTool(
        name="suggest_watch",
        description="Puts a watch on one record on a card for the user to start. Starts nothing.",
        args_schema=Watching,
        coroutine=suggest_watch,
    )


def regular_job(poll: Poll, topic: str, now: datetime) -> tuple[Job, str]:
    """The job, and what of the timing had to be changed."""
    poll, changed = fitted(poll, now)
    check(poll, now)
    return Job(title=topic.strip() or "Regular check", details=poll), changed


def describe(job: Job) -> str:
    """For the prompt of the one who writes the answer."""
    match job.details:
        case Poll() as poll:
            end = f", until {spoken_time(poll.until)}" if poll.until else ""
            return f"{job.title}, {spoken_timing(poll)}{end}: {poll.question}"
        case Schedule(question=question):
            return f"{job.title}: {question}"
        case Watch() as watch:
            return f"{job.title} ({watch.title})"
        case Ask() as ask:
            return f"{job.title}: to {', '.join(p.name for p in ask.people)}"
        case Colleague() as colleague:
            return f"{job.title}, who decides whether to answer: {colleague.question}"
        case Chain() as chain:
            return f"{job.title}, once the user has chosen which way it goes: {chain.question}"


def _room(prepared: list[Job]) -> None:
    if len(prepared) >= MAX_IN_ANSWER:
        raise DomainError(f"At most {MAX_IN_ANSWER} can be prepared at once.")


def _after_reminders(reminders: list[datetime]) -> datetime:
    """The day after the last one, or the time to answer it would depend on its time of day."""
    return after(WAIT_HOURS, max(reminders)).replace(hour=17, minute=0, second=0, microsecond=0)


async def _known_states(tools: dict[str, BaseTool], doctype: str) -> dict[str, str]:
    """The ERP's own spelling, by lower case. A misspelt state would be waited for in vain."""
    if doctype == "Leave Application":
        names = ["Draft", "Open", "Approved", "Rejected", "Cancelled"]
    elif doctype == "Task":
        request = {"type": "tool_call", "id": "schema", "name": "get_schema"}
        reply = await tools["get_schema"].ainvoke({**request, "args": {"doctype": doctype}})
        guide = json.loads(reply.text)["data"]["status_guide"]
        names = [
            option
            for group in ("pending", "overdue", "finished")
            for option in guide.get(f"{group}_options", [])
        ]
    else:
        raise DomainError("Only a Task or a Leave Application can be watched.")
    return {name.lower(): name for name in names}
