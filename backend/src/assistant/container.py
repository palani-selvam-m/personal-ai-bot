"""Connects adapters to ports."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta
from functools import partial
from threading import Lock
from zoneinfo import ZoneInfo

from assistant.application import tracing
from assistant.application.breaker import Breaker
from assistant.application.ports.actions import ActionStorePort
from assistant.application.ports.arrivals import Feed
from assistant.application.ports.changes import ChangeStorePort, RulesPort
from assistant.application.ports.conversations import ConversationPort
from assistant.application.ports.jobs import JobStorePort
from assistant.application.ports.live import SILENT, LivePort
from assistant.application.ports.memory import MemoryPort
from assistant.application.ports.queue import QueuePort
from assistant.application.ports.ratings import RatingPort
from assistant.application.ports.runs import RunStorePort
from assistant.application.use_cases.ask_agent import AskAgent
from assistant.application.use_cases.ask_people import AskPeople
from assistant.application.use_cases.confirm_identity import ConfirmIdentity
from assistant.application.use_cases.decide_actions import DecideActions
from assistant.application.use_cases.decide_changes import DecideChanges
from assistant.application.use_cases.find_people import FindPeople
from assistant.application.use_cases.keep_notes import KeepNotes
from assistant.application.use_cases.manage_jobs import ManageJobs
from assistant.application.use_cases.notice_arrivals import Inbox, NoticeArrivals
from assistant.application.use_cases.orchestrator import Orchestrator, request_id_of
from assistant.application.use_cases.queue_questions import QueueQuestions
from assistant.application.use_cases.run_answers import RunAnswers
from assistant.application.use_cases.run_chain import RunChain
from assistant.application.use_cases.run_jobs import RunEveryonesJobs, RunJobs
from assistant.config import Settings
from assistant.domain.entities.arrival import Arrival, Channel
from assistant.domain.entities.identity import SINGLE_USER, Identity
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAX_WORKING, MAX_WORKING_FREE
from assistant.infrastructure.a2a.client import A2ANetwork
from assistant.infrastructure.a2a.passes import Passes
from assistant.infrastructure.agent.answer_for_others import Bots
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.news import TellNews
from assistant.infrastructure.agent.summarise import SummariseReplies
from assistant.infrastructure.agent.take_notes import TakeNotes
from assistant.infrastructure.arrivals.gmail_feed import GmailFeed
from assistant.infrastructure.arrivals.gmail_push import GmailPush
from assistant.infrastructure.arrivals.keeper import Keeper
from assistant.infrastructure.arrivals.lookup import MailLookup
from assistant.infrastructure.arrivals.teams_feed import TeamsFeed
from assistant.infrastructure.arrivals.teams_watch import TeamsProcess, TeamsWatch
from assistant.infrastructure.live.hub import LiveHub
from assistant.infrastructure.models.chat import embed
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.observability.dashboard import Dashboard
from assistant.infrastructure.observability.langfuse import Langfuse
from assistant.infrastructure.observability.writer import TraceWriter
from assistant.infrastructure.org.erp_identity import ErpSignIn
from assistant.infrastructure.org.profiles import Profiles
from assistant.infrastructure.org.still_employed import StillEmployed
from assistant.infrastructure.persistence.actions import PostgresActions
from assistant.infrastructure.persistence.arrivals import (
    PostgresArrivalRegistry,
    PostgresArrivals,
)
from assistant.infrastructure.persistence.changes import PostgresChanges, PostgresRules
from assistant.infrastructure.persistence.cleanup import Cleanup
from assistant.infrastructure.persistence.conversations import PostgresConversations
from assistant.infrastructure.persistence.feedback import FeedbackLog
from assistant.infrastructure.persistence.jobs import PostgresJobRegistry, PostgresJobs
from assistant.infrastructure.persistence.legs import PostgresLegs
from assistant.infrastructure.persistence.memories import PostgresMemories
from assistant.infrastructure.persistence.notes import (
    NOTE_NUMBERS,
    PostgresNotes,
    PostgresQuietChats,
)
from assistant.infrastructure.persistence.org_chart import PostgresOrgChart
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.persistence.queue import PostgresQueue
from assistant.infrastructure.persistence.ratings import Examples, PostgresRatings
from assistant.infrastructure.persistence.requests import PostgresRequests
from assistant.infrastructure.persistence.runs import PostgresRuns
from assistant.infrastructure.persistence.traces import PostgresTraces
from assistant.infrastructure.persistence.turns import PostgresTurns
from assistant.infrastructure.persistence.vault import APP, Vault, VaultTokenStore
from assistant.infrastructure.scheduler.quiet_chats import NoteQuietChats
from assistant.infrastructure.scheduler.runtime import Scheduler
from assistant.infrastructure.security.connection_config import (
    ConnectionConfig,
    UserConnectionConfig,
)
from assistant.infrastructure.security.desktop_links import DesktopLinks
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys
from assistant.infrastructure.security.sessions import Sessions
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.changes import ChangeRunner
from assistant.infrastructure.sources.erp_actions import ErpActionRunner, ErpRecords
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.infrastructure.sources.gmail import Gmail
from assistant.infrastructure.sources.mcp import McpSources, UserMcpSources
from assistant.infrastructure.sources.microsoft import MicrosoftClient, Outlook
from assistant.infrastructure.sources.own_data import OwnData, OwnMcp
from assistant.infrastructure.sources.teams_auth import TeamsAuth
from assistant.infrastructure.sources.teams_messages import TeamsMessenger


@dataclass
class Assistant:
    """What one user asked, taught and started. Nothing in it reaches another user's."""

    memories: MemoryPort
    conversations: ConversationPort
    actions: ActionStorePort
    rules: RulesPort  # what this user lets their bot change
    changes: ChangeStorePort  # what waits for their click because of that
    jobs: JobStorePort
    runs: RunStorePort  # questions being answered at the moment
    queue: QueuePort  # those that wait until the one before is answered
    ask_agent: AskAgent
    decide_actions: DecideActions
    decide_changes: DecideChanges
    manage_jobs: ManageJobs
    run_jobs: RunJobs
    arrivals: PostgresArrivals
    ratings: RatingPort  # what they thought of their answers
    notes: KeepNotes  # about their chats, so that a matter can be picked up later


@dataclass(kw_only=True)
class Workspace(Assistant):
    """One user's connections and assistant."""

    identity: Identity
    gmail: Gmail
    mcp: McpSources
    teams: TeamsAuth
    erp_oauth: ErpOAuth
    config: ConnectionConfig
    outlook: Outlook | None = None  # only for signed-in users
    feeds: Mapping[Channel, Feed] = field(default_factory=dict)  # the same: new messages


@dataclass(kw_only=True)
class Container(Assistant):
    settings: Settings
    store: TokenStore
    vault: Vault  # identities and their connections
    postgres: Postgres  # memory, chats, approvals and follow-ups
    scheduler: Scheduler
    config: ConnectionConfig
    sessions: Sessions
    desktop_links: DesktopLinks
    microsoft: MicrosoftClient
    erp_sign_in: ErpSignIn
    confirm_identity: ConfirmIdentity
    still_employed: StillEmployed
    jev: JevRouter
    # These and the inherited fields are not tied to a user: used by the CLI, and by the HTTP
    # routes while onboarding is off.
    gmail: Gmail
    erp_oauth: ErpOAuth
    mcp: McpSources
    teams: TeamsAuth
    # Between people's bots. `network` carries the questions, `orchestrator` decides on them.
    request_store: PostgresRequests
    org: PostgresOrgChart
    profiles: Profiles
    passes: Passes
    network: A2ANetwork
    orchestrator: Orchestrator
    chain: RunChain
    breaker: Breaker  # stops bots from answering each other when that keeps failing
    feedback: FeedbackLog  # ratings while there is no database
    examples: Examples  # rated answers whose users let the developer use them
    # What everyone's use of the app looks like, for administrators.
    traces: PostgresTraces
    dashboard: Dashboard
    trace_writer: TraceWriter
    langfuse: Langfuse
    tracer: tracing.Tracer
    live: LiveHub  # everyone's open pages
    run_answers: RunAnswers
    questions: QueueQuestions
    cleanup: Cleanup
    quiet_chats: NoteQuietChats
    # New messages in everyone's mail and chats.
    notice: NoticeArrivals
    gmail_push: GmailPush
    keeper: Keeper
    teams_process: TeamsProcess
    teams_watch: TeamsWatch
    _workspaces: dict[str, Workspace] = field(default_factory=dict)
    _building: Lock = field(default_factory=Lock)

    def shared_workspace(self) -> Workspace:
        """The single user's connections, used while onboarding is off."""
        return Workspace(
            identity=SINGLE_USER,
            gmail=self.gmail,
            mcp=self.mcp,
            teams=self.teams,
            erp_oauth=self.erp_oauth,
            config=self.config,
            **{f.name: getattr(self, f.name) for f in fields(Assistant)},
        )

    async def single_user(self) -> Workspace:
        await asyncio.to_thread(self.read_connections)
        return self.shared_workspace()

    async def person(self, user_id: str) -> Identity | None:
        """Whom a sign-in cookie names, as the ERP last knew them. May wait for the database."""
        user = await asyncio.to_thread(self.vault.identity, user_id)
        if user and user.ready:
            await asyncio.to_thread(self.read_connections, user_id)
            user = await self.still_employed(user)
        return user

    async def may_use(self, user_id: str) -> bool:
        """For what goes on after the request it began with."""
        if not self.settings.onboarding_enabled:
            return True
        user = await self.person(user_id)
        return bool(user and user.ready)

    async def confirm(self, state: str, code: str, user: Identity | None = None) -> Identity:
        """Finishes an ERP sign-in, which both signs someone in and connects their ERP.

        For a `user` who is signed in already, it is kept only if it is their own account."""
        attempt = await asyncio.to_thread(self.erp_sign_in.finish, state, code)
        try:
            employee = await self.erp_sign_in.employee(attempt)
            known = await asyncio.to_thread(self.confirm_identity, employee, user)
        except Exception:
            await asyncio.to_thread(attempt.oauth.sign_out)
            raise
        store = user_store(self.settings, self.vault, known.id)
        await asyncio.to_thread(self.erp_sign_in.keep, attempt, store)
        if user is None:
            await asyncio.to_thread(self.vault.signed_in, known.id)
        await self._resume_jobs(known.id)
        return known

    async def _resume_jobs(self, user_id: str) -> None:
        """Those that stopped because the ERP could not confirm their owner."""
        try:
            jobs = self.workspace(user_id).jobs
            for job in await jobs.running() if jobs.configured else []:
                await self.scheduler.start(job)
        except Exception as error:  # they start again with the app
            logging.getLogger("assistant").info("Jobs were not resumed: %s", error)

    def workspace(self, user_id: str) -> Workspace:
        # Cached because sign-ins in progress are held in these objects. The page asks for several
        # things at once, and two copies would renew the same sign-in against each other.
        user = self.vault.identity(user_id)
        if user is None:
            raise DomainError("That user does not exist.")
        with self._building:
            kept = self._workspaces.get(user_id)
            if kept is None or _known_as(kept.identity) != _known_as(user):
                kept = self._workspaces[user_id] = self._build_workspace(user)
            return kept

    def _build_workspace(self, user: Identity) -> Workspace:
        store = user_store(self.settings, self.vault, user.id)
        settings = self.settings.model_copy(update={"erp_mcp_token": "", "erp_mcp_command": ""})
        config = UserConnectionConfig(self.settings, self.store)
        gmail = Gmail(settings, config, store)
        erp_oauth = ErpOAuth(store, settings.erp_redirect_uri, client=settings.erp_client)
        mcp = UserMcpSources(settings, config, erp_oauth, store, user.id)
        outlook = Outlook(self.microsoft, store)
        find = FindPeople(self.org, self.request_store, self.jev)
        zone = ZoneInfo(settings.timezone)
        ask_people = AskPeople(
            user, find, self.request_store, self.network, lambda: datetime.now(zone), self.chain
        )
        own_data = partial(
            OwnData,
            user,
            zone,
            org=self.org,
            requests=self.request_store,
            connections=partial(_connected, config, gmail, outlook, mcp, erp_oauth),
            traces=self.traces,
        )
        assistant = build_assistant(
            settings,
            self.postgres,
            self.scheduler,
            self.jev,
            KnowledgeKeys(self.store),
            user.id,
            gmail,
            mcp,
            outlook,
            ask_people,
            partial(self.role_of, user.id),
            self.tracer,
            own_data if self.postgres.configured else None,
            self.live,
        )
        return Workspace(
            identity=user,
            gmail=gmail,
            mcp=mcp,
            teams=TeamsAuth(
                mcp,
                self.tracer.of(user.id),
                partial(self.live.changed, user.id, "connections"),
                partial(self.notice.connected, user.id, "teams"),
            ),
            erp_oauth=erp_oauth,
            config=config,
            outlook=outlook,
            feeds={
                "gmail": GmailFeed(gmail, settings.google_pubsub_topic, MailLookup(self.store)),
                "teams": TeamsFeed(user.id, mcp, self.teams_process, MailLookup(self.store)),
            },
            **vars(assistant),
        )

    async def role_of(self, user_id: str) -> str:
        """The role on the team chart. It is only for wording, so not knowing it is no error."""
        if not self.org.configured:
            return ""
        try:
            place = (await self.org.chart()).places.get(user_id)
        except DomainError:
            return ""
        return place.role if place else ""

    def read_connections(self, user_id: str = "") -> None:
        """Waits for the database here, in a thread, so that later uses do not hold up others."""
        try:
            if self.vault.configured:
                self.vault.rows(APP)
            if user_id:
                self.vault.rows(user_id)
        except DomainError:
            pass  # said where a connection is needed

    async def jobs_of(self, owner: str) -> RunJobs | None:
        """For work in the background. Jobs from the other mode wait until it is back, and those
        of someone who may not use the app at the moment wait until they may."""
        single = owner == SINGLE_USER.id
        if self.settings.onboarding_enabled:
            if single:
                return None
            user = await self.person(owner)
            return self.workspace(owner).run_jobs if user and user.ready else None
        await asyncio.to_thread(self.read_connections)
        return self.run_jobs if single else None

    async def inbox_of(self, user_id: str) -> Inbox | None:
        """For noticing new messages. Nothing is read for someone who may not use the app now."""
        if not self.settings.onboarding_enabled:
            return None
        user = await self.person(user_id)
        if not user or not user.ready:
            return None
        workspace = self.workspace(user_id)
        return Inbox(workspace.arrivals, workspace.feeds)

    async def teams_feed(self, user_id: str) -> TeamsFeed | None:
        inbox = await self.inbox_of(user_id)
        feed = inbox and inbox.feeds["teams"]
        return feed if feed and feed.connected else None

    async def wake(self, user_id: str, arrivals: Sequence[Arrival]) -> None:
        """Follow-ups that wait for a reply in Teams look at once, not in some minutes."""
        chats = {a.thread_id for a in arrivals if a.kind == "direct"}
        if chats and (jobs := await self.jobs_of(user_id)):
            await jobs.replied(chats, datetime.now(ZoneInfo(self.settings.timezone)))

    async def notes_of(self, user_id: str) -> KeepNotes | None:
        """For chats that have gone quiet. None for someone who may not use the app now."""
        if not self.settings.onboarding_enabled:
            return self.notes if user_id == SINGLE_USER.id else None
        user = await self.person(user_id)
        return self.workspace(user_id).notes if user and user.ready else None

    async def close_notes(self) -> None:
        everyones = [self.notes, *(w.notes for w in self._workspaces.values())]
        await asyncio.gather(*(notes.close() for notes in everyones))

    async def tell_asker(self, asker: str, request_id: str) -> None:
        """Someone answered or declined: the job of the asker that waits for it looks at once."""
        if jobs := await self.jobs_of(asker):
            now = datetime.now(ZoneInfo(self.settings.timezone))
            await jobs.answered(lambda job_id: request_id_of(asker, job_id) == request_id, now)


def _known_as(user: Identity) -> tuple[str, str]:
    return user.email, user.name


def _connected(
    config: ConnectionConfig, gmail: Gmail, outlook: Outlook, mcp: UserMcpSources, erp: ErpOAuth
) -> dict[str, str]:
    """How each of someone's own accounts stands, for them to read."""

    def state(connected: bool, broken: bool = False, account: str = "") -> str:
        if not connected:
            return "not connected"
        named = f" as {account}" if account else ""
        return f"connected{named}" + (", but it has to be connected again" if broken else "")

    return {
        "ERP": state(erp.signed_in(config.erp()["url"])),
        "Teams": state(mcp.teams_signed_in),
        "Gmail": state(gmail.connected, gmail.broken, gmail.account),
        "Outlook": state(outlook.connected, outlook.broken, outlook.account),
    }


def user_store(settings: Settings, vault: Vault, owner: str) -> VaultTokenStore:
    return VaultTokenStore(vault, settings.data_dir, settings.encryption_key, owner)


def build_assistant(
    settings: Settings,
    postgres: Postgres,
    scheduler: Scheduler,
    jev: JevRouter,
    keys: KnowledgeKeys,
    user_id: str,
    gmail: Gmail,
    mcp: McpSources,
    outlook: Outlook | None = None,
    ask_people: AskPeople | None = None,
    role: Callable[[], Awaitable[str]] | None = None,
    tracer: tracing.Tracer | None = None,
    own_data: Callable[..., OwnData] | None = None,  # it still needs the stores made here
    live: LivePort = SILENT,
) -> Assistant:
    tracer = (tracer or tracing.Tracer()).of(user_id)
    cipher = keys.of(user_id)
    memories = PostgresMemories(postgres, user_id, partial(embed, settings), cipher, live)
    note_store = PostgresNotes(
        postgres, user_id, partial(embed, settings, size=NOTE_NUMBERS), cipher,
        settings.chat_tokens, timedelta(days=settings.notes_keep_days),
    )  # fmt: skip
    notes = KeepNotes(note_store, TakeNotes(settings), settings.chat_tokens, tracer)
    conversations = PostgresConversations(postgres, user_id, cipher, live, note_store.forget)
    actions = PostgresActions(postgres, user_id, live)
    rules = PostgresRules(postgres, user_id)
    changes = PostgresChanges(postgres, user_id, cipher, live)
    jobs = PostgresJobs(postgres, user_id, cipher, live)
    arrivals = PostgresArrivals(postgres, user_id, cipher, live)
    zone = ZoneInfo(settings.timezone)
    own = own_data and OwnMcp(
        own_data(
            conversations=conversations, actions=actions, jobs=jobs, memories=memories,
            rules=rules, changes=changes, arrivals=arrivals,
        )
    )
    agent = LangGraphAgent(
        settings, gmail, mcp, jev, memories, outlook, ask_people, user_id, role, own=own,
        rules=rules, understands=True,
    )
    ask_agent = AskAgent(
        agent, conversations, actions, jobs, tracer, changes, notes, settings.chat_tokens
    )
    return Assistant(
        memories=memories,
        conversations=conversations,
        actions=actions,
        rules=rules,
        changes=changes,
        jobs=jobs,
        runs=PostgresRuns(postgres, user_id, cipher),
        queue=PostgresQueue(postgres, user_id, cipher, live),
        arrivals=arrivals,
        ratings=PostgresRatings(postgres, user_id, cipher),
        notes=notes,
        ask_agent=ask_agent,
        decide_actions=DecideActions(actions, ErpActionRunner(mcp), tracer),
        decide_changes=DecideChanges(changes, ChangeRunner(mcp, gmail), tracer),
        manage_jobs=ManageJobs(
            jobs,
            scheduler,
            lambda: datetime.now(zone),
            ask_people and ask_people.withdraw,
            tracer,
        ),
        run_jobs=RunJobs(
            jobs,
            TeamsMessenger(mcp),
            ErpRecords(mcp),
            SummariseReplies(settings),
            ask_agent,
            conversations,
            zone,
            ask_people and ask_people.ask_owner,
            ask_people and ask_people.withdraw,
            tracer,
            ask_people and ask_people.pass_on,
            TellNews(settings),
            ask_people and ask_people.notify,
        ),
    )


def build_container(settings: Settings | None = None) -> Container:
    settings = (settings or Settings()).for_hosting()
    vault = Vault(settings.database_url)
    if vault.configured:
        store = user_store(settings, vault, APP)
    else:
        store = TokenStore(settings.data_dir, settings.encryption_key)
    config = ConnectionConfig(settings, store)
    jev = JevRouter(settings.typesafe_api_key, settings.jev_model)
    gmail = Gmail(settings, config, store)
    erp_oauth = ErpOAuth(store, settings.erp_redirect_uri, client=settings.erp_client)
    mcp = McpSources(settings, config, erp_oauth)
    microsoft = MicrosoftClient(settings)
    postgres = Postgres(settings.database_url)
    keys = KnowledgeKeys(store)
    live = LiveHub()
    breaker = Breaker(store, partial(live.everyone, "bots"))
    request_store = PostgresRequests(postgres, keys, live)
    org = PostgresOrgChart(postgres)
    # What two servers must agree on. Without a database there is only one.
    turns = PostgresTurns(postgres) if settings.database_url else None
    passes = Passes(store, turns.spend if turns else None)
    bots = Bots(settings, jev, lambda user_id: container.workspace(user_id))
    legs = PostgresLegs(postgres, keys)
    network = A2ANetwork(passes)
    registry = PostgresJobRegistry(postgres, keys)
    # The scheduler finds each job's owner in the container, which is made after it.
    everyones = RunEveryonesJobs(registry, lambda owner: container.jobs_of(owner))
    scheduler = Scheduler(settings, registry, everyones)
    traces = PostgresTraces(postgres)
    langfuse = Langfuse(settings, store.key)
    dashboard = Dashboard(traces, live, settings.timezone)
    trace_writer = TraceWriter(traces, langfuse, dashboard.changed)
    tracer = tracing.Tracer(trace_writer)
    assistant = build_assistant(
        settings, postgres, scheduler, jev, keys, SINGLE_USER.id, gmail, mcp, tracer=tracer,
        live=live,
    )
    chain = RunChain(
        org,
        request_store,
        legs,
        network,
        bots,
        lambda asker, root: container.tell_asker(asker, root),
        tracer,
        working=MAX_WORKING_FREE if settings.ai_provider == "gemini" else MAX_WORKING,
        ai_calls=settings.max_ai_calls,
        turns=turns,
    )
    arrival_registry = PostgresArrivalRegistry(postgres)
    notice = NoticeArrivals(
        arrival_registry,
        lambda user_id: container.inbox_of(user_id),
        lambda user_id, arrivals: container.wake(user_id, arrivals),
    )
    teams_process = TeamsProcess(settings.teams_script())
    lookup = MailLookup(store)
    gmail_push = GmailPush(settings, lambda address: notice.heard("gmail", lookup(address)))
    # Whose account it is comes from the sign-in, so without one nothing is announced.
    announced: list[Channel] = []
    if settings.onboarding_enabled:
        announced += ["gmail"] if gmail_push.configured else []
        announced += ["teams"] if teams_process.usable else []
    run_answers = RunAnswers(live)
    container = Container(
        settings=settings,
        store=store,
        vault=vault,
        postgres=postgres,
        scheduler=scheduler,
        config=config,
        sessions=Sessions(store),
        desktop_links=DesktopLinks(),
        microsoft=microsoft,
        erp_sign_in=ErpSignIn(settings, UserConnectionConfig(settings, store), store),
        confirm_identity=ConfirmIdentity(vault),
        still_employed=StillEmployed(vault, lambda user_id: container.workspace(user_id)),
        jev=jev,
        gmail=gmail,
        erp_oauth=erp_oauth,
        mcp=mcp,
        teams=TeamsAuth(
            mcp, tracer.of(SINGLE_USER.id), partial(live.changed, SINGLE_USER.id, "connections")
        ),
        request_store=request_store,
        breaker=breaker,
        feedback=FeedbackLog(settings.data_dir),
        examples=Examples(postgres, keys),
        org=org,
        profiles=Profiles(request_store),
        passes=passes,
        network=network,
        chain=chain,
        orchestrator=Orchestrator(
            org,
            request_store,
            bots,
            lambda asker, request: container.tell_asker(asker, request),
            tracer,
            legs,
            chain.wake,
            turns,
            breaker,
        ),
        traces=traces,
        dashboard=dashboard,
        trace_writer=trace_writer,
        langfuse=langfuse,
        tracer=tracer,
        live=live,
        run_answers=run_answers,
        questions=QueueQuestions(run_answers, live, lambda user_id: container.may_use(user_id)),
        cleanup=Cleanup(
            postgres, settings.cleanup_enabled, timedelta(days=settings.notes_keep_days)
        ),
        quiet_chats=NoteQuietChats(
            PostgresQuietChats(postgres),
            lambda user_id: container.notes_of(user_id),
            timedelta(minutes=settings.notes_after_minutes),
        ),
        notice=notice,
        gmail_push=gmail_push,
        keeper=Keeper(notice, arrival_registry, announced, turns),
        teams_process=teams_process,
        teams_watch=TeamsWatch(
            teams_process,
            notice,
            arrival_registry,
            turns,
            lambda user_id: container.teams_feed(user_id),
            live.is_open,
        ),
        **vars(assistant),
    )
    return container
