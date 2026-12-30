"""One person's bot answering someone else: it can only read, and only what was agreed.

What it may use is decided by what it is given here. It gets no memory, no other people's bots,
and none of the sources that were not agreed, so nothing in the question can talk it into more.
"""

import asyncio
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool

from assistant.application.ports.requests import BotAnswer, Checked, Line, Told
from assistant.config import Settings
from assistant.domain.policies.access import SOURCES, RequestType
from assistant.infrastructure.agent import pass_on
from assistant.infrastructure.agent import talk as talking
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.sources import kind_of
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.sources.mcp import McpSources

WORDING = """The question is in {asker}'s own words: "I", "we" and "our" in it are {asker} and the
company. "Ask {first}" or "check with {first}" in it means that you are the one to answer. What
{asker} wants from their own mail or tasks is not for you."""

QUESTION = """{asker}, a colleague, asks about the work of {owner}, whose assistant you are. The
user in your instructions is {owner}. Answer {asker} directly, about {owner} in the third person.
Only answer the question, and leave out anything private or unrelated that you come across. Do not
offer to do anything. If the question has several parts, answer each of them. If you cannot tell
one from your sources, say so for that part. A record you may not read is no sign that there is
none: say that you cannot see it.
{wording}

The question: {question}"""

ABOUT_TEAM = """{asker}, a colleague, asks about {people}, who work for {owner}, whose assistant you
are. The user in your instructions is {owner}. Answer {asker} directly, about {people} in the third
person, from what {owner} can see. In the ERP, look up the records of {people}, not those of
{owner}. Look for every point of the question in all your sources, also in the mail and chats of
{owner}: whatever answers a point counts, whoever received it. If it came to {owner}, say so, and
never call it the mail of {people}. Only answer the question, and leave out anything private or
unrelated that you come across. Do not offer to do anything. If the question has several parts,
answer each of them. If you cannot
tell one from your sources, say so for that part: they are then asked themselves. A record you may
not read is no sign that there is none: say that you cannot see it.
{wording}

The question: {question}"""

LOOK = """Look this up for {owner}, whose assistant you are and who is the user in your
instructions. Tell what you found, with where it is from. If you found nothing, say what you looked
for and where. Do not offer to do anything, and never say that you will look:
this is your only turn.

{what}

{owner} put it like this: {words}"""

RECORDS = ("Task", "Project")
# When someone is away, never why, and not what they have left.
LEAVE = "Leave Application"
LEAVE_FIELDS = {
    "name", "employee", "employee_name", "from_date", "to_date", "half_day", "status",
    "workflow_state",
}  # fmt: skip
# Enough to find the owner's tasks. An employee record also holds pay and private details.
PERSON_FIELDS = {"name", "employee_name", "user_id", "status", "designation"}
READS = {"get_current_user", "get_schema", "get_list", "count_docs", "get_doc"}
ARGUMENTS = {
    "get_current_user": set(),
    "get_schema": {"doctype"},
    "get_list": {"doctype", "filters", "or_filters", "fields", "order_by", "limit", "start"},
    "count_docs": {"doctype", "filters", "or_filters", "group_by"},
    "get_doc": {"doctype", "name"},
}
FIELD = re.compile(r"[a-z][a-z0-9_]*")
ORDER = re.compile(r"[a-z][a-z0-9_]*( (asc|desc))?(, ?[a-z][a-z0-9_]*( (asc|desc))?)*", re.I)


def refusal(tool: str, args: dict[str, Any]) -> str:
    """Why this lookup is not allowed for someone else, or ""."""
    args = {k: v for k, v in args.items() if v is not None}
    if set(args) - ARGUMENTS[tool]:
        return "That option is not available here."
    if tool == "get_current_user":
        return ""
    doctype = args.get("doctype")
    if doctype == "Employee" and tool == "get_list":
        allowed = PERSON_FIELDS
        if not args.get("fields"):
            return f"Name the fields you need, from: {', '.join(sorted(allowed))}."
    elif doctype == LEAVE and tool != "get_doc":
        allowed = LEAVE_FIELDS
        if tool == "get_list" and not args.get("fields"):
            return f"Name the fields you need, from: {', '.join(sorted(allowed))}."
    elif doctype in RECORDS:
        allowed = None
    else:
        return f"Only these can be read here: {', '.join((*RECORDS, LEAVE))}."
    try:
        # A name with a dot or a bracket would reach into other records.
        named = _named(args.get("filters"), doctype) + _named(args.get("or_filters"), doctype)
        named += args.get("fields") or []
        named += [args["group_by"]] if args.get("group_by") else []
        if any(not FIELD.fullmatch(f) for f in named if f != "*") or (allowed and "*" in named):
            return "Use plain field names of this record only."
        if allowed and set(named) - allowed:
            return f"Only these fields can be read here: {', '.join(sorted(allowed))}."
        order = args.get("order_by") or ""
        if order and (not ORDER.fullmatch(order) or allowed):
            return "Order by plain field names of this record only."
    except (TypeError, ValueError, AttributeError):
        return "Write filters as [field, operator, value]."
    return ""


def _named(filters: Any, doctype: str) -> list[str]:
    """The fields that the filters look at."""
    if not filters:
        return []
    if isinstance(filters, dict):
        return list(filters)
    if not isinstance(filters, list):
        raise ValueError("not a list")
    if not isinstance(filters[0], list):
        filters = [filters]
    fields = []
    for item in filters:
        if not isinstance(item, list):
            raise ValueError("not a filter")
        if len(item) == 4:
            if item[0] != doctype:
                raise ValueError("another record")
            item = item[1:]
        if len(item) != 3:
            raise ValueError("not a filter")
        fields.append(item[0])
    return fields


def _guarded(tool: BaseTool) -> BaseTool:
    async def call(**args: Any) -> Any:
        if problem := refusal(tool.name, args):
            return f"Not allowed. {problem}"
        return await tool.ainvoke({k: v for k, v in args.items() if v is not None})

    return StructuredTool(
        name=tool.name,
        description=tool.description,
        args_schema=tool.args_schema,
        metadata=tool.metadata,
        coroutine=call,
        handle_tool_error=True,
    )


class AgreedSources:
    """The person's connections, without those that were not agreed."""

    def __init__(self, mcp: McpSources, agreed: set[str]) -> None:
        self._mcp = mcp
        self._agreed = agreed

    @property
    def configured(self) -> list[str]:
        return [name for name in self._mcp.configured if name in self._agreed]

    @asynccontextmanager
    async def tools(self, source: str) -> AsyncIterator[list[BaseTool]]:
        if source not in self._agreed:
            raise PermissionError(f"{source} was not agreed.")
        async with self._mcp.tools(source) as tools:
            if source == "erp":
                tools = [_guarded(t) for t in tools if t.name in READS]
            yield tools


class NoMail:
    connected = False

    def tools(self) -> list[BaseTool]:
        return []


class Bots:
    """Everyone's bots, for the orchestrator. `workspace` gives one person's connections."""

    def __init__(
        self,
        settings: Settings,
        jev: JevRouter,
        workspace: Callable[[str], Any],
    ) -> None:
        self._settings = settings
        self._jev = jev
        self._workspace = workspace

    async def connected(self, owner: str) -> set[str]:
        # In a thread: it may have to read the owner's connections first.
        return await asyncio.to_thread(self._connected, owner)

    def _connected(self, owner: str) -> set[str]:
        person = self._workspace(owner)
        ready = {"erp": self._erp_ready(person), "teams": person.mcp.teams_signed_in}
        found = {s for s in person.mcp.configured if ready[s]}
        if person.gmail.connected:
            found.add("gmail")
        if person.outlook and person.outlook.connected:
            found.add("outlook")
        return found

    @staticmethod
    def _erp_ready(person: Any) -> bool:
        erp = person.config.erp()
        # Without an address it is a local program, which needs no sign-in.
        return not erp["url"] or person.erp_oauth.signed_in(erp["url"])

    async def useful(self, question: str, topics: list[RequestType]) -> list[RequestType]:
        if not self._jev.configured:
            return topics
        try:
            chosen = await self._jev.choose(question, [SOURCES[t][0] for t in topics])
        except Exception:  # then the asker sees one choice too many
            return topics
        return [t for t in topics if SOURCES[t][0] in chosen]

    async def answer(
        self,
        owner: str,
        asker: str,
        name: str,
        question: str,
        sources: set[str],
        about: list[str] = (),
    ) -> BotAnswer:
        wording = ABOUT_TEAM if about else QUESTION
        people = " and ".join(about)
        first = (people if about else name).split()[0]
        text = wording.format(
            asker=asker, owner=name, question=question, people=people,
            wording=WORDING.format(asker=asker, first=first),
        )  # fmt: skip
        return await self._read(owner, text, sources)

    async def _read(self, owner: str, text: str, sources: set[str]) -> BotAnswer:
        person = await asyncio.to_thread(self._workspace, owner)
        agent = LangGraphAgent(
            self._settings,
            person.gmail if "gmail" in sources else NoMail(),
            AgreedSources(person.mcp, sources),
            self._jev,
            outlook=person.outlook if "outlook" in sources else None,
        )
        answer = await agent.ask(text, [])
        # The warnings themselves can hold addresses and errors of the owner's connections.
        unclear = answer.warnings and not answer.failed
        warnings = ["Not everything could be checked."] if unclear else []
        if not answer.text.strip():
            raise ConnectionError("The sources gave nothing.")
        looked = {kind for name in answer.tools_used if (kind := kind_of(name))} | {*answer.failed}
        return BotAnswer(answer.text, warnings, answer.failed, sorted(looked))

    async def review(
        self, question: str, answer: str, own: bool, closed: list[str] = (), unread: list[str] = ()
    ) -> Checked:
        return await pass_on.review(self._settings, question, answer, own, closed, unread)

    async def problems(self, owner: str, sources: set[str]) -> list[str]:
        return await asyncio.to_thread(self._problems, owner, sources)

    def _problems(self, owner: str, sources: set[str]) -> list[str]:
        person = self._workspace(owner)
        mail = {"gmail": ("Gmail", person.gmail), "outlook": ("Outlook", person.outlook)}
        ended = [n for s, (n, box) in mail.items() if s in sources and box and box.broken]
        if "erp" in sources and "erp" in person.mcp.configured and not self._erp_ready(person):
            ended.append("ERP")
        return [
            f"I could not read your {n}: its sign-in has stopped working. Reconnect it under "
            "Connections, and then let me look again."
            for n in ended
        ]

    async def talk(
        self,
        owner: str,
        asker: str,
        name: str,
        question: str,
        talk: list[Line],
        draft: str,
        sources: set[str],
    ) -> Told:
        async def look_up(what: str, where: set[str]) -> BotAnswer:
            # Only the places the owner named, so that nothing after this can leave them out.
            text = LOOK.format(owner=name, what=what, words=talk[-1].text)
            return await self._read(owner, text, where & sources)

        return await talking.go_on(
            self._settings, name, asker, question, talk, draft, sources, look_up
        )

    async def combine(self, question: str, said: list[tuple[str, str]]) -> str:
        return await pass_on.combine(self._settings, question, said)
