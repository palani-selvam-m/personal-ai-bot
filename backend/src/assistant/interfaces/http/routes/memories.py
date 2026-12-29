from dataclasses import asdict

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from assistant.application.ports.memory import MemoryPort
from assistant.domain.entities.memory import (
    MAX_TEXT,
    MAX_TITLE,
    MAX_USE_WHEN,
    Kind,
    Memory,
    checked,
)
from assistant.interfaces.http.middleware.local_only import require_local

router = APIRouter(prefix="/memories", dependencies=[Depends(require_local)])


class MemoryBody(BaseModel):
    kind: Kind
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    title: str = Field(default="", max_length=MAX_TITLE)
    use_when: str = Field(default="", max_length=MAX_USE_WHEN)

    def memory(self, memory_id: str = "") -> Memory:
        return checked(Memory(self.kind, self.text, self.title, self.use_when, memory_id))


def _memories(request: Request) -> MemoryPort:
    return request.app.state.container.memories


@router.get("")
async def list_memories(request: Request) -> dict:
    memories = _memories(request)
    if not memories.configured:
        return {"configured": False, "items": []}
    return {"configured": True, "items": [asdict(m) for m in await memories.all()]}


@router.post("")
async def add_memory(body: MemoryBody, request: Request) -> dict:
    return asdict(await _memories(request).add(body.memory()))


@router.put("/{memory_id}")
async def change_memory(memory_id: str, body: MemoryBody, request: Request) -> dict:
    return asdict(await _memories(request).update(body.memory(memory_id)))


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(memory_id: str, request: Request) -> None:
    await _memories(request).delete(memory_id)
