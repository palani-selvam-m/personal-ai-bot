"""What each person works on, from their own ERP. This is what questions are matched with."""

import logging
from datetime import UTC, datetime, timedelta

from assistant.application.ports.requests import Profile, RequestStore
from assistant.domain.entities.identity import Identity
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import (
    SHARING_DEFAULTS,
    RequestType,
    Sharing,
)
from assistant.infrastructure.org.erp_identity import LOOKUPS, employee_record
from assistant.infrastructure.sources.erp_actions import call
from assistant.infrastructure.sources.mcp import McpSources

FRESH = timedelta(days=1)
TRY_AGAIN = timedelta(minutes=10)  # without projects: the ERP may have been connected since
MAX_PROJECTS = 15
log = logging.getLogger("assistant")


class Profiles:
    def __init__(self, store: RequestStore) -> None:
        self._store = store

    async def refresh(self, user: Identity, mcp: McpSources, now: bool = False) -> None:
        """Makes this person's bot known, and their projects if they always share the ERP."""
        if not user.employee_id or not self._store.configured:
            return
        try:
            owner = user.id
            known = await self._store.profile(owner)
            if known and not now:
                fresh = FRESH if known.projects else TRY_AGAIN
                if datetime.now(UTC) - known.updated_at < fresh:
                    return
            sharing = await self._store.sharing(owner)
            topic = RequestType.TASK_STATUS
            shared = sharing.get(topic, SHARING_DEFAULTS[topic]) is Sharing.ALLOW
            role = known.role if known else ""
            await self._store.save_profile(owner, user.name, role, None if shared else [])
            if shared and "erp" in mcp.configured:
                await self._read(user, role, mcp)
        except DomainError as error:
            log.warning("A profile was not updated: %s", error)
        except Exception as error:  # the ERP is away: the projects stay as they were
            log.info("Projects could not be read: %s", type(error).__name__)

    async def _read(self, user: Identity, role: str, mcp: McpSources) -> Profile:
        async with mcp.tools_for_actions("erp", LOOKUPS) as found:
            tools = {tool.name: tool for tool in found}
            _, person = await employee_record(tools)
            if not person:
                return await self._store.save_profile(user.id, user.name, role, [])
            tasks = await call(
                tools,
                "get_list",
                doctype="Task",
                filters={"employee": person["name"]},
                fields=["project"],
                order_by="modified desc",
                limit=100,
            )
            ids = list(dict.fromkeys(t["project"] for t in tasks if t.get("project")))
            ids = ids[:MAX_PROJECTS]
            projects = (
                await call(
                    tools,
                    "get_list",
                    doctype="Project",
                    filters={"name": ["in", ids]},
                    fields=["name", "project_name"],
                    limit=MAX_PROJECTS,
                )
                if ids
                else []
            )
        names = [p.get("project_name") or p["name"] for p in projects]
        role = person.get("designation") or role
        return await self._store.save_profile(user.id, user.name, role, names)
