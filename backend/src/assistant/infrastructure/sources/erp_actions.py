"""Reading and deciding ERP records that wait for approval.

ErpActionRunner is the only code in the app that changes anything in the ERP. It works from what
the user confirmed, and no model takes part.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

from langchain_core.tools import BaseTool

from assistant.application.ports.jobs import RecordState
from assistant.domain.entities.action import Action, Outcome
from assistant.domain.entities.job import Watch
from assistant.domain.errors import DomainError
from assistant.domain.policies.actions import workflow_action
from assistant.infrastructure.sources.mcp import McpSources

READS = ("get_list", "get_workflow_actions")
APPLY = "apply_workflow"
TIMEOUT = 60  # seconds for one call

FIELDS = {
    "Task": ("subject", "current_date"),
    "Leave Application": ("leave_type", "from_date", "to_date", "total_leave_days"),
}


EDITED = (
    "Not applied: this record changed after it was checked. Ask Autobot to check again."
)
GONE = "Not applied: this step is no longer available to you in the ERP."


class ErpRefused(DomainError):
    """The ERP answered, and the answer was no."""


@dataclass(frozen=True)
class Record:
    title: str
    person: str
    state: str
    modified: str
    next_states: dict[str, str]  # what the ERP lets this user do now, and where that leads


async def call(tools: dict[str, BaseTool], tool: str, /, **args):
    if tool not in tools:
        raise DomainError(f"The ERP tool {tool} is not available. Allow it under Connections.")
    call = {"type": "tool_call", "id": tool, "name": tool, "args": args}
    async with asyncio.timeout(TIMEOUT):
        reply = (await tools[tool].ainvoke(call)).text
    try:
        body = json.loads(reply)
    except ValueError:
        # Not the ERP's own answer, so it says nothing about what happened.
        raise DomainError(reply[:300] or "The ERP sent an empty answer.") from None
    if not isinstance(body, dict) or body.get("status") != "success":
        message = body.get("message") if isinstance(body, dict) else None
        raise ErpRefused(str(message or reply)[:300])
    return body.get("data")


def _title(doctype: str, row: dict) -> str:
    if doctype == "Task":
        return f"{row['subject']} (due {row['current_date'] or 'not set'})"
    days = f"{row['total_leave_days'] or 0:g}"
    return f"{row['leave_type']}, {row['from_date']} to {row['to_date']} ({days} days)"


async def read_record(tools: dict[str, BaseTool], doctype: str, name: str) -> Record:
    rows, workflow = await asyncio.gather(
        call(
            tools,
            "get_list",
            doctype=doctype,
            filters=[["name", "=", name]],
            fields=["name", "employee_name", "modified", *FIELDS[doctype]],
            limit=1,
        ),
        call(tools, "get_workflow_actions", doctype=doctype, name=name),
    )
    if not rows:
        raise ErpRefused(f"{name} was not found.")
    row = rows[0]
    return Record(
        title=_title(doctype, row),
        person=row["employee_name"] or "",
        state=workflow["current_state"] or "",
        modified=str(row["modified"]),
        next_states={a["action"]: a["next_state"] for a in workflow["actions"]},
    )


class ErpRecords:
    """Reads the state of a record that is being watched."""

    def __init__(self, mcp: McpSources) -> None:
        self._mcp = mcp

    async def state(self, watch: Watch) -> RecordState:
        async with self._mcp.tools_for_actions("erp", {"get_list"}) as found:
            tools = {tool.name: tool for tool in found}
            return (await read_state(tools, watch.doctype, watch.record))[0]


async def read_state(
    tools: dict[str, BaseTool], doctype: str, name: str
) -> tuple[RecordState, str, str]:
    """Its states, what it is about, and whose it is."""
    rows = await call(
        tools,
        "get_list",
        doctype=doctype,
        filters=[["name", "=", name]],
        fields=["name", "employee_name", "status", "workflow_state", *FIELDS[doctype]],
        limit=1,
    )
    if not rows:
        raise ErpRefused(f"{name} was not found.")
    row = rows[0]
    states = dict.fromkeys(s for s in (row["workflow_state"], row["status"]) if s)
    return RecordState(list(states)), _title(doctype, row), row["employee_name"] or ""


class ErpActionRunner:
    def __init__(self, mcp: McpSources) -> None:
        self._mcp = mcp

    async def run(self, actions: list[Action]) -> AsyncIterator[tuple[Action, Outcome]]:
        if not actions:
            return
        done: set[str] = set()
        try:
            async with self._mcp.tools_for_actions("erp", {*READS, APPLY}) as found:
                tools = {tool.name: tool for tool in found}
                for action in actions:
                    outcome = await self._run(tools, action)
                    done.add(action.id)
                    yield action, outcome
        except Exception as error:
            # Each action handles its own failures, so this was the connection, between actions.
            for action in actions:
                if action.id not in done:
                    yield action, Outcome("failed", f"Failed: couldn't connect to the ERP. {error}")

    async def _run(self, tools: dict[str, BaseTool], action: Action) -> Outcome:
        try:
            name = workflow_action(action.doctype, action.decision)
            record = await read_record(tools, action.doctype, action.record)
        except Exception as error:
            return Outcome("failed", f"Failed: {_text(error)}")
        if record.state != action.from_state:
            return Outcome("failed", f"No change needed: it's already {record.state}.")
        if record.modified != action.modified:
            return Outcome("failed", EDITED)
        if record.next_states.get(name) != action.to_state:
            return Outcome("failed", GONE)

        refusal = ""
        try:
            await call(
                tools,
                APPLY,
                doctype=action.doctype,
                name=action.record,
                action=name,
                expected_state=action.from_state,
            )
        except ErpRefused as error:
            refusal = str(error)
        except Exception:
            refusal = None  # no answer: it may or may not have happened
        # The record itself decides, not the reply.
        try:
            state = (await read_record(tools, action.doctype, action.record)).state
        except Exception:
            state = None
        if state == action.to_state:
            return Outcome("done", f"Now {state} in the ERP.")
        if refusal and state == action.from_state:
            return Outcome("failed", f"Rejected by the ERP: {refusal}")
        shown = f"It shows {state}." if state else "Couldn't verify the result."
        return Outcome(
            "unknown", f"The ERP didn't confirm this. {shown} Check the ERP before trying again."
        )


def _text(error: Exception) -> str:
    return str(error) or type(error).__name__
