"""Importación de equipos en bloque desde un listado de equipos o un P&ID (DXF / texto)."""

import base64
import binascii
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.api.catalog import Templates
from app.api.plant import Store
from app.domain.templates import instantiate
from app.errors import ApiError
from app.plant_import import service, sources
from app.plant_import.rules import DEFAULT_RULES, ImportRules
from app.store import ImportRuleStore
from app.tabular import TableFormatError

router = APIRouter(prefix="/plant/import", tags=["plant-import"])
MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 2_000_000


def get_rule_store(request: Request) -> ImportRuleStore:
    store: ImportRuleStore = request.app.state.import_rule_store
    return store


Rules = Annotated[ImportRuleStore, Depends(get_rule_store)]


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
    """Un fichero (listado .xlsx/.csv o plano .dxf) o texto pegado; uno de los dos."""

    model_config = ConfigDict(extra="forbid")

    file: ImportFileBody | None = None
    text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)

    @model_validator(mode="after")
    def _one(self) -> "PreviewBody":
        if (self.file is None) == (self.text is None):
            raise ValueError("Indica un fichero o un texto")
        return self


@router.post(
    "/preview",
    response_model=service.ImportPreview,
    summary="Vista previa: tags detectados, tipo según las reglas, existentes y repetidos",
)
def preview(
    body: PreviewBody, store: Store, rules: Rules, templates: Templates
) -> service.ImportPreview:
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
            extracted = sources.extract(source, data)
        else:
            source = "Texto pegado"
            extracted = sources.from_text(body.text or "")
    except TableFormatError as exc:
        raise ApiError(422, "import_invalid", str(exc)) from exc
    return service.preview(source, extracted, rules.get().rules, store.get(), templates.get)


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
