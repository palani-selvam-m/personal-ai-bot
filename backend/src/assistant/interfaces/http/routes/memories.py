from dataclasses import asdict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from assistant.domain.entities.memory import (
    MAX_TEXT,
    MAX_TITLE,
    MAX_USE_WHEN,
    Kind,
    Memory,
    Origin,
    checked,
)
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser


def as_dict(memory: Memory) -> dict:
    return {k: v for k, v in asdict(memory).items() if k != "user_id"}


router = APIRouter(prefix="/memories", dependencies=[Depends(require_trusted)])


class MemoryBody(BaseModel):
    kind: Kind
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    title: str = Field(default="", max_length=MAX_TITLE)
    use_when: str = Field(default="", max_length=MAX_USE_WHEN)
    origin: Origin = "page"  # "chat" when something forgotten there is brought back

    def memory(self, memory_id: str = "") -> Memory:
        return checked(
            Memory(
                self.kind,
                self.text,
                self.title,
                self.use_when,
                memory_id,
                origin=self.origin,
            )
        )


class Switch(BaseModel):
    active: bool


@router.get("")
async def list_memories(user: CurrentUser) -> dict:
    memories = user.memories
    if not memories.configured:
        return {"configured": False, "items": []}
    return {"configured": True, "items": [as_dict(m) for m in await memories.all()]}


@router.post("")
async def add_memory(body: MemoryBody, user: CurrentUser) -> dict:
    return as_dict(await user.memories.add(body.memory()))


@router.put("/{memory_id}")
async def change_memory(memory_id: str, body: MemoryBody, user: CurrentUser) -> dict:
    return as_dict(await user.memories.update(body.memory(memory_id)))


@router.put("/{memory_id}/active", status_code=204)
async def switch_memory(memory_id: str, body: Switch, user: CurrentUser) -> None:
    await user.memories.switch(memory_id, body.active)


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(memory_id: str, user: CurrentUser) -> None:
    await user.memories.delete(memory_id)
