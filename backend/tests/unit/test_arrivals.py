"""New messages: what counts, that each is told once, and that nothing is lost on the way."""

import asyncio
import json
from concurrent.futures import Future
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from googleapiclient.errors import HttpError

from assistant.application.ports.arrivals import Begun, CursorLost, Due, News
from assistant.application.use_cases.notice_arrivals import Inbox, NoticeArrivals
from assistant.config import Settings
from assistant.domain.entities.arrival import Arrival, Watch
from assistant.domain.errors import DomainError
from assistant.domain.policies.arrivals import gmail_counts
from assistant.infrastructure.arrivals import gmail_push as push_module
from assistant.infrastructure.arrivals.gmail_feed import GmailFeed
from assistant.infrastructure.arrivals.gmail_push import GmailPush
from assistant.infrastructure.arrivals.keeper import Keeper
from assistant.infrastructure.arrivals.lookup import MailLookup
from assistant.infrastructure.security.token_store import TokenStore
from tests.unit.test_users import A, browser, make, uid

NOW = datetime.now(UTC)


def mail(n):
    return Arrival("gmail", f"m{n}", f"t{n}", "mail", "Ravi", f"Plan {n}", "", "", NOW)


class Store:
    configured = True

    def __init__(self, watch=None):
        self.found = {"gmail": watch} if watch else {}
        self.kept, self.down = {}, False

    async def watches(self):
        if self.down:
            raise DomainError("no database")
        return dict(self.found)

    async def begun(self, channel, begun, afresh):
        old = self.found.get(channel, Watch(channel))
        cursor = begun.cursor if afresh or not old.cursor else old.cursor
        self.found[channel] = replace(
            old, cursor=cursor, lookup=begun.lookup, renewed_at=datetime.now(UTC)
        )

    async def keep(self, channel, news, look_again):
        for item in news.arrivals:
            self.kept.setdefault(item.external_id, item)
        self.found[channel] = replace(self.found[channel], cursor=news.cursor, problem="")

    async def failed(self, channel, problem, try_again):
        if self.down:
            raise DomainError("no database")
        self.found[channel] = replace(self.found.get(channel, Watch(channel)), problem=problem)

    async def turn(self, channel, on):
        old = self.found.get(channel, Watch(channel))
        self.found[channel] = replace(old, on=on, cursor="", renewed_at=None)

    async def forget(self, channel):
        self.found.pop(channel, None)
        self.kept.clear()


class Feed:
    """A mailbox. The cursor is how many mails there were."""

    connected = True

    def __init__(self, mails=0, account="a@x.com"):
        self.mails, self.account = mails, account
        self.looks, self.begins, self.ends = 0, 0, 0
        self.fails, self.slow = None, None

    async def begin(self):
        self.begins += 1
        if self.fails:
            raise self.fails
        return Begun(str(self.mails), self.account)

    async def since(self, cursor):
        self.looks += 1
        until = self.mails
        if self.slow:
            await self.slow.wait()
        if self.fails:
            raise self.fails
        return News([mail(n) for n in range(int(cursor), until)], str(until))

    async def end(self):
        self.ends += 1


class Office:
    """Users with one mailbox each, or the same one."""

    def __init__(self, **feeds):
        self.feeds = feeds
        self.stores = {name: Store() for name in feeds}
        self.gone = set()
        self.postponed = []
        self.notice = NoticeArrivals(self, self.inbox_of)

    async def inbox_of(self, user_id):
        if user_id in self.gone:
            return None
        return Inbox(self.stores[user_id], {"gmail": self.feeds[user_id]})

    async def users_of(self, channel, lookup):
        return [
            name for name, store in self.stores.items()
            if (w := store.found.get(channel)) and w.on and w.lookup == lookup
        ]  # fmt: skip

    async def due(self, channels, now):
        return [Due(name, c) for name in self.feeds for c in channels]

    async def postpone(self, due, by):
        self.postponed.append(due.user_id)

    def kept(self, name="a"):
        return list(self.stores[name].kept)


@pytest.mark.parametrize(
    ("labels", "counts"),
    [
        (["INBOX", "UNREAD"], True),
        (["INBOX", "CATEGORY_PERSONAL", "IMPORTANT"], True),
        (["INBOX", "CATEGORY_PROMOTIONS"], False),
        (["INBOX", "CATEGORY_UPDATES"], False),
        (["INBOX", "SENT"], False),  # to oneself
        (["SENT"], False),
        (["SPAM"], False),
        ([], False),
    ],
)
def test_only_the_main_inbox_counts(labels, counts):
    assert gmail_counts(labels) is counts


def test_it_begins_from_now_and_tells_each_message_once():
    async def test():
        office = Office(a=Feed(mails=5))
        await office.notice.keep_up(Due("a", "gmail"))
        assert office.kept() == []  # what was there before is not new
        office.feeds["a"].mails = 7
        for _ in range(3):
            await office.notice.heard("gmail", "a@x.com")
        assert office.kept() == ["m5", "m6"]
        await office.notice.heard("gmail", "stranger@x.com")
        assert office.feeds["a"].begins == 1

    asyncio.run(test())


def test_what_comes_during_a_look_is_found_by_one_more():
    async def test():
        office = Office(a=Feed())
        feed = office.feeds["a"]
        await office.notice.keep_up(Due("a", "gmail"))
        feed.looks, feed.mails, feed.slow = 0, 1, asyncio.Event()
        looks = [asyncio.create_task(office.notice.look("a", "gmail"))]
        await asyncio.sleep(0.01)
        feed.mails = 2  # the one under way has not seen it
        looks += [asyncio.create_task(office.notice.look("a", "gmail")) for _ in range(5)]
        await asyncio.sleep(0.01)
        feed.slow.set()
        await asyncio.gather(*looks)
        assert office.kept() == ["m0", "m1"] and feed.looks == 2

    asyncio.run(test())


def test_the_same_mailbox_of_two_people_is_told_to_both_and_ends_with_the_last():
    async def test():
        office = Office(a=Feed(), b=Feed(), c=Feed(account="c@x.com"))
        for name in "abc":
            await office.notice.keep_up(Due(name, "gmail"))
            office.feeds[name].mails = 1
        await office.notice.heard("gmail", "a@x.com")
        assert [office.kept(name) for name in "abc"] == [["m0"], ["m0"], []]
        await office.notice.disconnecting("a", "gmail")
        assert office.feeds["a"].ends == 0 and office.kept("a") == []
        await office.notice.disconnecting("b", "gmail")
        assert office.feeds["b"].ends == 1

    asyncio.run(test())


def test_a_lost_place_is_said_and_it_goes_on_from_now():
    async def test():
        office = Office(a=Feed(mails=3))
        feed = office.feeds["a"]
        await office.notice.keep_up(Due("a", "gmail"))
        feed.fails, feed.mails = CursorLost(), 9
        begin = feed.begin

        async def again():
            feed.fails = None
            return await begin()

        feed.begin = again
        await office.notice.look("a", "gmail")
        (gap,) = office.stores["a"].kept.values()
        assert gap.kind == "gap" and office.stores["a"].found["gmail"].cursor == "9"
        feed.mails = 10
        await office.notice.look("a", "gmail")
        assert "m9" in office.kept()

    asyncio.run(test())


def test_a_problem_is_noted_and_what_came_meanwhile_is_found_later():
    async def test():
        office = Office(a=Feed())
        store, feed = office.stores["a"], office.feeds["a"]
        await office.notice.keep_up(Due("a", "gmail"))
        feed.fails, feed.mails = RuntimeError("secret detail"), 2
        await office.notice.heard("gmail", "a@x.com")
        assert "try again automatically" in store.found["gmail"].problem
        assert "secret" not in store.found["gmail"].problem
        feed.fails = None
        await office.notice.keep_up(Due("a", "gmail"))
        assert office.kept() == ["m0", "m1"] and store.found["gmail"].problem == ""
        store.down = True  # then nothing could be noted, and whoever told us has to know
        with pytest.raises(DomainError):
            await office.notice.heard("gmail", "a@x.com")

    asyncio.run(test())


def test_a_watch_is_renewed_each_day_and_keeps_its_place():
    async def test():
        office = Office(a=Feed(mails=1))
        store, feed = office.stores["a"], office.feeds["a"]
        await office.notice.keep_up(Due("a", "gmail"))
        await office.notice.keep_up(Due("a", "gmail"))
        assert feed.begins == 1
        old = datetime.now(UTC) - timedelta(days=1, minutes=1)
        store.found["gmail"] = replace(store.found["gmail"], renewed_at=old)
        feed.mails = 2
        await office.notice.keep_up(Due("a", "gmail"))
        assert feed.begins == 2 and office.kept() == ["m1"]

    asyncio.run(test())


def test_another_account_starts_afresh():
    async def test():
        office = Office(a=Feed(mails=4))
        await office.notice.connected("a", "gmail")
        office.feeds["a"].account, office.feeds["a"].mails = "new@x.com", 900
        await office.notice.connected("a", "gmail")
        assert office.kept() == [] and office.stores["a"].found["gmail"].cursor == "900"

    asyncio.run(test())


def test_switched_off_nothing_is_read_and_it_is_not_made_up_for_later():
    async def test():
        office = Office(a=Feed())
        feed = office.feeds["a"]
        await office.notice.keep_up(Due("a", "gmail"))
        await office.notice.turn("a", "gmail", False)
        feed.looks, feed.mails = 0, 3
        await office.notice.heard("gmail", "a@x.com")
        await office.notice.keep_up(Due("a", "gmail"))
        assert (feed.ends, feed.looks) == (1, 0)
        await office.notice.turn("a", "gmail", True)
        assert office.kept() == []
        feed.mails = 4
        await office.notice.heard("gmail", "a@x.com")
        assert office.kept() == ["m3"]

    asyncio.run(test())


def test_someone_who_left_is_skipped_and_one_failure_does_not_stop_the_others():
    async def test():
        office = Office(a=Feed(), b=Feed(), c=Feed())
        office.gone.add("a")
        office.stores["b"].down = True
        await Keeper(office.notice, office, ["gmail"], None).round()
        assert office.postponed == ["a"] and office.feeds["a"].begins == 0
        assert office.stores["c"].found["gmail"].cursor == "0"

    asyncio.run(test())


# Gmail itself


class Call:
    def __init__(self, reply):
        self.reply = reply

    def execute(self):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def refused(status):
    return HttpError(SimpleNamespace(status=status, reason="no"), b"{}")


class Google:
    """Stands in for the Gmail API. Batches lose what is in `lost`."""

    connected = True

    def __init__(self, pages, messages, lost=()):
        self.pages, self.messages_, self.lost = pages, messages, lost
        self.asked = []

    def service(self):
        return self

    users = history = messages = service

    def link(self, thread_id):
        return f"https://mail/{thread_id}"

    def watch(self, userId, body):
        self.asked.append(body)
        return Call({"historyId": 77, "expiration": "1"})

    def getProfile(self, userId):
        return Call({"emailAddress": "Asha@X.com"})

    def list(self, pageToken="0", **asked):
        assert asked["historyTypes"] == ["messageAdded"] and asked["labelId"] == "INBOX"
        return Call(self.pages[int(pageToken)])

    def get(self, id, format, **_):
        assert format == "metadata"  # never the whole mail
        return Call(self.messages_[id])

    def new_batch_http_request(self, callback):
        calls = []

        def execute():
            for request_id, call in calls:
                if request_id in self.lost:
                    callback(request_id, None, refused(429))
                    continue
                try:
                    callback(request_id, call.execute(), None)
                except HttpError as error:
                    callback(request_id, None, error)

        return SimpleNamespace(
            add=lambda call, request_id: calls.append((request_id, call)), execute=execute
        )


def message(n, *labels):
    headers = [{"name": "From", "value": '"Ravi K" <ravi@x.com>'},
               {"name": "Subject", "value": f"Plan {n}"}]  # fmt: skip
    return {"id": f"m{n}", "threadId": f"t{n}", "labelIds": ["INBOX", *labels],
            "snippet": "Don&#39;t forget", "internalDate": "1767225600000",
            "payload": {"headers": headers}}  # fmt: skip


def added(*messages):
    return [{"messagesAdded": [{"message": {k: m[k] for k in ("id", "labelIds")}}]}
            for m in messages]  # fmt: skip


def feed(tmp_path, google):
    return GmailFeed(google, "projects/p/topics/t", MailLookup(TokenStore(tmp_path)))


def test_gmail_is_read_over_all_pages_and_only_what_counts(tmp_path):
    one, two, shop = message(1), message(2), message(3, "CATEGORY_PROMOTIONS")
    gone, moved = message(4), message(5)
    google = Google(
        [{"historyId": "90", "history": added(one, shop, one), "nextPageToken": "1"},
         {"historyId": "95", "history": added(two, gone, moved)}],
        {"m1": one, "m2": two, "m4": refused(404), "m5": {**moved, "labelIds": ["TRASH"]}},
        lost=("m2",),
    )  # fmt: skip
    news = asyncio.run(feed(tmp_path, google).since("80"))
    assert news.cursor == "95" and [a.external_id for a in news.arrivals] == ["m1", "m2"]
    first = news.arrivals[0]
    assert (first.sender, first.title, first.preview) == ("Ravi K", "Plan 1", "Don't forget")
    assert first.link == "https://mail/t1" and first.at.year == 2026


def test_gmail_that_refuses_a_mail_leaves_us_where_we_were(tmp_path):
    google = Google([{"historyId": "9", "history": added(message(1))}], {"m1": refused(403)})
    with pytest.raises(HttpError):
        asyncio.run(feed(tmp_path, google).since("8"))
    with pytest.raises(CursorLost):
        asyncio.run(feed(tmp_path, Google([refused(404)], {})).since("8"))


def test_gmail_announces_the_inbox_and_the_address_stays_unreadable(tmp_path):
    google = Google([], {})
    begun = asyncio.run(feed(tmp_path, google).begin())
    assert google.asked[0]["labelIds"] == ["INBOX"] and begun.cursor == "77"
    assert begun.lookup == MailLookup(TokenStore(tmp_path))(" asha@x.com")
    assert "asha" not in begun.lookup.lower()
    assert begun.lookup != MailLookup(TokenStore(tmp_path / "other"))("asha@x.com")


# What Google Pub/Sub delivers


class Stream(Future):
    def cancel(self):
        if not self.done():
            self.set_result(None)
        return True


class Subscriber:
    def __init__(self):
        self.streams, self.closed = [], 0

    def subscribe(self, name, callback, flow_control):
        self.tell = callback
        self.streams.append(Stream())
        return self.streams[-1]

    def close(self):
        self.closed += 1


class Told:
    def __init__(self, data):
        self.data, self.did = data, []

    def ack(self):
        self.did.append("ack")

    def modify_ack_deadline(self, seconds):
        self.did.append(seconds)

    def drop(self):
        self.did.append("drop")


def pubsub(**values):
    named = {"google_pubsub_topic": "t", "google_pubsub_subscription": "s"}
    return Settings(_env_file=None, google_pubsub_key_file="k.json", **{**named, **values})


def test_an_announcement_is_confirmed_only_after_the_work():
    async def test():
        heard, open_ = [], asyncio.Event()

        async def hear(address):
            await open_.wait()
            heard.append(address)
            if address == "bad":
                raise DomainError("no database")

        subscriber = Subscriber()
        push = GmailPush(pubsub(), hear, lambda: subscriber)
        push.open()
        await asyncio.sleep(0.1)
        said = [json.dumps({"emailAddress": a, "historyId": 1}).encode() for a in ("ok", "bad")]
        good, bad, odd = (Told(d) for d in (*said, b"[]"))
        for one in (good, bad, odd):
            await asyncio.to_thread(subscriber.tell, one)
        await asyncio.sleep(0.05)
        assert (good.did, bad.did, odd.did) == ([], [], ["ack"])
        open_.set()
        await asyncio.sleep(0.05)
        assert good.did == ["ack"] and bad.did == [60, "drop"]  # it comes back in a minute
        await push.close()
        assert subscriber.closed == 1 and subscriber.streams[0].done()

    asyncio.run(test())


def test_a_lost_connection_to_google_is_opened_again(monkeypatch, caplog):
    monkeypatch.setattr(push_module, "AGAIN_AFTER", 0.01)

    async def test():
        subscriber = Subscriber()
        push = GmailPush(pubsub(), None, lambda: subscriber)
        push.open()
        await asyncio.sleep(0.1)
        subscriber.streams[0].set_exception(RuntimeError("C:/keys/secret.json"))
        await asyncio.sleep(0.2)
        assert len(subscriber.streams) == 2
        await push.close()

    asyncio.run(test())
    assert "secret" not in caplog.text


def test_without_all_settings_nothing_listens():
    assert not GmailPush(pubsub(google_pubsub_topic=""), None).configured
    assert not GmailPush(Settings(_env_file=None), None).configured


# The routes


def test_the_page_reads_marks_and_chooses(tmp_path):
    container = make(
        tmp_path, google_pubsub_topic="t", google_pubsub_subscription="s",
        google_pubsub_key_file="k.json",
    )  # fmt: skip
    client = browser(container)
    assert client.get("/api/arrivals").status_code == 401
    client.cookies.set("tl_session", container.sessions.create(uid(container, A)))
    assert client.get("/api/arrivals").json()["configured"] is False
    user = container.workspace(uid(container, A))
    store, mailbox, seen = Store(Watch("gmail", problem="Oh")), Feed(), []

    async def recent():
        return [replace(mail(1), id="00000000-0000-0000-0000-000000000001")]

    async def unseen():
        return 1

    async def mark(ids):
        seen.extend(ids)

    store.recent, store.unseen, store.seen = recent, unseen, mark
    user.arrivals, user.feeds = store, {"gmail": mailbox}
    found = client.get("/api/arrivals").json()
    assert found["unseen"] == 1 and found["items"][0]["title"] == "Plan 1"
    assert found["channels"] == {"gmail": {"on": True, "problem": "Oh"}}
    assert client.post("/api/arrivals/seen", json={"ids": [found["items"][0]["id"]]}).is_success
    assert len(seen) == 1
    assert client.put("/api/arrivals/settings", json={"channel": "gmail", "on": False}).is_success
    assert store.found["gmail"].on is False
    refused = client.put("/api/arrivals/settings", json={"channel": "teams", "on": True})
    assert refused.status_code == 400


def test_disconnecting_works_even_if_google_does_not_answer(tmp_path):
    container = make(tmp_path)
    client = browser(container)
    client.cookies.set("tl_session", container.sessions.create(uid(container, A)))
    user = container.workspace(uid(container, A))
    user.gmail._tokens.save("gmail", {"token": "t", "refresh_token": "r"})
    assert user.gmail.connected
    assert client.delete("/api/connections/gmail").status_code == 204
    assert not user.gmail.connected
