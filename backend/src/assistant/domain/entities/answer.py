from dataclasses import dataclass, field


@dataclass(frozen=True)
class Message:
    role: str  # "user" or "assistant"
    content: str


@dataclass(frozen=True)
class Answer:
    text: str
    tools_used: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
