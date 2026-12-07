"""Conexión con el PLC: configuración, conexión/desconexión, estado y permiso de escritura.

Los endpoints son síncronos (FastAPI los ejecuta en un hilo): conectar puede bloquear hasta el
timeout de red sin frenar el bucle de simulación.
"""

from collections.abc import Callable
from typing import Annotated, Any, Literal, TypeVar

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.errors import ApiError
from app.mapping.s7_import import ImportFile, ImportFormatError
from app.plc.adapter_base import AdapterUnavailable
from app.plc.config import PlcConfig
from app.plc.credentials import CredentialStoreUnavailable
from app.plc.manager import PlcManager, PlcManagerError, check_password_env
from app.plc.opcua_adapter import (
    BrowseItem,
    EndpointInfo,
    OpcUaSecurityError,
    list_endpoints,
    server_certificate,
)
from app.plc.opcua_explorer import ExplorerError, NodeCheck
from app.plc.pki import KEY_SIZES, CertificateInfo, PkiError
from app.plc.plcsim_adapter import check_api_dll
from app.plc.s7_explorer import S7CheckReport, S7ExplorerError, S7SymbolsView
from app.store import MappingStore, PlcConfigStore

T = TypeVar("T")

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


# --- explorador OPC UA (solo lectura; sesión propia, no necesita estar conectado) -------------
def _explorer_call(fn: Callable[[], T]) -> T:
    try:
        return fn()
    except ExplorerError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from exc
    except PlcManagerError as exc:  # p. ej. falta la contraseña guardada
        raise _api_error(exc) from exc
    except AdapterUnavailable as exc:
        raise ApiError(422, "adapter_unavailable", str(exc)) from exc


@router.get(
    "/opcua/browse",
    response_model=list[BrowseItem],
    summary="Hijos de un nodo del servidor OPC UA (por defecto, Objects)",
)
def opcua_browse(
    manager: Manager,
    node_id: Annotated[str | None, Query(min_length=1, max_length=400)] = None,
) -> list[BrowseItem]:
    return _explorer_call(lambda: manager.opcua_explorer.browse(node_id))


@router.get(
    "/opcua/check",
    response_model=list[NodeCheck],
    summary="Comprueba en el servidor los NodeId OPC UA del mapping (existen, variable, tipo)",
)
def opcua_check(request: Request, manager: Manager) -> list[NodeCheck]:
    mappings: MappingStore = request.app.state.mapping_store
    return _explorer_call(lambda: manager.opcua_explorer.check(mappings.get()))


# --- explorador S7 (variables importadas de TIA Portal; lectura propia, solo lectura) ----------
MAX_IMPORT_BYTES = 10 * 1024 * 1024


class S7ImportFileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=260, pattern=r"^[^\x00-\x1f/\\]+$")
    content_base64: str = Field(max_length=MAX_IMPORT_BYTES * 4 // 3 + 4)


class S7ImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files: list[S7ImportFileBody] = Field(min_length=1, max_length=50)


class S7BlockNumberBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    number: int | None = Field(ge=1, le=65_535)


def _s7_call(fn: Callable[[], T]) -> T:
    try:
        return fn()
    except S7ExplorerError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from exc
    except ImportFormatError as exc:
        raise ApiError(422, "s7_import_invalid", str(exc)) from exc


@router.get(
    "/s7/symbols",
    response_model=S7SymbolsView,
    summary="Variables S7 importadas de TIA Portal (tablas de variables y fuentes de DB)",
)
def s7_symbols(manager: Manager) -> S7SymbolsView:
    return manager.s7_explorer.view()


@router.post(
    "/s7/symbols/import",
    response_model=S7SymbolsView,
    summary="Importa ficheros de TIA Portal (.xlsx/.csv de variables, fuentes .db/.udt/.scl)",
)
def s7_import(body: S7ImportBody, manager: Manager) -> S7SymbolsView:
    import base64
    import binascii

    files: list[ImportFile] = []
    total = 0
    for f in body.files:
        try:
            data = base64.b64decode(f.content_base64, validate=True)
        except binascii.Error as exc:
            message = f"{f.name}: contenido base64 no válido"
            raise ApiError(422, "s7_import_invalid", message) from exc
        total += len(data)
        if total > MAX_IMPORT_BYTES:
            raise ApiError(422, "s7_import_too_large", "Los ficheros superan 10 MB en total")
        files.append(ImportFile(f.name, data))
    return _s7_call(lambda: manager.s7_explorer.import_files(files))


@router.put(
    "/s7/symbols/block-number",
    response_model=S7SymbolsView,
    summary="Indica el número de una DB importada (la fuente de TIA no lo incluye)",
)
def s7_block_number(body: S7BlockNumberBody, manager: Manager) -> S7SymbolsView:
    return _s7_call(lambda: manager.s7_explorer.set_block_number(body.name, body.number))


@router.delete(
    "/s7/symbols",
    response_model=S7SymbolsView,
    summary="Borra lo importado (todo o solo lo de un fichero)",
)
def s7_clear(
    manager: Manager, source: Annotated[str | None, Query(min_length=1, max_length=260)] = None
) -> S7SymbolsView:
    return manager.s7_explorer.clear(source)


@router.get(
    "/s7/check",
    response_model=S7CheckReport,
    summary="Comprueba las señales S7 del mapping contra lo importado y leyendo el PLC",
)
def s7_check(request: Request, manager: Manager) -> S7CheckReport:
    mappings: MappingStore = request.app.state.mapping_store
    return _s7_call(lambda: manager.s7_explorer.check(mappings.get()))


# --- seguridad OPC UA: endpoints, certificado de cliente y servidores confiados ---------------
# Las claves privadas nunca salen por la API: solo se devuelve información pública del certificado.
def _pki_call(fn: Callable[[], T]) -> T:
    try:
        return fn()
    except PkiError as exc:
        raise ApiError(422, "certificate_invalid", str(exc)) from exc
    except CredentialStoreUnavailable as exc:
        raise _store_error(exc) from exc
    except AdapterUnavailable as exc:
        raise ApiError(422, "adapter_unavailable", str(exc)) from exc


def _discovery_call(fn: Callable[[], T]) -> T:
    """Consulta de endpoints: un servidor que no responde es 502, no un error interno."""
    try:
        return _pki_call(fn)
    except OpcUaSecurityError as exc:
        raise ApiError(422, "certificate_not_offered", str(exc)) from exc
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - red, timeout, protocolo
        raise ApiError(
            502,
            "opcua_unreachable",
            f"No se pudo consultar el servidor: {exc or type(exc).__name__}",
        ) from exc


@router.get(
    "/opcua/endpoints",
    response_model=list[EndpointInfo],
    summary="Políticas y modos de seguridad que ofrece el servidor OPC UA, con su certificado",
)
def opcua_endpoints(url: Url, manager: Manager, configs: Configs) -> list[EndpointInfo]:
    timeout = configs.get().timeout_s
    trusted = manager.trusted_servers.is_trusted
    return _discovery_call(lambda: list_endpoints(url, timeout_s=timeout, is_trusted=trusted))


@router.get(
    "/opcua/client-certificate",
    response_model=CertificateInfo | None,
    summary="Certificado de cliente del gemelo (datos públicos; null si no hay)",
)
def get_client_certificate(manager: Manager) -> CertificateInfo | None:
    return _pki_call(manager.client_certs.info)


class GenerateCertificateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    common_name: str | None = Field(default=None, min_length=1, max_length=64)
    application_uri: str | None = Field(
        default=None, pattern=r"^urn:\S+$", max_length=255,
        description="URI de aplicación (SubjectAltName); por defecto urn:<equipo>:IndustrialTwin",
    )  # fmt: skip
    hostnames: (
        list[Annotated[str, Field(min_length=1, max_length=255, pattern=r"^\S+$")]] | None
    ) = Field(default=None, max_length=16, description="Nombres DNS o IP; por defecto este equipo")
    days: int = Field(default=730, ge=1, le=3650)
    key_size: int = Field(default=2048, description=f"Bits de la clave RSA: {KEY_SIZES}")


class ImportCertificateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    certificate: str = Field(min_length=1, max_length=20_000, description="PEM o DER en base64")
    private_key: str = Field(
        min_length=1, max_length=20_000, repr=False, description="PEM o DER en base64"
    )
    key_password: str | None = Field(default=None, max_length=256, repr=False)


@router.post(
    "/opcua/client-certificate/generate",
    response_model=CertificateInfo,
    summary="Genera un certificado de cliente autofirmado (sustituye al actual)",
)
def generate_client_certificate(body: GenerateCertificateBody, manager: Manager) -> CertificateInfo:
    if body.key_size not in KEY_SIZES:
        raise ApiError(422, "certificate_invalid", f"key_size debe ser uno de {KEY_SIZES}")
    info = _pki_call(
        lambda: manager.client_certs.generate(
            common_name=body.common_name,
            application_uri=body.application_uri,
            hostnames=body.hostnames,
            days=body.days,
            key_size=body.key_size,
        )  # fmt: skip
    )
    manager.security_changed()
    return info


@router.put(
    "/opcua/client-certificate",
    response_model=CertificateInfo,
    summary="Importa certificado y clave privada de cliente (la clave no se devuelve nunca)",
)
def import_client_certificate(body: ImportCertificateBody, manager: Manager) -> CertificateInfo:
    info = _pki_call(
        lambda: manager.client_certs.import_pem(
            body.certificate, body.private_key, body.key_password
        )
    )
    manager.security_changed()
    return info


@router.delete("/opcua/client-certificate", summary="Borra el certificado de cliente y su clave")
def delete_client_certificate(manager: Manager) -> dict[str, bool]:
    deleted = _pki_call(manager.client_certs.delete)
    manager.security_changed()
    return {"deleted": deleted}


@router.get(
    "/opcua/client-certificate/download",
    summary="Descarga el certificado de cliente (público) para confiarlo en el servidor",
    response_class=Response,
)
def download_client_certificate(
    manager: Manager, format: Literal["der", "pem"] = "der"
) -> Response:
    der = _pki_call(manager.client_certs.certificate_der)
    if der is None:
        raise ApiError(404, "client_certificate_missing", "No hay certificado de cliente")
    if format == "pem":
        import base64
        import textwrap

        b64 = "\n".join(textwrap.wrap(base64.b64encode(der).decode("ascii"), 64))
        body = f"-----BEGIN CERTIFICATE-----\n{b64}\n-----END CERTIFICATE-----\n".encode()
        media = "application/x-pem-file"
    else:
        body, media = der, "application/pkix-cert"
    name = f"IndustrialTwin-client.{format}"
    return Response(
        body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


class TrustBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(pattern=URL_PATTERN, max_length=255)
    thumbprint_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


Thumbprint = Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")]


@router.get(
    "/opcua/trusted",
    response_model=list[CertificateInfo],
    summary="Certificados de servidor confiados",
)
def list_trusted(manager: Manager) -> list[CertificateInfo]:
    return _pki_call(manager.trusted_servers.list)


@router.post(
    "/opcua/trusted",
    response_model=CertificateInfo,
    summary="Confía el certificado que presenta el servidor (si su huella es la indicada)",
)
def trust_server(body: TrustBody, manager: Manager, configs: Configs) -> CertificateInfo:
    """Se vuelve a pedir el certificado al servidor y se comprueba la huella que vio el usuario:
    así no se confía nada que no se haya mostrado antes."""
    timeout = configs.get().timeout_s
    der = _discovery_call(
        lambda: server_certificate(body.url, body.thumbprint_sha256, timeout_s=timeout)
    )
    info = _pki_call(lambda: manager.trusted_servers.trust(der))
    manager.security_changed()
    return info


@router.delete(
    "/opcua/trusted/{thumbprint}",
    summary="Deja de confiar un certificado de servidor",
)
def untrust_server(thumbprint: Thumbprint, manager: Manager) -> dict[str, bool]:
    deleted = _pki_call(lambda: manager.trusted_servers.untrust(thumbprint))
    manager.security_changed()
    return {"deleted": deleted}
