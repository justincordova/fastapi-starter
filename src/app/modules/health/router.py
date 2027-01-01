from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app.core.database import SessionDep

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


@router.get("/health")
async def health() -> HealthResponse:
    """The process is running. Restart it if this fails."""
    return HealthResponse()


@router.get("/ready")
async def ready(session: SessionDep) -> HealthResponse:
    """The database is reachable too. Send no traffic while this fails."""
    await session.execute(text("SELECT 1"))
    return HealthResponse()
