"""Conexión con el PLC: configuración, conexión/desconexión, estado y permiso de escritura.

Los endpoints son síncronos (FastAPI los ejecuta en un hilo): conectar puede bloquear hasta el
timeout de red sin frenar el bucle de simulación.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.errors import ApiError
from app.plc.config import PlcConfig
from app.plc.credentials import CredentialStoreUnavailable
from app.plc.manager import PlcManager, PlcManagerError, check_password_env
from app.plc.plcsim_adapter import check_api_dll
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
    if config.opcua is not None:
        try:
            check_password_env(config.opcua.password_env)
        except PlcManagerError as exc:
            raise _api_error(exc) from exc
    if config.plcsim is not None:
        try:
            check_api_dll(config.plcsim.api_dll)
        except ValueError as exc:
            raise ApiError(422, "api_dll_not_allowed", str(exc)) from exc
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


# --- contraseñas OPC UA (por servidor y usuario; nunca se devuelven) ---------------------------
URL_PATTERN = r"^opc\.tcp://\S+$"
Url = Annotated[str, Query(pattern=URL_PATTERN, max_length=255)]
User = Annotated[str, Query(min_length=1, max_length=128)]


class CredentialBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(pattern=URL_PATTERN, max_length=255)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256, repr=False)


class CredentialStatus(BaseModel):
    url: str
    username: str
    stored: bool


def _store_error(exc: CredentialStoreUnavailable) -> ApiError:
    return ApiError(503, "credential_store_unavailable", str(exc))


@router.get(
    "/credentials/opcua",
    response_model=CredentialStatus,
    summary="¿Hay contraseña guardada para este servidor y usuario?",
)
def get_credential(url: Url, username: User, manager: Manager) -> CredentialStatus:
    try:
        stored = manager.credentials.get(url, username) is not None
    except CredentialStoreUnavailable as exc:
        raise _store_error(exc) from exc
    return CredentialStatus(url=url, username=username, stored=stored)


@router.put(
    "/credentials/opcua",
    response_model=CredentialStatus,
    summary="Guarda (o cambia) la contraseña de un servidor y usuario",
)
def put_credential(body: CredentialBody, manager: Manager) -> CredentialStatus:
    try:
        manager.credentials.set(body.url, body.username, body.password)
    except CredentialStoreUnavailable as exc:
        raise _store_error(exc) from exc
    return CredentialStatus(url=body.url, username=body.username, stored=True)


@router.delete(
    "/credentials/opcua",
    response_model=CredentialStatus,
    summary="Borra la contraseña guardada de un servidor y usuario",
)
def delete_credential(url: Url, username: User, manager: Manager) -> CredentialStatus:
    try:
        manager.credentials.delete(url, username)
    except CredentialStoreUnavailable as exc:
        raise _store_error(exc) from exc
    return CredentialStatus(url=url, username=username, stored=False)
