"""Changing mail: only what was shown, only once, and never with a sign-in that only reads."""

import asyncio
import base64
from email import message_from_bytes
from email.policy import default
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import httplib2
import pytest
from googleapiclient.errors import HttpError

import assistant
from assistant.application.use_cases.decide_changes import DecideChanges
from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.domain.policies.control import rules_from
from assistant.infrastructure.agent.gate import Gate
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources import gmail_changes
from assistant.infrastructure.sources.changes import ChangeRunner
from assistant.infrastructure.sources.gmail import CHANGE, READ, Gmail
from tests.unit.test_control import Store

ME, MIA, OMAR, NEW = "me@x.com", "mia@client.com", "omar@client.com", "new@other.com"
AT_ONCE = rules_from({})
LONG_ID = f"<{'a' * 120}@mail.client.com>"


def refusal(status):
    return HttpError(httplib2.Response({"status": status}), b"{}")


class Request:
    def __init__(self, run):
        self.execute = run


class Box:
    """Gmail in memory. `done` is all that was really changed, in order."""

    account = ME
    can_change = True

    def __init__(self):
        self.done = []
        self.fails = {}
        self.messages = [
            {"from": f"Mia <{MIA}>", "to": f"{ME}, {OMAR}", "cc": "Lee <lee@x.com>",
             "subject": "Plan", "message-id": LONG_ID},
            {"from": ME, "to": MIA, "subject": "Re: Plan", "message-id": "<2@x.com>"},
        ]  # fmt: skip

    def service(self):
        users = SimpleNamespace(threads=lambda: self, drafts=lambda: self, messages=lambda: self)
        return SimpleNamespace(users=lambda: users)

    def _do(self, name, reply, **what):
        def run():
            if name in self.fails:
                raise self.fails[name]
            self.done.append((name, what))
            return reply

        return Request(run)

    def get(self, userId, id, format, metadataHeaders):
        def run():
            if id != "t1":
                raise refusal(404)
            return {"messages": [
                {"snippet": f"Text {i}", "payload": {
                    "headers": [{"name": k.title(), "value": v} for k, v in m.items()]}}
                for i, m in enumerate(self.messages)
            ]}  # fmt: skip

        return Request(run)

    def list(self, userId, q, maxResults):
        return Request(lambda: {} if NEW in q else {"messages": [{"id": "1"}]})

    def create(self, userId, body):
        raw = base64.urlsafe_b64decode(body["message"]["raw"])
        mail = message_from_bytes(raw, policy=default)
        thread = body["message"].get("threadId", "")
        return self._do("draft", {"id": "d1"}, mail=mail, thread=thread)

    def send(self, userId, body):
        return self._do("send", {"id": "m1"}, draft=body["id"])

    def trash(self, userId, id):
        return self._do("trash", {}, thread=id)

    def modify(self, userId, id, body):
        return self._do("modify", {}, thread=id, **body)


@pytest.fixture
def box():
    return Box()


def use(box, tool, rules=AT_ONCE, gate=None, **args):
    gate = gate or Gate(rules)
    look_up = partial(gmail_changes.describe, box)
    tools = {t.name: t for t in gate.guard("gmail", gmail_changes.tools(box), look_up)}
    call = {"type": "tool_call", "id": "1", "name": tool, "args": args}
    return asyncio.run(tools[tool].ainvoke(call)).text, gate.held


def confirm(box, held, texts=None):
    store = Store()
    kept = asyncio.run(store.add(held))
    decide = DecideChanges(store, ChangeRunner(None, box))
    ids = [c.id for c in kept]
    texts = {ids[0]: texts} if texts else {}
    done = asyncio.run(decide.confirm(ids, texts))
    asyncio.run(decide.confirm(ids))  # a second click does nothing
    return done


def test_a_mail_waits_and_then_exactly_that_is_sent_once(box):
    reply, held = use(box, "gmail_send", to=[f"Mia <{MIA}>", NEW], subject="Hi", text="Grüße")
    assert "Not done yet" in reply and box.done == []
    assert held[0].place == f"To {MIA}, {NEW}" and held[0].text == "Grüße"
    assert held[0].details == [["Subject", "Hi"], ["No earlier email with", NEW]]
    (done,) = confirm(box, held, "Bye")
    assert (done.status, done.result) == ("done", f"Sent to {MIA}, {NEW}.")
    (_, what), sent = box.done
    assert sent == ("send", {"draft": "d1"})
    assert (what["mail"]["to"], what["mail"]["subject"]) == (f"{MIA}, {NEW}", "Hi")
    assert what["mail"].get_content().strip() == "Bye"


def test_a_reply_goes_to_who_wrote_last_and_stays_in_its_thread(box):
    _, (one,) = use(box, "gmail_reply", thread_id="t1", text="Fine")
    assert (one.place, one.args["cc"]) == (f"To {MIA}", [])
    assert ["Answers", f"Mia <{MIA}>: Text 0"] in one.details
    _, (everyone,) = use(box, "gmail_reply", thread_id="t1", text="Fine", reply_all=True)
    assert everyone.args["cc"] == [OMAR, "lee@x.com"]
    # A mail that arrives before the click does not change where it goes.
    box.messages.append({"from": NEW, "to": ME, "subject": "Other", "message-id": "<3@o>"})
    confirm(box, [one])
    mail = box.done[0][1]["mail"]
    assert (mail["to"], mail["subject"], box.done[0][1]["thread"]) == (MIA, "Re: Plan", "t1")
    assert mail["in-reply-to"] == LONG_ID and mail["references"] == LONG_ID


def test_everyday_things_happen_at_once_and_deleting_waits(box):
    assert "Saved" in use(box, "gmail_draft", to=[MIA], subject="Hi", text="Draft")[0]
    assert "Done" in use(box, "gmail_organize", thread_id="t1", action="archive")[0]
    assert [name for name, _ in box.done] == ["draft", "modify"]
    assert box.done[1][1] == {"thread": "t1", "addLabelIds": [], "removeLabelIds": ["INBOX"]}
    _, (held,) = use(box, "gmail_trash", thread_id="t1")
    assert len(box.done) == 2 and held.place == "Plan"
    assert confirm(box, [held])[0].status == "done" and box.done[2][0] == "trash"


def test_the_stricter_levels_hold_for_mail(box):
    ask = rules_from({("gmail", "change"): "ask"})
    look = rules_from({("gmail", "change"): "off"})
    assert len(use(box, "gmail_organize", ask, thread_id="t1", action="star")[1]) == 1
    for tool, args in (("gmail_send", {"to": [MIA], "subject": "a", "text": "b"}),
                       ("gmail_trash", {"thread_id": "t1"})):  # fmt: skip
        reply, held = use(box, tool, look, **args)
        assert "switched this off" in reply and held == []
    assert box.done == []


@pytest.mark.parametrize(
    "args",
    [
        {"to": ["Mia"]}, {"to": []}, {"to": ["a@b"]}, {"to": [f"{MIA} OR x@y.com {{"]},
        {"text": " "}, {"text": "x" * 5000}, {"subject": ""},
        {"to": [f"p{i}@x.com" for i in range(30)]},
    ],
)  # fmt: skip
def test_a_mail_that_makes_no_sense_gets_no_card(box, args):
    reply, held = use(box, "gmail_send", **{"to": [MIA], "subject": "a", "text": "b", **args})
    assert reply.startswith("Not done, and not on the card.") and (held, box.done) == ([], [])


def test_a_line_break_cannot_add_a_receiver(box):
    _, held = use(box, "gmail_send", to=[MIA], subject=f"Hi\nBcc: {NEW}", text="b")
    confirm(box, held)
    mail = box.done[0][1]["mail"]
    assert mail["bcc"] is None and mail["subject"] == f"Hi Bcc: {NEW}"


@pytest.mark.parametrize(
    ("step", "error", "status"),
    [
        ("draft", refusal(403), "failed"),
        ("draft", TimeoutError(), "unknown"),
        ("send", refusal(400), "failed"),
        ("send", refusal(404), "unknown"),  # a repeated request finds the draft gone
        ("send", refusal(503), "unknown"),
        ("send", TimeoutError(), "unknown"),
    ],
)
def test_it_says_when_it_is_not_known_whether_it_was_sent(box, step, error, status):
    _, held = use(box, "gmail_send", to=[MIA], subject="a", text="b")
    box.fails[step] = error
    assert confirm(box, held)[0].status == status


def test_a_sign_in_that_only_reads_is_told_to_connect_again(box):
    _, held = use(box, "gmail_send", to=[MIA], subject="a", text="b")
    box.can_change = False
    assert "connect it once more" in use(box, "gmail_draft", text="b")[0]
    reply, none = use(box, "gmail_trash", thread_id="t1")
    assert "connect it once more" in reply and none == []
    assert confirm(box, held)[0].status == "failed" and box.done == []


def test_a_mail_that_is_not_there_gets_no_card(box):
    reply, held = use(box, "gmail_trash", thread_id="t9")
    assert "not in Gmail" in reply and held == []


def gmail(tmp_path, **saved):
    settings = Settings(_env_file=None, data_dir=tmp_path, google_client_id="a",
                        google_client_secret="b")  # fmt: skip
    store = TokenStore(tmp_path)
    if saved:
        store.save("gmail", {"token": "t", "refresh_token": "r", "expiry": "", **saved})
    return Gmail(settings, ConnectionConfig(settings, store), store)


@pytest.mark.parametrize(
    ("saved", "asked", "can"), [({}, [READ], False), ({"scopes": [CHANGE]}, [CHANGE], True)]
)
def test_an_older_sign_in_goes_on_reading(tmp_path, monkeypatch, saved, asked, can):
    box = gmail(tmp_path, token="t", **saved)
    renewed = []

    def refresh(self, request):
        renewed.append(self.scopes)
        self.token, self.expiry = "new", None

    monkeypatch.setattr("google.oauth2.credentials.Credentials.refresh", refresh)
    box.service()
    assert (renewed, box.can_change) == ([asked], can)


@pytest.mark.parametrize(
    ("given", "can"), [([CHANGE], True), ([READ], False), (CHANGE, True), (["openid"], None)]
)
def test_what_google_allowed_is_kept(tmp_path, monkeypatch, given, can):
    box = gmail(tmp_path)
    credentials = SimpleNamespace(token="t", refresh_token="r", expiry=None)
    flow = SimpleNamespace(fetch_token=lambda code: {"scope": given}, credentials=credentials)
    box._pending["s"] = flow
    monkeypatch.setattr(box, "_address", lambda _: ME)
    if can is None:
        with pytest.raises(DomainError):
            box.finish("s", "c")
        assert not box.connected
    else:
        box.finish("s", "c")
        assert box.can_change is can


def test_a_model_gets_them_only_behind_the_gate():
    code = Path(assistant.__file__).parent
    users = {f.name for f in code.rglob("*.py") if "gmail_changes.tools(" in f.read_text("utf-8")}
    assert users == {"specialist.py"}
