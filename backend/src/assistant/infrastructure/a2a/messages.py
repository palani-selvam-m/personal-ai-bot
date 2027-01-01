"""Our replies as A2A tasks, and back. The kit's types stay inside this folder."""

from datetime import datetime

from a2a.types import a2a_pb2 as a2a
from google.protobuf.json_format import MessageToDict

from assistant.application.ports.requests import Reply
from assistant.domain.policies.access import RequestType

BINDING = "HTTP+JSON"
STATES = {
    "answered": a2a.TASK_STATE_COMPLETED,
    "waiting": a2a.TASK_STATE_WORKING,
    "refused": a2a.TASK_STATE_REJECTED,
    "failed": a2a.TASK_STATE_FAILED,
}
SAID = {state: name for name, state in STATES.items()}


def card(bot_id: str, address: str) -> a2a.AgentCard:
    """Public, so it says nothing about whose assistant this is."""
    made = a2a.AgentCard(
        name="Work assistant",
        description="Answers questions about its owner's work, as far as the owner shares it.",
        version="1",
        supported_interfaces=[
            a2a.AgentInterface(
                url=address, protocol_binding=BINDING, tenant=bot_id, protocol_version="1.0"
            )
        ],
        capabilities=a2a.AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            a2a.AgentSkill(
                id="ask",
                name="Ask about their work",
                description="Tasks, projects, messages and mail, within what the owner shares.",
                tags=["work"],
            )
        ],
    )
    made.security_schemes["pass"].http_auth_security_scheme.scheme = "Bearer"
    made.security_requirements.append(a2a.SecurityRequirement(schemes={"pass": a2a.StringList()}))
    return made


def question(
    text: str,
    key: str,
    topics: list[RequestType] | None = None,
    wanted: str = "",
    until: datetime | None = None,
) -> a2a.Message:
    message = a2a.Message(message_id=key, role=a2a.ROLE_USER, parts=[a2a.Part(text=text)])
    if topics is not None:
        message.metadata.update({"ask_owner": [t.value for t in topics]})
    if wanted:
        message.metadata.update({"wanted": wanted})
    if until:
        message.metadata.update({"until": until.isoformat()})
    return message


def read_until(message: a2a.Message) -> datetime | None:
    """How long the asker waits for the owner, if they say so."""
    try:
        found = datetime.fromisoformat(str(MessageToDict(message.metadata).get("until") or ""))
    except ValueError:
        return None
    return found if found.tzinfo else None


def read_question(message: a2a.Message) -> tuple[str, str, list[RequestType] | None]:
    """The text, the same with marks if there are any, and what the owner decides on."""
    text = "\n".join(p.text for p in message.parts if p.text)
    extra = MessageToDict(message.metadata)
    wanted, given = str(extra.get("wanted") or ""), extra.get("ask_owner")
    if given is None:
        return text, wanted, None
    known = {t.value for t in RequestType}
    return text, wanted, [RequestType(t) for t in given if t in known]


def as_task(reply: Reply, task_id: str) -> a2a.Task:
    task = a2a.Task(
        id=reply.request_id or task_id,
        context_id=reply.request_id or task_id,
        status=a2a.TaskStatus(state=STATES[reply.state]),
    )
    if reply.text:
        task.artifacts.append(a2a.Artifact(artifact_id="answer", parts=[a2a.Part(text=reply.text)]))
    task.metadata.update(
        {
            "topics": [t.value for t in reply.topics],
            "can_ask": [t.value for t in reply.can_ask],
            "warnings": reply.warnings,
            "open": reply.open,
            "rest": reply.rest,
            "looked": [t.value for t in reply.looked],
            "found": reply.found,
        }
    )
    return task


def as_reply(task: a2a.Task) -> Reply:
    extra = MessageToDict(task.metadata)
    return Reply(
        state=SAID.get(task.status.state, "failed"),
        text="\n".join(p.text for item in task.artifacts for p in item.parts if p.text),
        topics=[RequestType(t) for t in extra.get("topics", [])],
        can_ask=[RequestType(t) for t in extra.get("can_ask", [])],
        warnings=[str(w) for w in extra.get("warnings", [])],
        request_id=task.id,
        open=[str(part) for part in extra.get("open", [])],
        rest=str(extra.get("rest") or ""),
        looked=[RequestType(t) for t in extra.get("looked", [])],
        found=extra.get("found", ""),
    )
