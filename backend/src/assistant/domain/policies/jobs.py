"""What a job may do, and when. Decided here, never by a model."""

from datetime import datetime, time, timedelta

from assistant.domain.entities.job import Ask, Chain, Colleague, Details, Schedule, Watch, Weekday
from assistant.domain.errors import DomainError

MAX_PEOPLE = 10
MAX_REMINDERS = 2
MAX_DURATION = timedelta(days=14)
MAX_RUNNING = 20
MAX_IN_ANSWER = 5
MAX_TEXT = 2000
VALID_FOR = timedelta(hours=24)  # to confirm it

FIRST_HOUR, LAST_HOUR = time(9), time(19)  # reminders, Monday to Saturday
SUNDAY = 6
REMINDER_GAP = timedelta(hours=1)
START_WITHIN = timedelta(minutes=30)  # a question confirmed long ago is not sent any more
CHECK_REPLIES = timedelta(minutes=10)
CHECK_RECORD = timedelta(minutes=15)
CHECK_COLLEAGUE = timedelta(minutes=1)  # only looks in our own database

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


def check(details: Details, now: datetime) -> None:
    """Refuses what may not be started now."""
    match details:
        case Ask():
            _check_ask(details, now)
        case Watch():
            _check_end(details.until, now)
        case Schedule():
            _check_schedule(details)
        case Colleague() | Chain():
            _check_end(details.deadline, now)
            if not details.question.strip():
                raise DomainError("The question is empty.")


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


def next_run(schedule: Schedule, now: datetime) -> datetime:
    """The first moment after `now` at which it repeats, in the time zone of `now`."""
    hour, minute = (int(part) for part in schedule.time.split(":"))
    days = {DAYS.index(day) for day in schedule.days}
    today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    moments = (today + timedelta(days=n) for n in range(len(DAYS) + 1))
    return next(m for m in moments if m > now and m.weekday() in days)


def spoken_days(days: list[Weekday]) -> str:
    chosen = [d for d in DAYS if d in days]
    if len(chosen) == len(DAYS):
        return "day"
    *first, last = (DAY_NAMES[d] for d in chosen)
    return f"{', '.join(first)} and {last}" if first else last


def spoken_time(moment: datetime) -> str:
    return f"{moment:%a} {moment.day} {moment:%b} {moment:%H:%M}"
