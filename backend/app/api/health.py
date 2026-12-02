from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    timestamp: datetime


@router.get("/health", response_model=HealthResponse, summary="Estado del backend")
def get_health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__, timestamp=datetime.now(timezone.utc))
