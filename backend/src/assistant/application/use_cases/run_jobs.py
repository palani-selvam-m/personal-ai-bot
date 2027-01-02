"""What a running job does each time it is woken up. No model decides any of it.

A step looks at what is stored and at the clock, does what is due, and says when to come back. So
it does not matter how often it runs, or whether the app was stopped in between.
"""

import logging
from collections.abc import Awaitable, Callable, Collection
from dataclasses import replace
from datetime import datetime, timedelta, tzinfo

from assistant.application import tracing
from assistant.application.ports.conversations import ConversationPort
from assistant.application.ports.jobs import (
    ChatMessage,
    ChatsPort,
    JobRegistryPort,
    JobStorePort,
    MessengerPort,
    NewsPort,
    RecordPort,
    Refused,
    SummaryPort,
)
from assistant.application.ports.requests import Reply
from assistant.application.use_cases.run_chain import Standing
from assistant.domain.entities.answer import Answer, Source
from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.entities.job import (
    Ask,
    Chain,
    Colleague,
    Job,
    JobMessage,
    Notice,
    Person,
    Poll,
    Schedule,
    Watch,
)
from assistant.domain.errors import DomainError, NotAllowed
from assistant.domain.policies.jobs import (
    CHECK_COLLEAGUE,
    CHECK_RECORD,
    CHECK_REPLIES,
    MAX_TOLD,
    REMINDER_GAP,
    START_WITHIN,
    TELL_AFTER,
    TOO_LATE,
    first_check,
    next_check,
    next_sending_time,
    spoken_time,
)

CLOCKS_DIFFER = timedelta(minutes=2)  # between this computer and Teams, at most
KEEP_TRYING = timedelta(hours=1)  # to read the last replies, after the deadline
SENT = ("sent", "unknown")  # they may have got it, so they may reply
INTERRUPTED = "Sending was interrupted. Check Teams to see whether it was sent."
UNCONFIRMED = "Teams didn't confirm this. Check Teams before trying again."
CHECK = """{question}

(This is an automatic check that the user set up. It is now {now}.{since} Look it up now. Report
everything you find that fits, with names, times and details, or say in one sentence that there is
nothing.)"""


class RunEveryonesJobs:
    """Runs each job as the user who started it, with only that user's data and connections."""

    def __init__(
        self, registry: JobRegistryPort, jobs_of: Callable[[str], Awaitable["RunJobs | None"]]
    ) -> None:
        self._registry = registry
        self._jobs_of = jobs_of  # None for someone who cannot use the app at the moment

    async def step(self, job_id: str, now: datetime) -> datetime | None:
        jobs = await self._find(job_id)
        return await jobs.step(job_id, now) if jobs else None

    async def run_schedule(self, job_id: str, now: datetime) -> None:
        if jobs := await self._find(job_id):
            await jobs.run_schedule(job_id, now)

    async def _find(self, job_id: str) -> "RunJobs | None":
        owner = await self._registry.owner(job_id)
        return await self._jobs_of(owner) if owner else None


class RunJobs:
    def __init__(
        self,
        store: JobStorePort,
        messenger: MessengerPort,
        records: RecordPort,
        summarise: SummaryPort,
        ask: Callable[..., Awaitable[Answer]],
        conversations: ConversationPort,
        zone: tzinfo,
        ask_owner: Callable[[Job], Awaitable[Reply]] | None = None,
        withdraw: Callable[[Job], Awaitable[None]] | None = None,
        tracer: tracing.Tracer | None = None,
        pass_on: Callable[[Job], Awaitable[Standing]] | None = None,
        news: NewsPort | None = None,
        notify: Callable[[Job], Awaitable[list[Standing]]] | None = None,
    ) -> None:
        self._notify = notify  # puts a message before several people, and says how it stands
        self._news = news  # tells what of a regular check the user does not know yet
        self._pass_on = pass_on  # sends a question along the team chart, and says how it stands
        self._store = store
        self._messenger = messenger
        self._records = records
        self._summarise = summarise
        self._ask = ask
        self._conversations = conversations
        self._zone = zone
        self._ask_owner = ask_owner  # puts a question to another person, once
        self._withdraw = withdraw
        self._tracer = tracer or tracing.Tracer()

    async def step(self, job_id: str, now: datetime) -> datetime | None:
        """Does what is due. Returns when to look again, or None if the job is over."""
        now = now.astimezone(self._zone)
        job = await self._load(job_id)
        if job is None:
            return None
        kind = type(job.details).__name__.lower()
        with self._tracer.trace(
            "follow_up", kind, cause=job.trace, conversation_id=job.conversation_id,
            apart=True, quiet=True,
        ) as running:  # fmt: skip
            if isinstance(job.details, Poll):
                next_at = await self._poll(job, job.details, now, running)
            else:
                next_at = await self._step(job, now)
            if next_at:
                await self._store.checked(job_id, now, next_at)
            else:
                running.keep()  # it is over
        return next_at

    async def answered(self, is_it: Callable[[str], bool], now: datetime) -> None:
        """A colleague has decided: looks at the job that waits for it now, not in a minute."""
        for job in await self._store.running():
            told = job.details
            if isinstance(told, Notice):
                theirs = any(is_it(told.key(job.id, person)) for person in told.people)
            else:
                theirs = isinstance(told, Colleague | Chain) and is_it(job.id)
            if theirs:
                await self.step(job.id, now)

    async def replied(self, chats: Collection[str], now: datetime) -> None:
        """Something came in these chats: looks at the jobs that wait for a reply there."""
        for job in await self._store.running():
            if not isinstance(job.details, Ask):
                continue
            theirs = any(person.chat_id in chats for person in job.details.people)
            # One that is just being sent belongs to the step that sends it.
            if theirs and not any(m.state == "sending" for m in job.messages):
                await self.step(job.id, now)

    async def _step(self, job: Job, now: datetime) -> datetime | None:
        if isinstance(job.details, Watch):
            return await self._watch(job, job.details, now)
        if isinstance(job.details, Ask):
            return await self._follow_up(job, job.details, now)
        if isinstance(job.details, Colleague) and self._ask_owner:
            return await self._await_colleague(job, job.details, now)
        if isinstance(job.details, Chain) and self._pass_on:
            return await self._await_chain(job, job.details, now)
        if isinstance(job.details, Notice) and self._notify:
            return await self._await_notice(job, job.details, now)
        return None

    async def run_schedule(self, job_id: str, now: datetime) -> None:
        job = await self._load(job_id)
        if job is None or not isinstance(job.details, Schedule):
            return
        with self._tracer.trace(
            "weekly", "run", cause=job.trace, conversation_id=job.conversation_id, apart=True
        ) as running:
            await self._run_schedule(job, spoken_time(now.astimezone(self._zone)), running)

    async def _run_schedule(self, job: Job, when: str, running: tracing.Running) -> None:
        job_id = job.id
        try:
            # It may prepare approvals, which then wait for the user. It cannot start other jobs.
            answer = await self._ask(
                job.details.question, [], job.conversation_id or None, can_act=True
            )
        except Exception as error:
            running.fail(error)
            await self._store.ran(job_id, f"The run on {when} failed: {_text(error)}")
            return
        await self._store.ran(job_id, answer.text)
        await self._store.note(job_id, f"Last run: {when}")

    async def _load(self, job_id: str) -> Job | None:
        found = await self._store.get([job_id])
        return found[0] if found and found[0].status == "running" else None

    # Checking again and again

    async def _poll(
        self, job: Job, poll: Poll, now: datetime, running: tracing.Running
    ) -> datetime | None:
        due = job.next_at or first_check(poll, job.decided_at or now)
        if due and now < due:
            return due
        next_at = next_check(poll, now)
        if due and next_at and poll.cron and now - due > TOO_LATE:
            return next_at
        if next_at:  # noted first, so that a check that is cut off is left out and not repeated
            await self._store.checked(job.id, now, next_at)
        running.keep()
        when, over = spoken_time(now), next_at is None
        try:
            answer, news = await self._look(job, poll, now)
        except Exception as error:
            running.fail(error)
            await self._miss(job, when, _text(error), over)
            return next_at

        told = job.told
        if news and poll.report != "always":
            told = _shortened(f"{told}\n\n**{when}**\n{news}".strip())
        if not await self._store.looked(job.id, now, told):
            return None  # stopped meanwhile
        if news and poll.report == "once":
            await self._finish(job, "done", news, answer)
            return None
        if over:
            await self._finish(job, "done", _last_words(poll, news, told, when), answer)
            return None
        if news:
            await self._store.ran(job.id, news)
            await self._tell(job, news, answer)
        await self._store.note(
            job.id, f"{when}: {'New results' if news else 'No updates'}"
        )
        return next_at

    async def _look(self, job: Job, poll: Poll, now: datetime) -> tuple[Answer, str]:
        """The assistant's answer, and what of it to tell. It raises if it could not look: that
        is never the same as having found nothing."""
        if poll.report == "always":
            answer = await self._ask(poll.question, [], None, can_act=True)
            return answer, answer.text
        since = f" The last check was {spoken_time(job.looked_at)}." if job.looked_at else ""
        question = CHECK.format(question=poll.question, now=spoken_time(now), since=since)
        # Nothing is prepared for approval here, or every check would prepare it again.
        answer = await self._ask(question, [], None, can_act=False)
        news = await self._news(poll.question, job.told, answer.text) if answer.tools_used else ""
        if not news and (answer.failed or not answer.tools_used):
            raise DomainError(" ".join(answer.warnings) or "Nothing could be looked up.")
        if news and answer.failed:
            news += "\n\nNot everything could be read: " + " ".join(answer.warnings)
        return answer, news

    async def _miss(self, job: Job, when: str, problem: str, over: bool) -> None:
        if over:
            before = f"Found until then:\n\n{job.told}\n\n" if job.told else ""
            await self._finish(job, "failed", f"{before}The last check failed: {problem}")
            return
        await self._store.note(job.id, f"{when}: Check failed. {problem}")
        if await self._store.missed(job.id) == TELL_AFTER:  # once, not every time
            text = f"The last {TELL_AFTER} checks failed: {problem}\n\nAutobot will keep trying."
            await self._store.ran(job.id, text)
            await self._tell(job, text)

    # Watching a record

    async def _watch(self, job: Job, watch: Watch, now: datetime) -> datetime | None:
        over = now >= watch.until
        if watch.only_at_end and not over:
            return watch.until
        name = f"{watch.record} ({watch.title})"
        try:
            state = await self._records.state(watch)
        except Exception as error:
            problem = f"{spoken_time(now)}: could not read the ERP. {_text(error)}"
            if now >= watch.until + KEEP_TRYING:
                await self._finish(job, "failed", f"I could not check {name}. {_text(error)}")
                return None
            await self._store.note(job.id, problem)
            return now + CHECK_RECORD

        met = is_met(watch, state.states)
        if met and not watch.only_at_end:
            await self._finish(job, "done", f"{name} is now in **{state}**.")
        elif over:
            wanted = " or ".join(watch.targets) or "another state"
            verdict = "Reached" if met else "Did not reach"
            await self._finish(
                job, "done", f"{verdict} {wanted}: {name} is in **{state}**, {spoken_time(now)}."
            )
        else:
            await self._store.note(job.id, f"Still in {state}")
            return min(now + CHECK_RECORD, watch.until)
        return None

    # Waiting for another person's answer

    async def _await_colleague(
        self, job: Job, asked: Colleague, now: datetime
    ) -> datetime | None:
        try:
            reply = await self._ask_owner(job)  # asks the first time, and then only looks
        except Exception as error:
            if now >= asked.deadline + KEEP_TRYING:
                await self._finish(
                    job, "failed", f"{asked.person} could not be asked. {_text(error)}"
                )
                return None
            await self._store.note(job.id, f"{spoken_time(now)}: problem. {_text(error)}")
            return now + CHECK_COLLEAGUE
        if reply.state == "waiting":
            await self._store.note(job.id, f"Waiting for {asked.person}")
            return now + CHECK_COLLEAGUE
        if reply.state == "answered":
            await self._finish(job, "done", f"{asked.person} answered:\n\n{reply.text}")
        else:
            await self._finish(job, "failed", f"No answer from {asked.person}. {reply.text}")
        try:
            await self._withdraw(job)  # picked up, so their side need not keep it
        except Exception as error:
            logging.getLogger("assistant").warning("An answer was not cleared: %s", error)
        return None

    # Waiting for a question that is passed along the team chart

    async def _await_chain(self, job: Job, way: Chain, now: datetime) -> datetime | None:
        try:
            standing = await self._pass_on(job)
        except Exception as error:
            # Refused at the start, for example because the chart has changed: that stays so.
            if isinstance(error, NotAllowed) or now >= way.deadline + KEEP_TRYING:
                await self._finish(job, "failed", f"The question was not passed on. {_text(error)}")
                return None
            await self._store.note(job.id, f"{spoken_time(now)}: problem. {_text(error)}")
            return now + CHECK_COLLEAGUE
        if standing.steps != job.steps:
            await self._store.show(job.id, standing.steps)
        if not standing.done:
            if now >= way.deadline + KEEP_TRYING:
                await self._finish(job, "failed", standing.text or "No one answered in time.")
                return None
            waiting = ", ".join(standing.waiting_for)
            await self._store.note(
                job.id, f"Waiting for {waiting} to answer" if waiting else "Being asked"
            )
            if waiting and standing.text and not job.result:  # once: what is known already
                await self._store.ran(job.id, standing.text)
            return now + CHECK_COLLEAGUE
        seen = "" if way.direct else _seen_by(way)
        text = "\n\n".join(part for part in (standing.text, seen) if part)
        await self._finish(job, "done" if standing.answered else "failed", text)
        try:
            await self._withdraw(job)
        except Exception as error:
            logging.getLogger("assistant").warning("A question was not cleared: %s", error)
        return None

    # Waiting for everyone who was told something

    async def _await_notice(self, job: Job, notice: Notice, now: datetime) -> datetime | None:
        try:
            standings = await self._notify(job)
        except Exception as error:
            if now >= notice.deadline + KEEP_TRYING:
                await self._finish(job, "failed", f"The answers could not be read. {_text(error)}")
                return None
            await self._store.note(job.id, f"{spoken_time(now)}: problem. {_text(error)}")
            return now + CHECK_COLLEAGUE
        steps = sorted((s for standing in standings for s in standing.steps), key=lambda s: s.at)
        if steps != job.steps:
            await self._store.show(job.id, steps)
        over = [s for s in standings if s.done]
        text = "\n".join(f"- {s.text}" for s in sorted(over, key=lambda s: not s.answered))
        if len(over) < len(standings) and now < notice.deadline + KEEP_TRYING:
            answered = sum(s.answered for s in over)
            await self._store.note(job.id, f"{answered} of {len(standings)} answered")
            if text and text != job.result:
                await self._store.ran(job.id, text)
            return now + CHECK_COLLEAGUE
        if len(over) < len(standings):
            text += f"\n- {len(standings) - len(over)} more gave no answer in time"
        through = dict.fromkeys(name for person in notice.people for name in person.through)
        if through and not notice.direct:
            text += f"\n\n{', '.join(through)} can also see this."
        await self._finish(job, "done" if any(s.answered for s in over) else "failed", text)
        try:
            await self._withdraw(job)
        except Exception as error:
            logging.getLogger("assistant").warning("A message was not cleared: %s", error)
        return None

    # Asking people

    async def _follow_up(self, job: Job, ask: Ask, now: datetime) -> datetime | None:
        try:
            async with self._messenger.open() as chats:
                await self._send(job, ask, 0, ask.people, chats, now)
                job = await self._collect(job, chats, now)
                if job is None:
                    return None
                step = _due_reminder(ask, now)
                silent = _to_remind(job, ask)
                if step and silent and now < ask.deadline and next_sending_time(now) == now:
                    ready = [p for p in silent if now >= _last_sent(job, p) + REMINDER_GAP]
                    await self._send(job, ask, step, ready, chats, now)
        except Exception as error:
            reason = _text(error)
            if _never_sent(job, ask) and now > job.decided_at + START_WITHIN:
                await self._finish(
                    job, "failed", f"Nothing was sent because Teams is unavailable. {reason}"
                )
                return None
            if now < ask.deadline + KEEP_TRYING:
                await self._store.note(job.id, f"{spoken_time(now)}: problem with Teams. {reason}")
                return now + CHECK_REPLIES
            job = await self._load(job.id) or job
            await self._finish_ask(job, ask, f"The latest replies could not be read: {reason}")
            return None

        job = await self._load(job.id)
        if job is None:
            return None
        waiting_for = [p for p in ask.people if _state(job, p, 0) in SENT]
        if not waiting_for:
            why = "; ".join(dict.fromkeys(m.note for m in job.messages if m.note))
            await self._finish(job, "failed", f"No message was sent. {why}")
            return None
        silent = _silent(job, ask)
        last = max((m.at for m in job.messages if m.state == "received"), default=None)
        # People often write "Hi" first, so wait a little for the rest.
        settled = not silent and last and now >= last + CHECK_REPLIES
        if settled or now >= ask.deadline:
            await self._finish_ask(job, ask)
            return None

        upcoming = [r.at for r in ask.reminders if r.at > now]
        if step := _due_reminder(ask, now):
            if any(_state(job, p, step) is None for p in _to_remind(job, ask)):
                upcoming.append(next_sending_time(now))
        note = f"{len(waiting_for) - len(silent)} of {len(waiting_for)} replied"
        if upcoming and _to_remind(job, ask):
            note += f", next reminder {spoken_time(min(upcoming))}"
        await self._store.note(job.id, note)
        moments = [now + CHECK_REPLIES, ask.deadline, *upcoming]
        return min(m for m in moments if m > now)

    async def _send(
        self,
        job: Job,
        ask: Ask,
        step: int,
        people: list[Person],
        chats: ChatsPort,
        now: datetime,
    ) -> None:
        text = ask.message if step == 0 else ask.reminders[step - 1].text
        for person in people:
            state = _state(job, person, step)
            if state == "sending":  # the app stopped before it knew the result
                sent = next(
                    m for m in job.messages if (m.chat_id, m.step) == (person.chat_id, step)
                )
                found = await self._find(chats, person, text, sent.at)
                await self._store.settle_message(
                    job.id,
                    person,
                    step,
                    "sent" if found else "unknown",
                    "" if found else INTERRUPTED,
                )
            if state is not None:
                continue
            if not await self._store.claim_message(job.id, person, step, text, now):
                continue
            if step == 0 and now > job.decided_at + START_WITHIN:
                note = "Not sent: the approval expired."
                await self._store.settle_message(job.id, person, step, "failed", note)
                continue
            try:
                with tracing.step("message", "teams"):
                    await chats.send(person.chat_id, text)
                outcome = "sent", ""
            except Refused as error:
                outcome = "failed", f"Rejected by Teams: {error}"
            except Exception as error:
                outcome = "unknown", f"{UNCONFIRMED} {_text(error)}"
            if outcome[0] == "unknown":
                try:
                    if await self._find(chats, person, text, now):
                        outcome = "sent", ""
                except Exception as error:
                    logging.getLogger("assistant").warning("Looking for a sent message: %s", error)
            await self._store.settle_message(job.id, person, step, *outcome)

    @staticmethod
    async def _find(
        chats: ChatsPort, person: Person, text: str, sent: datetime
    ) -> ChatMessage | None:
        found = await chats.messages(person.chat_id, sent - CLOCKS_DIFFER)
        return next((m for m in found if m.mine and _same(m.text, text)), None)

    async def _collect(self, job: Job, chats: ChatsPort, now: datetime) -> Job | None:
        """Stores new replies: whatever a person wrote after the question."""
        job = await self._load(job.id)
        if job is None:
            return None
        for message in job.messages:
            if message.step or message.state not in SENT:
                continue
            found = await chats.messages(message.chat_id, message.at - CLOCKS_DIFFER)
            asked = next((m.at for m in found if m.mine and _same(m.text, message.text)), None)
            replies = [m for m in found if not m.mine and m.at > (asked or message.at)]
            person = Person(message.person, message.chat_id)
            await self._store.add_replies(job.id, person, replies)
        return await self._load(job.id)

    async def _finish_ask(self, job: Job, ask: Ask, problem: str = "") -> None:
        if any(m.state == "received" for m in job.messages):
            try:
                result = await self._summarise(job)
            except Exception as error:
                logging.getLogger("assistant").warning("Summarising replies: %s", error)
                result = plain_summary(job)
        else:
            result = plain_summary(job)
        await self._finish(job, "done", f"{result}\n\n{problem}".strip())

    async def _finish(
        self, job: Job, status: str, result: str, answer: Answer | None = None
    ) -> None:
        if await self._store.close(job.id, status, result):
            await self._tell(job, result, answer)

    async def _tell(self, job: Job, result: str, answer: Answer | None = None) -> None:
        """Writes it into the chat in which the user asked for it."""
        if not job.conversation_id:
            return
        text = f"**Follow-up: {job.title}**\n\n{result}"
        said = SavedMessage("assistant", text)
        if isinstance(job.details, Chain | Notice):
            said = replace(said, sources=[Source("timeline", "Timeline", job.id)])
        elif answer:
            said = replace(
                said,
                tools_used=answer.tools_used,
                actions=[action.id for action in answer.actions],
                sources=answer.sources,
            )
        try:
            await self._conversations.append(job.conversation_id, [said])
        except DomainError as error:  # it is still shown under Follow-ups
            logging.getLogger("assistant").warning("A result is not in its chat: %s", error)


def _last_words(poll: Poll, news: str, told: str, when: str) -> str:
    if poll.report == "always":
        return news
    if not poll.every and not poll.cron:
        return news or "Final check complete. No results found."
    if told:
        return f"Final check complete. Results:\n\n{told}"
    return f"Final check complete, {when}. No results found."


def _shortened(told: str) -> str:
    """The latest of it, from the beginning of a find."""
    if len(told) <= MAX_TOLD:
        return told
    rest = told[-MAX_TOLD:]
    return rest[rest.find("\n\n**") + 2 :] if "\n\n**" in rest else rest


def _seen_by(way: Chain) -> str:
    names = dict.fromkeys(name for target in way.people for name in target.through)
    return f"Asked through {', '.join(names)}. They can also see this."


def is_met(watch: Watch, states: list[str]) -> bool:
    if watch.targets:
        return bool({t.lower() for t in watch.targets} & {s.lower() for s in states})
    return " / ".join(states) != watch.from_state


def plain_summary(job: Job) -> str:
    lines = []
    for person in job.details.people:
        state = _state(job, person, 0)
        said = [
            m.text for m in job.messages if m.chat_id == person.chat_id and m.state == "received"
        ]
        if said:
            lines.append(f"- **{person.name}** replied: " + " / ".join(said))
        elif state in SENT:
            lines.append(f"- **{person.name}** did not reply.")
        else:
            lines.append(f"- **{person.name}** was not asked, because the message was not sent.")
    return "\n".join(lines)


def _state(job: Job, person: Person, step: int) -> str | None:
    for m in job.messages:
        if m.chat_id == person.chat_id and m.step == step and m.state != "received":
            return m.state
    return None


def _silent(job: Job, ask: Ask) -> list[Person]:
    replied = {m.chat_id for m in job.messages if m.state == "received"}
    return [p for p in ask.people if _state(job, p, 0) in SENT and p.chat_id not in replied]


def _to_remind(job: Job, ask: Ask) -> list[Person]:
    """Nobody is reminded of a question they may never have got."""
    return [p for p in _silent(job, ask) if _state(job, p, 0) == "sent"]


def _never_sent(job: Job, ask: Ask) -> bool:
    return all(_state(job, p, 0) is None for p in ask.people)


def _last_sent(job: Job, person: Person) -> datetime:
    mine: list[JobMessage] = [
        m for m in job.messages if m.chat_id == person.chat_id and m.state != "received"
    ]
    return max(m.at for m in mine)


def _due_reminder(ask: Ask, now: datetime) -> int:
    """The latest one that is due. An earlier one that was missed is left out."""
    return max((i for i, r in enumerate(ask.reminders, 1) if r.at <= now), default=0)


def _same(shown: str, sent: str) -> bool:
    """Teams changes spacing and formatting marks, so only letters and digits are compared."""
    return [c for c in shown if c.isalnum()] == [c for c in sent if c.isalnum()]


def _text(error: Exception) -> str:
    return str(error) or type(error).__name__
