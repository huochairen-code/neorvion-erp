from fastapi import APIRouter, Query

from app.api.deps import CopilotContext, DbSession, GovernanceReadContext
from app.memory.service import MemoryService
from app.schemas.common import ApiResponse, ok
from app.schemas.memory import (
    MemoryJobListOut,
    MemoryListOut,
    MemorySettingsOut,
    MemorySettingsPatch,
    UserMemoryOut,
    UserMemoryPatch,
)

router = APIRouter(prefix="/memories", tags=["memories"])


def _service(db: DbSession, context: CopilotContext) -> MemoryService:
    return MemoryService(db, context)


@router.get("", response_model=ApiResponse[MemoryListOut])
async def list_memories(
    context: CopilotContext,
    db: DbSession,
    memory_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return ok(
        await _service(db, context).list_memories(
            memory_type=memory_type, status=status, page=page, page_size=page_size
        )
    )


@router.get("/settings", response_model=ApiResponse[MemorySettingsOut])
async def get_settings(context: CopilotContext, db: DbSession):
    return ok(await _service(db, context).settings())


@router.patch("/settings", response_model=ApiResponse[MemorySettingsOut])
async def patch_settings(payload: MemorySettingsPatch, context: CopilotContext, db: DbSession):
    return ok(await _service(db, context).patch_settings(payload.auto_extract_enabled))


@router.get("/jobs", response_model=ApiResponse[MemoryJobListOut])
async def list_jobs(
    context: GovernanceReadContext,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return ok(await MemoryService(db, context).list_jobs(page, page_size))


@router.get("/{memory_id}", response_model=ApiResponse[UserMemoryOut])
async def get_memory(memory_id: int, context: CopilotContext, db: DbSession):
    return ok(await _service(db, context).get_memory(memory_id))


@router.patch("/{memory_id}", response_model=ApiResponse[UserMemoryOut])
async def patch_memory(
    memory_id: int, payload: UserMemoryPatch, context: CopilotContext, db: DbSession
):
    return ok(await _service(db, context).patch_memory(memory_id, payload))


@router.post("/{memory_id}/confirm", response_model=ApiResponse[UserMemoryOut])
async def confirm_memory(memory_id: int, context: CopilotContext, db: DbSession):
    return ok(await _service(db, context).confirm_memory(memory_id))


@router.post("/{memory_id}/reject", response_model=ApiResponse[UserMemoryOut])
async def reject_memory(memory_id: int, context: CopilotContext, db: DbSession):
    return ok(await _service(db, context).reject_memory(memory_id))


@router.delete("/{memory_id}", response_model=ApiResponse[UserMemoryOut])
async def delete_memory(memory_id: int, context: CopilotContext, db: DbSession):
    return ok(await _service(db, context).delete_memory(memory_id))


@router.get("/{memory_id}/sources/{conversation_id}", response_model=ApiResponse[dict])
async def open_source(
    memory_id: int, conversation_id: int, context: CopilotContext, db: DbSession
):
    cid = await _service(db, context).source_conversation_id(memory_id, conversation_id)
    return ok({"conversation_id": cid})
