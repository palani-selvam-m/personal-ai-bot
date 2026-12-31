"""New Teams messages, with the app's real Node program and a made-up connector: `teams.js` here
answers from a file, in the shape of the real one."""

import asyncio
import json
import shutil
import time
from dataclasses import replace

import pytest

from assistant.application.ports.arrivals import Due, SignInEnded
from assistant.application.use_cases.notice_arrivals import NoticeArrivals
from assistant.domain.entities.arrival import Watch
from assistant.domain.entities.job import Ask, Job, Person
from assistant.domain.errors import DomainError
from assistant.domain.policies.arrivals import not_chosen
from assistant.infrastructure.arrivals import teams_watch
from assistant.infrastructure.arrivals.teams_feed import TeamsFeed
from assistant.infrastructure.arrivals.teams_watch import TeamsProcess, TeamsWatch
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.teams_folder import TeamsFolder
from tests.unit.test_arrivals import Feed, Office

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
START = int(time.time() * 1000) - 60 * 60_000
CONNECTOR = """
import fs from 'node:fs';
const file = new URL('./world.json', import.meta.url);
export function createTeamsClient(getToken) {
  const world = async (what) => {
    const { token } = await getToken();
    const all = JSON.parse(fs.readFileSync(file, 'utf8'));
    fs.appendFileSync(new URL('./asked.txt', import.meta.url), `${token} ${what}\\n`);
    if (all.crash) process.exit(1);
    if (all.limited) throw Object.assign(new Error('limited, secret text'), { throttled: true });
    if (token === 'old') throw Object.assign(new Error('no'), { status: 401 });
    return all;
  };
  return {
    whoAmI: async () => ({ mri: (await world('who')).me }),
    listChats: async () => (await world('chats')).chats,
    getMessages: async (id, { since }) => {
      const chat = (await world('messages')).chats.find((c) => c.id === id);
      if (chat.gone) throw Object.assign(new Error('gone'), { status: 403 });
      return chat.messages.filter((m) => Date.parse(m.time) >= since);
    },
  };
}
"""


def iso(minutes):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(START / 1000 + minutes * 60))


def message(n, minutes, text="Hi", sender="Ravi", **more):
    return {"id": str(n), "from": sender, "isMine": False, "time": iso(minutes), "text": text,
            **more}  # fmt: skip


def chat(name, *messages, type="one-on-one", **more):
    return {"id": f"19:{name}", "title": name, "type": type, "messages": messages,
            "lastMessage": {"time": messages[-1]["time"]}, **more}  # fmt: skip


class Account:
    teams_signed_in = True

    def __init__(self, *tokens):
        self.tokens, self.given = list(tokens) or ["good"], 0

    async def teams_token(self):
        self.given += 1
        token = self.tokens.pop(0) if len(self.tokens) > 1 else self.tokens[0]
        if isinstance(token, Exception):
            raise token
        return token, time.time() + 3600


class World:
    def __init__(self, tmp_path):
        self.folder = tmp_path / "connector" / "src"
        (self.folder / "core").mkdir(parents=True)
        (tmp_path / "connector" / "package.json").write_text('{"type": "module"}')
        (self.folder / "core" / "teams.js").write_text(CONNECTOR)
        self.process = TeamsProcess(str(self.folder / "index.js"))
        self.account = Account()
        self.feed = TeamsFeed("a", self.account, self.process, lambda text: f"<{len(text)}>{text}")

    def is_now(self, *chats, **more):
        file = self.folder / "core" / "world.json"
        file.write_text(json.dumps({"me": "8:live:me", "chats": chats, **more}))

    def asked(self):
        file = self.folder / "core" / "asked.txt"
        found = file.read_text().splitlines() if file.exists() else []
        file.unlink(missing_ok=True)
        return found


def run(tmp_path, test):
    world = World(tmp_path)

    async def all_of_it():
        try:
            await test(world)
        finally:
            await world.process.close()

    asyncio.run(all_of_it())


@needs_node
def test_direct_messages_and_own_mentions_count_and_nothing_else(tmp_path):
    async def test(world):
        old = message(1, 0, "Old")
        world.is_now(chat("ravi", old))
        begun = await world.feed.begin()
        assert (await world.feed.since(begun.cursor)).arrivals == []
        me, other = [{"isMe": True}], [{"isMe": False}]
        world.is_now(
            chat("ravi", old, message(2, 5, "Can you look?"),
                 {**message(3, 6, "Mine"), "isMine": True},
                 message(4, 7, "Missed call", kind="call")),
            chat("Launch", message(5, 8, "Lunch?"), message(6, 9, "@Me see this", mentions=me),
                 message(7, 9, "@Asha", mentions=other), type="group"),
            chat("files", message(8, 10, "", "8:live:x", files=[{"name": "plan.pdf"}])),
            chat("left", message(9, 11), type="group", gone=True),
            chat("system", message(10, 12), type="system"),
        )  # fmt: skip
        news = await world.feed.since(begun.cursor)
        assert [(a.kind, a.sender, a.title, a.preview) for a in news.arrivals] == [
            ("direct", "Ravi", "Direct message", "Can you look?"),
            ("mention", "Ravi", "Mentioned you in Launch", "@Me see this"),
            ("direct", "Someone", "Direct message", "[plan.pdf]"),
        ]
        first = news.arrivals[0]
        assert first.thread_id == "19:ravi" and first.link.startswith("https://teams.live.com/l/")
        world.asked()
        assert (await world.feed.since(news.cursor)).arrivals == []
        assert world.asked() == ["good chats"]  # nothing newer: one request

    run(tmp_path, test)


@needs_node
def test_a_message_sent_in_the_same_moment_as_the_last_is_not_lost(tmp_path):
    async def test(world):
        world.is_now(chat("ravi", message(1, 0)), chat("asha", message(2, 0)))
        cursor = (await world.feed.begin()).cursor
        world.is_now(chat("ravi", message(3, 10)))
        news = await world.feed.since(cursor)
        world.is_now(chat("asha", message(4, 9), message(5, 11)))  # 4 showed up late
        later = await world.feed.since(news.cursor)
        assert {a.external_id.split("/")[1] for a in later.arrivals} == {"4", "5"}

    run(tmp_path, test)


@needs_node
def test_after_a_long_time_away_people_come_first_and_the_gap_is_said(tmp_path):
    async def test(world):
        world.is_now(chat("ravi", message(1, 0)))
        cursor = (await world.feed.begin()).cursor
        groups = [chat(f"g{n}", message(n, 20), type="group") for n in range(40)]
        world.is_now(*groups, chat("ravi", message(99, 5)))
        news = await world.feed.since(cursor)
        assert [a.kind for a in news.arrivals] == ["gap", "direct"]

    run(tmp_path, test)


@needs_node
def test_tokens_are_renewed_and_limits_and_crashes_are_survived(tmp_path):
    async def test(world):
        world.is_now(chat("ravi", message(1, 0)))
        world.account.tokens = ["old", "good"]
        assert await world.feed.newest() == START // 1000 * 1000
        assert world.account.given == 2
        world.is_now(crash=True)
        with pytest.raises(ConnectionError):
            await world.feed.newest()
        world.is_now(chat("ravi", message(1, 0)))
        await world.feed.newest()  # a new process
        world.is_now(limited=True)
        world.asked()
        for _ in range(3):
            with pytest.raises(DomainError) as said:
                await world.feed.newest()
            assert "secret" not in str(said.value)
        assert len(world.asked()) == 1  # then it leaves Microsoft alone for a while

    run(tmp_path, test)


@needs_node
def test_another_version_of_the_connector_only_switches_this_off(tmp_path):
    async def test(world):
        (world.folder / "core" / "teams.js").write_text("export const other = 1;")
        assert world.feed.connected
        with pytest.raises(DomainError):
            await world.feed.newest()
        assert not world.feed.connected

    run(tmp_path, test)
    assert not TeamsProcess("").usable


AUTH = """
import { readStore, writeStore } from './store.js';
export async function getSkypeToken() {
  const { refreshToken } = readStore();
  if (!refreshToken) throw new Error('Not signed in. Call teams_login');
  if (refreshToken === 'bad') throw Object.assign(new Error('x'), { authExpired: true });
  if (refreshToken === 'down') throw new Error('fetch failed, secret');
  writeStore({ refreshToken: 'second' });
  return { token: `for ${refreshToken}`, expiresAt: 5000 };
}
"""


@needs_node
def test_the_sign_in_is_renewed_in_one_place_and_an_ended_one_is_told_apart(tmp_path):
    from tests.unit.test_teams_folder import STORE

    source = tmp_path / "connector" / "src"
    source.mkdir(parents=True)
    (source / "store.js").write_text(STORE)
    (source / "auth.js").write_text(AUTH)
    (tmp_path / "connector" / "package.json").write_text('{"type": "module"}')
    store = TokenStore(tmp_path / "vault")
    folder = TeamsFolder(tmp_path / "in_use", str(source / "index.js"), store)

    async def test():
        store.save("teams", {"refreshToken": "first"})
        assert await folder.token() == ("for first", 5.0)
        assert store.load("teams") == {"refreshToken": "second"}
        assert not (tmp_path / "in_use").exists()
        store.save("teams", {"refreshToken": "bad"})
        with pytest.raises(SignInEnded):
            await folder.token()
        store.save("teams", {"refreshToken": "down"})
        with pytest.raises(ConnectionError) as error:
            await folder.token()
        assert "secret" not in str(error.value)

    asyncio.run(test())


# When it looks


class Teams:
    """A feed, and the registry and clock around it."""

    def __init__(self):
        self.now, self.open, self.newest_, self.fails = 1000.0, set(), 5, None
        self.wanted, self.asked, self.looks = ["a"], 0, 0
        self.watch = TeamsWatch(
            TeamsProcess(""), self, self, None, self.feed_of, self.open.__contains__,
            lambda: self.now,
        )  # fmt: skip

    async def watching(self, channel):
        return self.wanted

    async def feed_of(self, user_id):
        return self

    async def newest(self):
        self.asked += 1
        if self.fails:
            raise self.fails
        return self.newest_

    async def look(self, user_id, channel):
        self.looks += 1

    async def after(self, seconds):
        """How often it asked and looked in that time."""
        self.asked = self.looks = 0
        for _ in range(int(seconds / 5)):
            self.now += 5
            await asyncio.gather(*await self.watch.begin_due())
        return self.asked, self.looks


def test_it_asks_often_only_while_the_app_is_open_and_reads_only_what_is_new():
    async def test():
        teams = Teams()
        assert await teams.after(185) == (1, 1)
        assert (await teams.after(1800)) == (10, 0)
        teams.open.add("a")
        assert await teams.after(300) == (10, 0)
        teams.newest_ = 6
        assert await teams.after(60) == (2, 1)
        teams.wanted = []  # switched off
        await teams.after(20)
        assert await teams.after(600) == (0, 0)

    asyncio.run(test())


def test_it_slows_down_when_it_fails_and_then_says_so():
    async def test():
        teams = Teams()
        teams.open.add("a")
        await teams.after(30)
        teams.fails = OSError()
        assert await teams.after(90) == (2, 0)  # after 30 and 60 seconds more
        assert await teams.after(120) == (1, 1)  # the third: the user is told
        assert (await teams.after(3000))[0] <= 13  # never faster than every 5 minutes or so
        teams.fails = None
        await teams.after(600)
        teams.fails = DomainError("limited")
        assert await teams.after(30) == (1, 1)  # said at once

    asyncio.run(test())


def test_a_slow_account_holds_up_nobody():
    async def test():
        teams = Teams()
        teams.wanted, stuck = ["a", "b"], asyncio.Event()

        async def feed_of(user_id):
            if user_id == "a":
                await stuck.wait()
            return teams

        teams.watch._feed_of = feed_of
        teams.open |= {"a", "b"}
        for _ in range(24):
            teams.now += 5
            await teams.watch.begin_due()
            await asyncio.sleep(0)
            await asyncio.sleep(0)
        assert teams.asked >= 3
        await teams.watch.close()

    asyncio.run(test())


# With the rest of the app


def test_teams_begins_only_once_it_is_switched_on():
    assert not not_chosen("teams").on and not_chosen("gmail").on and not_chosen("outlook").on

    async def test():
        office = Office(a=Feed())
        office.inbox = office.inbox_of
        feed = office.feeds["a"]

        async def inbox_of(user_id):
            return replace(await office.inbox(user_id), feeds={"teams": feed})

        came = []

        async def woke(user_id, arrivals):
            came.append((user_id, [a.external_id for a in arrivals]))
            raise RuntimeError("must not matter")

        notice = NoticeArrivals(office, inbox_of, woke)
        await notice.keep_up(Due("a", "teams"))
        await notice.connected("a", "teams")
        assert feed.begins == 0
        await notice.turn("a", "teams", True)
        feed.mails = 1
        await notice.look("a", "teams")
        assert feed.begins == 1 and office.kept() == ["m0"] and came == [("a", ["m0"])]
        feed.fails, waits = SignInEnded("Sign in again."), []
        store, failed = office.stores["a"], office.stores["a"].failed

        async def noted(channel, problem, again):
            waits.append(again.days)
            await failed(channel, problem, again)

        store.failed = noted
        await notice.look("a", "teams")
        assert waits == [1] and store.found["teams"].problem == "Sign in again."
        assert isinstance(store.found["teams"], Watch)

    asyncio.run(test())


def test_a_reply_wakes_only_the_follow_up_that_waits_for_it():
    from types import SimpleNamespace

    from assistant.application.use_cases.run_jobs import RunJobs

    def job(name, chat_id, *states):
        ask = Ask.__new__(Ask)
        object.__setattr__(ask, "people", [Person("Ravi", chat_id)])
        messages = [SimpleNamespace(state=s) for s in states]
        return SimpleNamespace(id=name, details=ask, messages=messages)

    stepped = []

    class Jobs(RunJobs):
        def __init__(self, *jobs):
            async def running():
                return jobs

            self._store = SimpleNamespace(running=running)

        async def step(self, job_id, now):
            stepped.append(job_id)

    jobs = Jobs(job("its", "c1", "sent"), job("other", "c2", "sent"), job("busy", "c1", "sending"))
    asyncio.run(jobs.replied({"c1"}, None))
    assert stepped == ["its"] and Job
    assert teams_watch.PROGRAM.is_file()
