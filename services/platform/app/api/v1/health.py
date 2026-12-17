from fastapi import APIRouter
from sqlalchemy import text

from app.db.session import SessionLocal
from app.schemas.common import ApiResponse, ok
from app.tasks.locks import ping_redis

router = APIRouter()


@router.get("/health")
async def health() -> ApiResponse[dict]:
    db_ok = False
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False
    return ok(
        {
            "app": "ok",
            "postgres": "ok" if db_ok else "unavailable",
            "redis": "ok" if await ping_redis() else "unavailable",
        }
    )
