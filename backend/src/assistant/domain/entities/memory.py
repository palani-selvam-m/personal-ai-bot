from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from assistant.domain.errors import DomainError

Kind = Literal["rule", "fact", "playbook"]
Origin = Literal["", "chat", "page"]  # empty: from before this was kept
KINDS: tuple[Kind, ...] = ("rule", "fact", "playbook")
MAX_TEXT = 6000
MAX_TITLE = 200
MAX_USE_WHEN = 500


@dataclass(frozen=True)
class Memory:
    """Something the user taught the assistant.

    A rule always applies. A fact is used when it is close to the question. A playbook is a
    procedure: it is found by its title and `use_when`, and always used whole.
    """

    kind: Kind
    text: str
    title: str = ""  # playbooks only, like use_when
    use_when: str = ""
    id: str = ""
    user_id: str = ""  # whose it is; set by the store, from the row itself
    active: bool = True  # switched off, it is kept but never used
    origin: Origin = ""
    created_at: datetime | None = None

    @property
    def searched_by(self) -> str:
        return f"{self.title}\n{self.use_when}" if self.kind == "playbook" else self.text


@dataclass(frozen=True)
class MemoryChange:
    action: Literal["saved", "replaced", "forgotten"]
    memory: Memory
    previous: Memory | None = None  # what it replaced, so that can be undone


def checked(memory: Memory) -> Memory:
    memory = replace(
        memory,
        text=memory.text.strip(),
        title=memory.title.strip() if memory.kind == "playbook" else "",
        use_when=memory.use_when.strip() if memory.kind == "playbook" else "",
    )
    if memory.kind not in KINDS:
        raise DomainError("A memory is a rule, a fact or a playbook.")
    if not memory.text:
        raise DomainError("The memory is empty.")
    if memory.kind == "playbook" and not (memory.title and memory.use_when):
        raise DomainError("A playbook needs a title and when to use it.")
    limits = ((memory.text, MAX_TEXT), (memory.title, MAX_TITLE), (memory.use_when, MAX_USE_WHEN))
    if any(len(value) > limit for value, limit in limits):
        raise DomainError(f"This is too long to save. The limit is {MAX_TEXT} characters.")
    return memory
