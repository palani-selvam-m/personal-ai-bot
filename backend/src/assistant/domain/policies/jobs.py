"""What a job may do, and when. Decided here, never by a model."""

from dataclasses import replace
from datetime import datetime, time, timedelta
from heapq import merge
from itertools import islice, pairwise

from assistant.domain.entities.job import (
    Ask,
    Chain,
    Colleague,
    Details,
    Job,
    Notice,
    Poll,
    Schedule,
    Watch,
    Weekday,
)
from assistant.domain.errors import DomainError
from assistant.domain.policies import access
from assistant.domain.policies.cron import Cron

MAX_PEOPLE = 10
MAX_REMINDERS = 2
MAX_DURATION = timedelta(days=14)
MAX_RUNNING = 20
MAX_IN_ANSWER = 5
MAX_TEXT = 2000
VALID_FOR = timedelta(hours=24)  # to confirm it
WAIT_HOURS = access.OWNER_TIME // timedelta(hours=1)  # for people, if the user says nothing
SHORTEST_WAIT = timedelta(hours=1)  # that the user can choose: colleagues need a chance

FIRST_HOUR, LAST_HOUR = time(9), time(19)  # reminders, Monday to Saturday
SUNDAY = 6
REMINDER_GAP = timedelta(hours=1)
START_WITHIN = timedelta(minutes=30)  # a question confirmed long ago is not sent any more
CHECK_REPLIES = timedelta(minutes=10)
CHECK_RECORD = timedelta(minutes=15)
CHECK_COLLEAGUE = timedelta(minutes=1)  # only looks in our own database

SHORTEST = 15  # minutes between two checks: each one costs several AI calls
RARE = timedelta(hours=20)  # whatever is checked no more often may go on without an end
MAX_CRONS = 6
TOO_LATE = timedelta(hours=12)  # a check missed for longer than this is left out
LAST_LOOK = timedelta(minutes=5)  # no extra check if the end comes this soon after one
TELL_AFTER = 3  # checks in a row that failed, before the user hears of it
MAX_TOLD = 20_000  # characters. What is forgotten could be told a second time

DAYS: list[Weekday] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES = dict(
    zip(
        DAYS,
        ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
        strict=True,
    )
)


def next_sending_time(moment: datetime) -> datetime:
    """`moment` itself, or the start of the next period in which reminders may go out."""
    if moment.weekday() != SUNDAY and FIRST_HOUR <= moment.time() < LAST_HOUR:
        return moment
    if moment.weekday() == SUNDAY or moment.time() >= LAST_HOUR:
        moment += timedelta(days=1)
        if moment.weekday() == SUNDAY:
            moment += timedelta(days=1)
    return moment.replace(hour=FIRST_HOUR.hour, minute=0, second=0, microsecond=0)


def after(hours: int, now: datetime) -> datetime:
    """The end of a wait that begins now. One that would end on a Sunday, when nobody is there to
    answer, goes on for a day. The page shows the same (`endOf` in features/jobs/GiveUp.jsx)."""
    end = now + timedelta(hours=hours)
    return end + timedelta(days=1) if end.weekday() == SUNDAY else end


def wait(asked: datetime | None, now: datetime) -> tuple[datetime, int]:
    """When to give up on people, and the length it came from, if it is one. `asked`: what a model
    read in the user's message. A time that makes no sense counts as none; the card shows it."""
    if asked is None or asked < now + SHORTEST_WAIT:
        return after(WAIT_HOURS, now), WAIT_HOURS
    return min(asked, now + MAX_DURATION - timedelta(minutes=1)), 0


def end_of(details: Details) -> datetime | None:
    """When it gives up, if that can be chosen. Not for what looks once at a certain time."""
    match details:
        case Ask() | Colleague() | Chain() | Notice():
            return details.deadline
        case Watch(only_at_end=False):
            return details.until
    return None


def ending(details: Details, end: datetime, hours: int = 0) -> Details:
    if isinstance(details, Watch):
        return replace(details, until=end)
    return replace(details, deadline=end, hours=hours)


def again(job: Job, now: datetime) -> Job:
    """The same once more, for those who did not answer. It waits for a click like any other. The
    page offers it for the same ones (`canAskAgain` in features/jobs/words.js)."""
    details = job.details
    if isinstance(details, Ask) and job.status in ("done", "failed"):
        heard = {m.chat_id for m in job.messages if m.state == "received"}
        silent = [p for p in details.people if p.chat_id not in heard]
        details = replace(details, people=silent, reminders=[])  # their times are over
        open_ = bool(silent)
    else:
        open_ = job.status == "failed" and isinstance(details, Colleague | Chain | Notice)
    if not open_:
        raise DomainError("There is nobody left to ask again.")
    hours = details.hours or WAIT_HOURS
    return Job(job.title, ending(details, after(hours, now), hours))


def check_change(details: Details, end: datetime, started: datetime, now: datetime) -> None:
    """Refuses another end for something that is running."""
    old = end_of(details)
    if old is None:
        raise DomainError("The end of this one cannot be changed.")
    if old <= now:
        raise DomainError("Its time is already over. Ask again instead.")
    check_wait(end, now)
    if end > started + MAX_DURATION:
        raise DomainError(f"It can take at most {MAX_DURATION.days} days from its start.")
    if isinstance(details, Ask) and any(now < r.at and r.at >= end for r in details.reminders):
        raise DomainError("The last reminder must be before the deadline.")


def check_wait(end: datetime, now: datetime) -> None:
    if end < now + SHORTEST_WAIT - timedelta(minutes=1):  # the time between looking and clicking
        raise DomainError("Give it at least one hour.")


def check(details: Details, now: datetime) -> None:
    """Refuses what may not be started now."""
    match details:
        case Ask():
            _check_ask(details, now)
        case Watch():
            _check_end(details.until, now)
        case Schedule():
            _check_schedule(details)
        case Poll():
            _check_poll(details, now)
        case Notice():
            _check_notice(details, now)
        case Colleague() | Chain():
            _check_end(details.deadline, now)
            if not details.question.strip():
                raise DomainError("The question is empty.")


def _check_notice(notice: Notice, now: datetime) -> None:
    if not notice.people:
        raise DomainError("Nobody is chosen.")
    if len(notice.people) > access.MAX_PEOPLE:
        raise DomainError(f"At most {access.MAX_PEOPLE} people can be told at once.")
    if not notice.message.strip():
        raise DomainError("The message is empty.")
    if len(notice.message) > MAX_TEXT:
        raise DomainError(f"The message can have at most {MAX_TEXT} characters.")
    _check_end(notice.deadline, now)


def _check_ask(ask: Ask, now: datetime) -> None:
    if not ask.people:
        raise DomainError("Nobody is chosen to ask.")
    if len(ask.people) > MAX_PEOPLE:
        raise DomainError(f"At most {MAX_PEOPLE} people can be asked at once.")
    if len(ask.reminders) > MAX_REMINDERS:
        raise DomainError(f"At most {MAX_REMINDERS} reminders are possible.")
    for text in (ask.message, *(r.text for r in ask.reminders)):
        if not text.strip():
            raise DomainError("A message is empty.")
        if len(text) > MAX_TEXT:
            raise DomainError(f"A message can have at most {MAX_TEXT} characters.")
        if "@[" in text:  # Teams would show and notify something else than the user read
            raise DomainError("A message cannot contain mentions such as @[name].")
    _check_end(ask.deadline, now)
    previous = now
    for reminder in ask.reminders:
        if reminder.at < previous + REMINDER_GAP:
            raise DomainError(
                "Each reminder must be at least one hour after now and after the one before it."
            )
        if next_sending_time(reminder.at) != reminder.at:
            raise DomainError("Reminders go out from Monday to Saturday, 9:00 to 19:00.")
        previous = reminder.at
    if ask.reminders and previous >= ask.deadline:
        raise DomainError("The last reminder must be before the deadline.")


def _check_end(end: datetime, now: datetime) -> None:
    if end <= now:
        raise DomainError("The end time has already passed.")
    if end > now + MAX_DURATION:
        raise DomainError(f"It can take at most {MAX_DURATION.days} days.")


def _check_schedule(schedule: Schedule) -> None:
    if not schedule.question.strip():
        raise DomainError("There is no question to repeat.")
    if not schedule.days or not set(schedule.days) <= set(DAYS):
        raise DomainError("Choose the days of the week on which to repeat it.")
    try:
        datetime.strptime(schedule.time, "%H:%M")
    except ValueError:
        raise DomainError("The time must look like 09:30.") from None


def fitted(poll: Poll, now: datetime) -> tuple[Poll, str]:
    """The closest one that is allowed, and what had to be changed, for the user."""
    changes = []
    if 0 < poll.every < SHORTEST:
        poll = replace(poll, every=SHORTEST)
        changes.append(f"The shortest time between two checks is {SHORTEST} minutes.")
    last = now + MAX_DURATION - timedelta(minutes=1)
    if _is_frequent(poll, now) and (poll.until is None or poll.until > last):
        if poll.until:
            changes.append(f"It can go on for at most {MAX_DURATION.days} days.")
        poll = replace(poll, until=last)
    return poll, " ".join(changes)


def _check_poll(poll: Poll, now: datetime) -> None:
    if not poll.question.strip():
        raise DomainError("There is nothing to check.")
    if len(poll.question) > MAX_TEXT:
        raise DomainError(f"The request can have at most {MAX_TEXT} characters.")
    if poll.every and poll.cron:
        raise DomainError("Choose either a number of minutes or fixed times.")
    if poll.every < 0 or 0 < poll.every < SHORTEST:
        raise DomainError(f"There must be at least {SHORTEST} minutes between two checks.")
    if len(poll.cron) > MAX_CRONS:
        raise DomainError(f"At most {MAX_CRONS} different times are possible.")
    if poll.until is None and not poll.cron and not poll.every:
        raise DomainError("Say when to check.")
    if poll.until and poll.until <= now:
        raise DomainError("The end time has already passed.")
    if _is_frequent(poll, now):
        if poll.until is None:
            raise DomainError("Say when it ends.")
        _check_end(poll.until, now)
    if not upcoming(poll, now, 1):
        raise DomainError("It would end before the first check.")
    if any(b - a < timedelta(minutes=SHORTEST) for a, b in pairwise(_soon(poll, now))):
        raise DomainError(f"There must be at least {SHORTEST} minutes between two checks.")


def _is_frequent(poll: Poll, now: datetime) -> bool:
    return bool(poll.every) or any(b - a < RARE for a, b in pairwise(_soon(poll, now)))


def _times(poll: Poll, now: datetime):
    previous = None
    for moment in merge(*(Cron(text).after(now) for text in poll.cron)):
        if moment != previous:
            yield moment
        previous = moment


def _soon(poll: Poll, now: datetime) -> list[datetime]:
    """Those of the next two weeks, which show how close together they are."""
    found = []
    for moment in _times(poll, now):
        if moment > now + MAX_DURATION:
            break
        found.append(moment)
    return found


def first_check(poll: Poll, start: datetime) -> datetime | None:
    """An interval begins at once, so that the user sees what is there already."""
    return start if poll.every else next_check(poll, start)


def next_check(poll: Poll, now: datetime) -> datetime | None:
    """The first one after `now`, or None if there is none before the end."""
    if poll.cron:
        found = next(_times(poll, now), None)
        return None if found and poll.until and found > poll.until else found
    if poll.until is None or poll.until - now < (LAST_LOOK if poll.every else timedelta(0)):
        return None
    if poll.every:  # with a last one at the very end
        return min(now + timedelta(minutes=poll.every), poll.until)
    return poll.until if poll.until > now else None


def upcoming(poll: Poll, now: datetime, count: int) -> list[datetime]:
    """The next ones, to show the user what the timing comes to."""
    if poll.cron:
        times = _times(poll, now)
        return [m for m in islice(times, count) if not poll.until or m <= poll.until]
    found = [first_check(poll, now)]
    while found[-1] and len(found) < count:
        found.append(next_check(poll, found[-1]))
    return [moment for moment in found if moment]


def spoken_timing(poll: Poll) -> str:
    if poll.cron:
        return poll.timing or "at fixed times"
    if not poll.every:
        return f"once, {spoken_time(poll.until)}" if poll.until else "once"
    hours, minutes = divmod(poll.every, 60)
    if minutes:
        return f"every {poll.every} minutes"
    return "every hour" if hours == 1 else f"every {hours} hours"


def next_run(schedule: Schedule, now: datetime) -> datetime:
    """The first moment after `now` at which it repeats, in the time zone of `now`."""
    hour, minute = (int(part) for part in schedule.time.split(":"))
    days = {DAYS.index(day) for day in schedule.days}
    today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    moments = (today + timedelta(days=n) for n in range(len(DAYS) + 1))
    return next(m for m in moments if m > now and m.weekday() in days)


def spoken_time(moment: datetime) -> str:
    return f"{moment:%a} {moment.day} {moment:%b} {moment:%H:%M}"
