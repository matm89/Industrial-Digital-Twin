"""Conexión con el PLC: configuración, conexión/desconexión, estado y permiso de escritura.

Los endpoints son síncronos (FastAPI los ejecuta en un hilo): conectar puede bloquear hasta el
timeout de red sin frenar el bucle de simulación.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from app.errors import ApiError
from app.plc.config import PlcConfig
from app.plc.manager import PlcManager, PlcManagerError
from app.store import PlcConfigStore

router = APIRouter(prefix="/plc", tags=["plc"])


def get_manager(request: Request) -> PlcManager:
    manager: PlcManager = request.app.state.plc
    return manager


def get_config_store(request: Request) -> PlcConfigStore:
    store: PlcConfigStore = request.app.state.plc_config_store
    return store


Manager = Annotated[PlcManager, Depends(get_manager)]
Configs = Annotated[PlcConfigStore, Depends(get_config_store)]


class WriteEnabledBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class ConnectResult(BaseModel):
    status: dict[str, Any]
    first_connection_errors: dict[str, str]


def _api_error(exc: PlcManagerError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message, exc.details)


@router.get("", summary="Estado de la conexión con el PLC")
def get_status(manager: Manager) -> dict[str, Any]:
    return manager.status()


@router.get("/config", response_model=PlcConfig, summary="Configuración de la conexión")
def get_config(configs: Configs) -> PlcConfig:
    return configs.get()


@router.put("/config", response_model=PlcConfig, summary="Guarda la configuración (desconectado)")
def put_config(config: PlcConfig, configs: Configs, manager: Manager) -> PlcConfig:
    if manager.link is not None:
        raise ApiError(409, "plc_connected", "Desconecta del PLC antes de cambiar la configuración")
    return configs.replace(config)


@router.post("/connect", response_model=ConnectResult, summary="Conecta con el PLC")
def connect(manager: Manager) -> ConnectResult:
    try:
        errors = manager.connect()
    except PlcManagerError as exc:
        raise _api_error(exc) from exc
    return ConnectResult(status=manager.status(), first_connection_errors=errors)


@router.post("/disconnect", summary="Desconecta del PLC y vuelve a vetar la escritura")
def disconnect(manager: Manager) -> dict[str, Any]:
    manager.disconnect()
    return manager.status()


@router.put("/write-enabled", summary="Permite o veta escribir las medidas del gemelo al PLC")
def write_enabled(body: WriteEnabledBody, manager: Manager) -> dict[str, Any]:
    try:
        manager.set_write_enabled(body.enabled)
    except PlcManagerError as exc:
        raise _api_error(exc) from exc
    return manager.status()
