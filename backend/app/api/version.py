"""Versión del backend y última Release publicada en GitHub."""

import sys

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import __version__
from app.config import get_settings
from app.update import UpdateStatus

router = APIRouter(tags=["health"])


class VersionResponse(BaseModel):
    backend: str
    packaged: bool  # True si corre como ejecutable (.exe / binario Linux)
    auto_update: bool  # el ejecutable se actualiza solo al arrancar
    update: UpdateStatus


@router.get(
    "/version",
    response_model=VersionResponse,
    summary="Versión del backend y última versión publicada en GitHub",
)
def get_version(request: Request) -> VersionResponse:
    packaged = bool(getattr(sys, "frozen", False))
    return VersionResponse(
        backend=__version__,
        packaged=packaged,
        auto_update=packaged and get_settings().auto_update,
        update=request.app.state.update_checker.status(),
    )
