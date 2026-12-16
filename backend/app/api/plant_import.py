"""Importación de equipos en bloque desde un listado de equipos o un P&ID (DXF / texto)."""

import base64
import binascii
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.api.catalog import Templates
from app.api.plant import Store
from app.domain.templates import instantiate
from app.errors import ApiError
from app.plant_import import service, sources, vision
from app.plant_import.pdf_reader import pdf_available
from app.plant_import.readers import FileReader, TagReader
from app.plant_import.rules import DEFAULT_RULES, ImportRules
from app.plc.credentials import CredentialStore, CredentialStoreUnavailable
from app.store import ImportRuleStore, VisionSettingsStore
from app.tabular import TableFormatError

router = APIRouter(prefix="/plant/import", tags=["plant-import"])
MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 2_000_000


def get_rule_store(request: Request) -> ImportRuleStore:
    store: ImportRuleStore = request.app.state.import_rule_store
    return store


Rules = Annotated[ImportRuleStore, Depends(get_rule_store)]


def get_vision_store(request: Request) -> VisionSettingsStore:
    store: VisionSettingsStore = request.app.state.vision_store
    return store


def get_vision_keys(request: Request) -> CredentialStore:
    keys: CredentialStore = request.app.state.vision_keys
    return keys


def get_client_factory(request: Request) -> vision.ClientFactory:
    factory: vision.ClientFactory = request.app.state.vision_client_factory
    return factory


VisionStore = Annotated[VisionSettingsStore, Depends(get_vision_store)]
VisionKeys = Annotated[CredentialStore, Depends(get_vision_keys)]
ClientFactory = Annotated[vision.ClientFactory, Depends(get_client_factory)]


def _key_error(exc: CredentialStoreUnavailable) -> ApiError:
    return ApiError(503, "credential_store_unavailable", str(exc))


def _get_key(keys: CredentialStore) -> str | None:
    try:
        return keys.get(vision.KEY_URL, vision.KEY_USER)
    except CredentialStoreUnavailable as exc:
        raise _key_error(exc) from exc


@router.get("/rules", response_model=ImportRules, summary="Reglas tag → tipo de equipo")
def get_rules(rules: Rules) -> ImportRules:
    return rules.get()


@router.put("/rules", response_model=ImportRules, summary="Guarda las reglas de importación")
def put_rules(body: ImportRules, rules: Rules, templates: Templates) -> ImportRules:
    errors: list[dict[str, str]] = []
    for r in body.rules:
        if r.action != "template":
            continue
        tpl = templates.get(r.template_id or "")
        if tpl is None:
            errors.append({"code": r.code, "message": f"No existe la plantilla {r.template_id}"})
            continue
        try:
            instantiate(tpl, "regla", None, r.overrides)
        except ValidationError as exc:
            msg = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            errors.append({"code": r.code, "message": msg})
        except ValueError as exc:
            errors.append({"code": r.code, "message": str(exc)})
    if errors:
        raise ApiError(422, "import_rules_invalid", "Hay reglas no válidas", errors)
    return rules.replace(body)


@router.post("/rules/reset", response_model=ImportRules, summary="Vuelve a las reglas de partida")
def reset_rules(rules: Rules) -> ImportRules:
    return rules.replace(DEFAULT_RULES)


class ImportFileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=260, pattern=r"^[^\x00-\x1f/\\]+$")
    content_base64: str = Field(max_length=MAX_IMPORT_BYTES * 4 // 3 + 4)


class PreviewBody(BaseModel):
    """Un fichero (listado .xlsx/.csv, plano .dxf o .pdf, imagen) o texto pegado; uno de los dos.

    ``reader``: ``text`` lee el texto del fichero sin red; ``vision`` lo manda a la IA (solo si
    está activada y hay API key; solo ficheros PDF o imagen)."""

    model_config = ConfigDict(extra="forbid")

    file: ImportFileBody | None = None
    text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    reader: Literal["text", "vision"] = "text"

    @model_validator(mode="after")
    def _one(self) -> "PreviewBody":
        if (self.file is None) == (self.text is None):
            raise ValueError("Indica un fichero o un texto")
        if self.reader == "vision" and self.file is None:
            raise ValueError("La lectura con IA necesita un fichero PDF o una imagen")
        return self


@router.post(
    "/preview",
    response_model=service.ImportPreview,
    summary="Vista previa: tags detectados, tipo según las reglas, existentes y repetidos",
)
def preview(
    body: PreviewBody,
    store: Store,
    rules: Rules,
    templates: Templates,
    vision_store: VisionStore,
    keys: VisionKeys,
    client_factory: ClientFactory,
) -> service.ImportPreview:
    reader: TagReader = FileReader()
    if body.reader == "vision":
        settings = vision_store.get()
        if not settings.enabled:
            raise ApiError(409, "vision_disabled", "El lector con IA está desactivado")
        api_key = _get_key(keys)
        if not api_key:
            raise ApiError(409, "vision_no_key", "Falta la API key de Anthropic")
        reader = vision.VisionReader(settings, api_key, client_factory)
    try:
        if body.file is not None:
            try:
                data = base64.b64decode(body.file.content_base64, validate=True)
            except binascii.Error as exc:
                raise ApiError(
                    422, "import_invalid", f"{body.file.name}: contenido base64 no válido"
                ) from exc
            if len(data) > MAX_IMPORT_BYTES:
                raise ApiError(422, "import_too_large", "El fichero supera 10 MB")
            source = body.file.name
            extracted = reader.read(source, data)
        else:
            source = "Texto pegado"
            extracted = sources.from_text(body.text or "")
    except sources.NoTextError as exc:
        raise ApiError(422, "import_no_text", str(exc)) from exc
    except TableFormatError as exc:
        raise ApiError(422, "import_invalid", str(exc)) from exc
    except vision.VisionError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from exc
    return service.preview(
        source, extracted, rules.get().rules, store.get(), templates.get, reader.id
    )


@router.post(
    "/apply",
    response_model=service.ApplyResult,
    status_code=201,
    summary="Crea los equipos elegidos (todos o ninguno; no toca los existentes)",
)
def apply(body: service.ApplyBody, store: Store, templates: Templates) -> service.ApplyResult:
    try:
        plant, result = service.apply(body.items, store.get(), templates.get)
    except service.ImportApplyError as exc:
        raise ApiError(
            422, "import_apply_invalid", "No se ha creado ningún equipo", exc.errors
        ) from exc
    store.replace(plant)
    return result


# ============================================================================ lector con IA
class VisionStatus(BaseModel):
    settings: vision.VisionSettings
    has_api_key: bool = Field(description="Hay una API key guardada (nunca se devuelve)")
    key_store_error: str | None = Field(
        default=None, description="El almacén de credenciales no está disponible"
    )
    pdf_available: bool = Field(description="Está instalada la librería de PDF (pypdfium2)")
    sdk_available: bool = Field(description="Está instalado el SDK de Anthropic")


def _status(vision_store: VisionSettingsStore, keys: CredentialStore) -> VisionStatus:
    error: str | None = None
    try:
        has_key = bool(keys.get(vision.KEY_URL, vision.KEY_USER))
    except CredentialStoreUnavailable as exc:
        has_key, error = False, str(exc)
    return VisionStatus(
        settings=vision_store.get(),
        has_api_key=has_key,
        key_store_error=error,
        pdf_available=pdf_available(),
        sdk_available=vision.sdk_available(),
    )


@router.get("/vision", response_model=VisionStatus, summary="Ajustes del lector P&ID con IA")
def get_vision(vision_store: VisionStore, keys: VisionKeys) -> VisionStatus:
    return _status(vision_store, keys)


@router.put("/vision", response_model=VisionStatus, summary="Guarda los ajustes del lector con IA")
def put_vision(
    body: vision.VisionSettings, vision_store: VisionStore, keys: VisionKeys
) -> VisionStatus:
    vision_store.replace(body)
    return _status(vision_store, keys)


class ApiKeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=20, max_length=300, pattern=r"^[A-Za-z0-9_-]+$")


@router.put(
    "/vision/api-key",
    response_model=VisionStatus,
    summary="Guarda la API key de Anthropic en el almacén de credenciales (no se devuelve)",
)
def put_api_key(body: ApiKeyBody, vision_store: VisionStore, keys: VisionKeys) -> VisionStatus:
    try:
        keys.set(vision.KEY_URL, vision.KEY_USER, body.api_key)
    except CredentialStoreUnavailable as exc:
        raise _key_error(exc) from exc
    return _status(vision_store, keys)


@router.delete("/vision/api-key", response_model=VisionStatus, summary="Borra la API key")
def delete_api_key(vision_store: VisionStore, keys: VisionKeys) -> VisionStatus:
    try:
        keys.delete(vision.KEY_URL, vision.KEY_USER)
    except CredentialStoreUnavailable as exc:
        raise _key_error(exc) from exc
    return _status(vision_store, keys)
