"""A pretend company with pretend bots: no AI, ERP or database.

Karthik manages Palani and Kumaresan. Eli and Dev are in Kumaresan's team, Mia and Raj in Palani's.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime

from assistant.application import tracing
from assistant.application.ports.requests import (
    BotAnswer,
    BotRequest,
    Checked,
    Line,
    Member,
    Profile,
    Told,
)
from assistant.domain.policies.access import OWNER_TIME
from assistant.domain.policies.team_chart import Chart, Place

KARTHIK, PALANI, KUMARESAN = "karthik@x.com", "palani@x.com", "kumaresan@x.com"
ELI, DEV, MIA, RAJ = "eli@x.com", "dev@x.com", "mia@x.com", "raj@x.com"
PEOPLE = [
    (KARTHIK, "Karthik V", "Manager", ""),
    (PALANI, "Palani M", "Team lead", KARTHIK),
    (KUMARESAN, "Kumaresan S", "Team lead", KARTHIK),
    (ELI, "Eli Thomas", "Designer", KUMARESAN),
    (DEV, "Dev Thomas", "Designer", KUMARESAN),
    (MIA, "Mia Rao", "Developer", PALANI),
    (RAJ, "Raj Iyer", "Tester", PALANI),
]
ROLES = {"Manager": "pm", "Team lead": "tl"}
# Emails are for reading the tests. The app goes by the ID of the identity.
ID = {email: str(uuid.uuid5(uuid.NAMESPACE_URL, email)) for email, *_ in PEOPLE}
EMAIL = {user_id: email for email, user_id in ID.items()}
PROJECTS = {PALANI: ["Client portal"], ELI: ["Banner"], DEV: ["Brochure"], MIA: ["Payments"]}


class Org:
    """Like PostgresOrgChart, in memory."""

    configured = True

    def __init__(self):
        self.now = Chart()
        for email, name, title, leader in PEOPLE:
            self.put(email, ROLES.get(title, "employee"), leader, name=name, title=title)

    def put(self, email, role, leader="", **values):
        old = self.now.places.get(ID[email]) or Place(ID[email], "", role)
        values |= {"role": role, "reports_to": ID.get(leader, "")}
        self.now = self.now.placed(replace(old, **values))

    def leaves(self, email):
        places = dict(self.now.places)
        places[ID[email]] = replace(places[ID[email]], active=False)
        self.now = Chart(places)

    async def chart(self):
        return self.now

    async def employees(self):
        return {f"E-{email}": user_id for email, user_id in ID.items()}


def now():
    return datetime.now(UTC)


class Store:
    """Like PostgresRequests, in memory. The integration tests check the real one."""

    configured = True

    def __init__(self, joined=tuple(p[0] for p in PEOPLE)):
        self.bots = {
            ID[e]: Profile(str(uuid.uuid4()), ID[e], projects=PROJECTS.get(e, []), updated_at=now())
            for e in joined
        }
        self.choices, self.requests, self.log, self.exchanges = {}, {}, [], {}
        self.began = {}  # exchange -> who began it, if someone else passed it on

    def bot(self, email):
        return self.bots[ID[email]].bot_id

    async def save_profile(self, owner, name, role, projects):
        old = self.bots.get(owner) or Profile(str(uuid.uuid4()), owner)
        kept = old.projects if projects is None else projects
        self.bots[owner] = replace(old, name=name, role=role, projects=kept, updated_at=now())
        return self.bots[owner]

    async def profile(self, owner):
        return self.bots.get(owner)

    async def people(self, owners):
        names = {email: name for email, name, *_ in PEOPLE}
        return {o: Member(EMAIL[o], names[EMAIL[o]]) for o in owners if o in EMAIL}

    async def profiles(self, owners):
        return {o: self.bots[o] for o in owners if o in self.bots}

    async def profile_of(self, bot_id):
        return next((p for p in self.bots.values() if p.bot_id == bot_id), None)

    async def sharing(self, owner):
        return dict(self.choices.get(owner, {}))

    async def save_sharing(self, owner, request, choice):
        self.choices.setdefault(owner, {})[request] = choice

    async def create(
        self, request_id, requester, owner, topics, question, leg=None, origin="", wanted="",
        draft="", until=None,
    ):
        if request_id in self.requests:
            return self.requests[request_id], False
        made = BotRequest(
            request_id, requester, owner, topics, question, "drafting",
            created_at=now(), expires_at=leg.expires_at if leg else until or now() + OWNER_TIME,
            trace=tracing.origin(), leg=leg.id if leg else "", origin=origin, wanted=wanted,
            draft=draft, notice=bool(leg and leg.notice),
        )  # fmt: skip
        self.requests[request_id] = made
        return made, True

    async def extend(self, requester, request_id, until):
        found = self.requests.get(request_id)
        if found and found.requester == requester:
            self.change(request_id, ("drafting", "pending"), expires_at=until)

    async def get(self, request_id):
        return self.requests.get(request_id)

    async def waiting(self, owner):
        waits = ("drafting", "pending")
        return [r for r in self.requests.values() if r.owner == owner and r.status in waits]

    async def drafting(self):
        return [r for r in self.requests.values() if r.status == "drafting"]

    def change(self, request_id, was, **values):
        found = self.requests.get(request_id)
        if not found or found.status not in was:
            return False
        self.requests[request_id] = replace(found, **values)
        return True

    async def save_draft(self, request_id, draft, note, say=""):
        found = self.requests.get(request_id)
        talk = [*found.talk, *([Line("assistant", say)] if say else [])] if found else []
        return self.change(
            request_id, ("drafting",), status="pending", draft=draft, note=note, talk=talk
        )

    async def tell(self, owner, request_id, talk, draft):
        found = self.requests.get(request_id)
        values = {"status": "drafting", "talk": talk, "draft": draft, "note": ""}
        if found and found.owner == owner and self.change(request_id, ("pending",), **values):
            return self.requests[request_id]

    async def redraft(self, owner, request_id):
        found = self.requests.get(request_id)
        if not found or found.owner != owner:
            return None
        if self.change(request_id, ("pending",), status="drafting", note=""):
            return self.requests[request_id]

    async def decide(self, owner, request_id, status, answer):
        found = self.requests.get(request_id)
        if not found or found.owner != owner:
            return False
        return self.change(
            request_id, ("drafting", "pending"),
            status=status, answer=answer, question="", draft="", note="", wanted="", talk=[],
        )  # fmt: skip

    async def withdraw(self, requester, request_id):
        found = self.requests.get(request_id)
        if found and found.requester == requester:
            waits = found.status in ("drafting", "pending")
            status = "withdrawn" if waits else found.status
            self.change(
                request_id, (found.status,), status=status, question="", draft="", answer="",
                wanted="", talk=[],
            )

    async def save_exchange(self, owner, exchange):
        self.exchanges[owner, exchange.id] = exchange

    async def save_steps(self, owner, exchange_ids, steps):
        for key in ((owner, i) for i in exchange_ids if (owner, i) in self.exchanges):
            self.exchanges[key] = replace(self.exchanges[key], steps=steps)

    async def exchange(self, owner, exchange_id):
        return self.exchanges.get((owner, exchange_id))

    async def record(self, requester, owner, request, outcome, exchange, origin=""):
        self.log.append((requester, owner, exchange, str(request), str(outcome)))
        self.began[exchange] = origin

    async def log_about(self, owner):
        return [
            {"id": i, "at": now(), "requester": r, "request": q, "outcome": o, "exchange": e,
             "origin": self.began[e]}
            for i, (r, who, e, q, o) in reversed(list(enumerate(self.log)))
            if who == owner
        ]


class Legs:
    """Like PostgresLegs, in memory."""

    def __init__(self):
        self.rows = {}

    async def get(self, leg_id):
        return self.rows.get(leg_id)

    async def tree(self, root):
        return [leg for leg in self.rows.values() if leg.root == root]

    async def begin(self, root):
        self.rows.setdefault(root.id, root)

    async def save(self, leg, children=()):
        old = self.rows.get(leg.id)
        if not old or not old.open:
            return False
        self.rows[leg.id] = leg
        self.rows.update({child.id: child for child in children})
        return True

    async def extend(self, root, until):
        for leg in await self.tree(root):
            if leg.open:
                self.rows[leg.id] = replace(leg, expires_at=until)

    async def forget(self, root):
        self.rows = {k: leg for k, leg in self.rows.items() if leg.root != root}


class PretendBots:
    """Answers with fixed text, and remembers what it was asked and with which sources."""

    def __init__(self, sources=("erp", "teams", "gmail")):
        self.sources = {p[0]: set(sources) for p in PEOPLE}
        self.asked, self.fails, self.about = [], {}, []
        self.checked, self.combined, self.no_summary = [], [], False
        self.gaps = {}  # whose answer leaves what open
        self.settled = {}  # which words of the question it answers
        self.empty = set()  # who only says what they cannot see
        self.looked = {}  # who opened only some of what they may
        self.doubts, self.only_closed = {}, {}  # who is not sure, or lacks what is not shared
        self.closed, self.unread = [], []
        self.failed, self.broken, self.told, self.reviewed = {}, {}, [], []
        self.evidence, self.unproven = [], set()  # what the check saw; who says what nobody knows

    async def connected(self, owner):
        return self.sources[EMAIL[owner]]

    async def useful(self, question, topics):
        return topics

    async def review(self, question, answer, own, closed=(), unread=(), evidence=""):
        self.evidence.append(evidence)
        who = answer.split(" says")[0]
        self.checked.append((question, answer))
        self.reviewed.append((who, own))
        self.closed.append(list(closed))
        self.unread.append(list(unread))
        found = self.gaps.get(who, "")
        if isinstance(found, Exception):
            raise found
        return Checked(
            [p.removeprefix("- ") for p in found.splitlines()], who not in self.empty,
            self.doubts.get(who, []), self.only_closed.get(who, []) if closed else [],
            self.settled.get(who, []),
        )  # fmt: skip

    async def problems(self, owner, sources):
        return self.broken.get(EMAIL[owner], [])

    async def talk(self, owner, asker, name, question, talk, draft, sources):
        self.told.append((EMAIL[owner], asker, question, [t.text for t in talk], draft, sources))
        if failures := self.fails.get(EMAIL[owner]):
            problem = failures.pop(0)
            if callable(problem):
                await problem()
            elif problem:
                raise problem
        return Told("Noted. Anything else?", f"{draft} {talk[-1].text}".strip())

    async def combine(self, question, said):
        self.combined.append((question, said))
        if self.no_summary:
            raise ConnectionError("away")
        return f"SUMMARY of {len(said)}"

    async def answer(self, owner, asker, name, question, sources, about=()):
        owner = EMAIL[owner]
        self.about.append((owner, list(about)))
        self.asked.append((owner, asker, question, sources))
        if failures := self.fails.get(owner):
            problem = failures.pop(0)
            if callable(problem):
                await problem()
            elif problem:
                raise problem
        looked = self.looked.get(owner, sorted(sources))
        return BotAnswer(
            f"{owner} says: fine.", failed=self.failed.get(owner, []), looked=looked,
            evidence=f"RECORDS of {owner}", unproven=owner in self.unproven,
        )  # fmt: skip

    @property
    def who(self):
        return sorted({owner for owner, *_ in self.asked})


class PretendJev:
    """Scores by the words that a question and a person's work share."""

    def __init__(self, configured=True, fails=False):
        self.configured, self.fails, self.sent = configured, fails, []

    async def score(self, state, questions):
        self.sent.append((state, questions))
        if self.fails:
            raise ConnectionError("away")
        words = {w.strip("?,.").lower() for w in state.split() if len(w) > 5}
        about = {k: q.split("question?", 1)[1].lower() for k, q in questions.items()}
        return {k: 0.9 if any(w in text for w in words) else 0.1 for k, text in about.items()}
