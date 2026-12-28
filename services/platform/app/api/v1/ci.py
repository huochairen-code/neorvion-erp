"""CI 专用发布评估接口。不授予租户业务写权限。"""

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import CiPrincipal, DbSession
from app.schemas.common import ApiResponse, ok
from app.services.ci_gate import CiGateService

router = APIRouter(prefix="/ci")


class CiReleaseIn(BaseModel):
    tenant_id: int
    git_commit_sha: str = Field(min_length=7, max_length=64)
    image_digest: str | None = Field(default=None, max_length=128)
    service_version: str | None = Field(default=None, max_length=64)
    plan_id: int | None = None
    candidate_job_id: int | None = None
    baseline_job_id: int | None = None
    dataset_version: int | None = None
    gate_policy_version: int | None = None
    candidate_environment: str | None = Field(default="ci", max_length=64)
    model_prompt_snapshot: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=160)
    name: str | None = Field(default=None, max_length=160)
    candidate_label: str | None = Field(default=None, max_length=160)


@router.post("/releases")
async def ci_trigger_release(
    payload: CiReleaseIn, principal: CiPrincipal, db: DbSession
) -> ApiResponse[dict[str, Any]]:
    if not principal.can("eval:ci:gate"):
        from app.core.exceptions import AppError

        raise AppError("CI 仅允许查询时请使用 GET，触发需要 eval:ci:gate", code=40341, status_code=403)
    row = await CiGateService(db).trigger(principal, payload.model_dump())
    from app.services.ci_gate import ci_release_out

    return ok(ci_release_out(row), "已触发或返回已有发布评估")


@router.get("/releases/{assessment_id}")
async def ci_get_release(
    assessment_id: int, principal: CiPrincipal, db: DbSession
) -> ApiResponse[dict[str, Any]]:
    return ok(await CiGateService(db).get(principal, assessment_id))


@router.get("/gates")
async def ci_query_gate(
    principal: CiPrincipal,
    db: DbSession,
    tenant_id: int = Query(..., ge=1),
    git_commit_sha: str = Query(..., min_length=7),
) -> ApiResponse[dict[str, Any]]:
    return ok(await CiGateService(db).get_by_sha(principal, tenant_id, git_commit_sha))
