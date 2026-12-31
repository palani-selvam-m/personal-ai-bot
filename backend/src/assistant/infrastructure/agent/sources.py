"""Lists the records behind an answer, from the tool calls and their results."""

import json
import logging
from urllib.parse import quote, urlsplit

from assistant.domain.entities.answer import Source

MAX_SOURCES = 15
MAIL_READS = ("_search", "_read_thread")


def kind_of(tool_name: str) -> str:
    """Which source a tool reads, or "" for the tools that only prepare a change."""
    if tool_name.startswith("suggest_"):
        return ""
    prefix = tool_name.split("_")[0]
    return prefix if prefix in ("gmail", "outlook", "teams", "autobot") else "erp"


def collect(messages: list, erp_url: str) -> list[Source]:
    calls = {
        call["id"]: call
        for message in messages
        for call in getattr(message, "tool_calls", None) or []
    }
    opened: list[Source] = []  # records read in full
    listed: list[Source] = []  # records that only showed up in a search
    for message in messages:
        call = calls.get(getattr(message, "tool_call_id", None))
        if call is None or getattr(message, "status", "") == "error":
            continue
        name, args = call["name"], call["args"]
        kind = kind_of(name)
        try:
            if kind in ("gmail", "outlook"):
                found = [Source(kind, **item) for item in message.artifact or []]
                (opened if name.endswith("read_thread") else listed).extend(found)
            elif kind == "erp":
                found, full = _erp(name, args, _payload(message.content), _origin(erp_url))
                (opened if full else listed).extend(found)
            elif kind == "teams":
                words = args.get("query") or args.get("name") or ""
                title = name.removeprefix("teams_").replace("_", " ").capitalize()
                listed.append(Source("teams", title, str(words)))
        except Exception:
            # The list is extra: an unexpected shape must never cost the user the answer.
            logging.getLogger("assistant").warning("No sources from %s", name, exc_info=True)
    unique = {(s.kind, s.url or s.title + s.detail): s for s in opened + listed}
    return list(unique.values())[:MAX_SOURCES]


def failed(messages: list) -> list[str]:
    """The sources from which every lookup failed. One that worked later was only a wrong call."""
    names = {
        call["id"]: call["name"]
        for message in messages
        for call in getattr(message, "tool_calls", None) or []
    }
    worked: dict[str, bool] = {}
    for message in messages:
        name = names.get(getattr(message, "tool_call_id", None))
        if not name or not (kind := kind_of(name)):
            continue
        # Mail tools tell the model what went wrong, and leave out the records.
        bad = getattr(message, "status", "") == "error" or (
            name.endswith(MAIL_READS) and message.artifact is None
        )
        worked[kind] = worked.get(kind, False) or not bad
    return [kind for kind, fine in worked.items() if not fine]


def _payload(content):
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    try:
        body = json.loads(content)
    except (TypeError, ValueError):
        return None
    return body.get("data") if isinstance(body, dict) else None


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.netloc else ""


def _page(origin: str, doctype: str, name: str = "") -> str:
    """The ERP (Frappe) page for a record, or for the list of a type."""
    if not origin:
        return ""
    url = f"{origin}/app/{quote(doctype.lower().replace(' ', '-'), safe='-')}"
    return f"{url}/{quote(name, safe='')}" if name else url


def _erp(tool: str, args: dict, data, origin: str) -> tuple[list[Source], bool]:
    doctype = str(args.get("doctype") or "")
    if tool == "get_doc" and doctype and args.get("name"):
        name = str(args["name"])
        return [Source("erp", name, doctype, _page(origin, doctype, name))], True
    if tool == "get_list" and doctype:
        rows = [r for r in data or [] if isinstance(r, dict) and r.get("name")]
        return [
            Source("erp", str(r["name"]), doctype, _page(origin, doctype, str(r["name"])))
            for r in rows
        ], False
    if tool == "run_report" and args.get("report_name"):
        report = str(args["report_name"])
        url = f"{origin}/app/query-report/{quote(report, safe='')}" if origin else ""
        return [Source("erp", report, "Report", url)], True
    if tool == "get_record_notes" and doctype:
        names = args.get("names") or []
        return [
            Source("erp", str(n), f"{doctype} notes", _page(origin, doctype, str(n)))
            for n in names
        ], True
    if tool in ("get_current_user", "get_schema", "search_doctype", "search_report"):
        return [], False  # setup lookups, not records
    return [Source("erp", tool.replace("_", " ").capitalize(), doctype)], False
