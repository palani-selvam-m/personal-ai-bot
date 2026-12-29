import asyncio

import pytest
from fastapi.testclient import TestClient

from assistant.application.use_cases.bot_requests import BotRequests
from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import Outcome, RequestType, Sharing
from assistant.infrastructure.org.sample_directory import SampleDirectory
from assistant.interfaces.http.app import create_app

BOSS, TL, OTHER_TL, MEMBER = (
    "manager@example.com",
    "tl1@example.com",
    "tl2@example.com",
    "member1@example.com",
)


class Bot:
    def __init__(self):
        self.asked = []

    async def answer(self, requester, owner, request):
        self.asked.append((requester, owner, request))
        return "answer"


def make(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path, onboarding_enabled=True)
    container = build_container(settings)
    bot = Bot()
    container.bot_requests = BotRequests(SampleDirectory(), container.request_store, bot)
    return container, bot


@pytest.mark.parametrize(
    ("requester", "owner", "request_type", "outcome"),
    [
        (BOSS, TL, "task_status", "allowed"),
        (BOSS, MEMBER, "task_status", "allowed"),
        (BOSS, TL, "approve_attendance", "needs_human"),
        (BOSS, TL, "messages_summary", "denied"),  # not shared
        (TL, BOSS, "task_status", "denied"),
        (TL, BOSS, "request_attendance", "allowed"),
        (OTHER_TL, MEMBER, "task_status", "denied"),
        (TL, OTHER_TL, "question", "denied"),
        (TL, TL, "task_status", "denied"),
        ("stranger@example.com", TL, "question", "denied"),
        (BOSS, TL, "everything", "denied"),
    ],
)
def test_rules(tmp_path, requester, owner, request_type, outcome):
    assert make(tmp_path)[0].bot_requests.check(requester, owner, request_type) == outcome


def test_a_denied_request_never_reaches_the_bot(tmp_path):
    container, bot = make(tmp_path)
    reply = asyncio.run(container.bot_requests.send(TL, BOSS, "task_status"))
    assert (reply.outcome, reply.answer, bot.asked) == (Outcome.DENIED, None, [])
    assert container.request_store.log_about(BOSS)[0]["outcome"] == "denied"


def test_approval_is_by_the_owner_and_answers_once(tmp_path):
    container, bot = make(tmp_path)
    requests = container.bot_requests
    container.request_store.save_sharing(TL, RequestType.MESSAGES_SUMMARY, Sharing.ASK)
    waiting = asyncio.run(requests.send(BOSS, TL, "messages_summary"))
    assert waiting.outcome is Outcome.NEEDS_OWNER and not bot.asked
    with pytest.raises(DomainError):
        requests.resolve(BOSS, waiting.request_id, True)
    requests.resolve(TL, waiting.request_id, True)

    assert asyncio.run(requests.collect(BOSS, waiting.request_id)).answer == "answer"
    assert asyncio.run(requests.collect(BOSS, waiting.request_id)).outcome is Outcome.DENIED
    assert len(bot.asked) == 1


def test_withdrawing_sharing_stops_an_approved_request(tmp_path):
    container, bot = make(tmp_path)
    store, requests = container.request_store, container.bot_requests
    store.save_sharing(TL, RequestType.MAIL_SUMMARY, Sharing.ASK)
    waiting = asyncio.run(requests.send(BOSS, TL, "mail_summary"))
    requests.resolve(TL, waiting.request_id, True)
    store.save_sharing(TL, RequestType.MAIL_SUMMARY, Sharing.OFF)

    assert asyncio.run(requests.collect(BOSS, waiting.request_id)).outcome is Outcome.DENIED
    assert not bot.asked


def test_the_asker_is_the_signed_in_user(tmp_path):
    container, _ = make(tmp_path)
    client = TestClient(create_app(container), base_url="http://localhost", client=("127.0.0.1", 1))
    client.cookies.set("tl_session", container.sessions.create(TL))
    body = {"owner": BOSS, "request": "task_status", "requester": BOSS}
    assert client.post("/api/requests", json=body).json()["outcome"] == "denied"
