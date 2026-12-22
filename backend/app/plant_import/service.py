"""Vista previa y alta en bloque de equipos importados.

La vista previa no cambia nada: clasifica cada tag con las reglas y marca los que ya existen, los
repetidos y los que no tienen regla. El alta crea **todos o ninguno** de los equipos elegidos (si
uno no es válido no se crea nada) y nunca borra ni modifica los existentes. Los equipos se crean
sin conexiones: la validación los muestra como sueltos hasta conectarlos.
"""

from collections import Counter
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain.components import ID_PATTERN
from app.domain.digital import KIND_INFO as DIGITAL_KIND_INFO
from app.domain.digital import digital_plant_input
from app.domain.plant import Plant, blocking_issues, validate_plant
from app.domain.sensors import KIND_INFO, plant_input
from app.domain.templates import ComponentTemplate, instantiate
from app.plant_import.rules import Action, ImportRule, classify, tag_to_id
from app.plant_import.sources import MAX_TAGS, Extracted

Status = Literal["new", "exists", "duplicate", "unknown", "ignored", "invalid"]
LOW_CONFIDENCE = 0.5  # por debajo, la fila sale desmarcada para que el usuario la revise
# cuánto se fía la clasificación según el tipo de regla que ha encajado
_RULE_FACTOR = {"exact": 1.0, "prefix": 0.9, "contains": 0.8}
_NO_RULE_FACTOR = 0.5
MAX_APPLY = MAX_TAGS
TemplateLookup = Callable[[str], ComponentTemplate | None]


class PreviewItem(BaseModel):
    tag: str
    id: str | None
    name: str
    row: int | None = None
    code: str | None = Field(default=None, description="Código de letras detectado")
    rule_code: str | None = Field(default=None, description="Regla aplicada (su código)")
    action: Action | None = None
    template_id: str | None = None
    analog_kind: str | None = None
    digital_kind: str | None = None
    overrides: dict[str, Any] = Field(default_factory=dict)
    status: Status
    message: str = ""
    selected: bool
    page: int | None = Field(default=None, description="Página del PDF o plano")
    confidence: float = Field(
        default=1.0,
        ge=0,
        le=1,
        description="Confianza (0-1): lectura del tag × encaje de la regla",
    )
    hint: str = Field(default="", description="Pista del lector (símbolo visto por la IA…)")


class ImportPreview(BaseModel):
    source: str
    detail: str
    items: list[PreviewItem]
    counts: dict[str, int]
    unknown_codes: dict[str, int] = Field(description="Códigos sin regla y cuántos tags los usan")
    warnings: list[str] = Field(default_factory=list)
    reader: str = Field(default="text", description="Lector usado: text o vision")
    low_confidence: int = Field(default=0, description="Filas con confianza < 0,5")


def _plant_ids(plant: Plant) -> set[str]:
    return (
        {c.id for c in plant.components}
        | {s.id for s in plant.sensors}
        | {s.id for s in plant.digital_sensors}
        | {c.id for c in plant.connections}
    )


def preview(
    source: str,
    extracted: Extracted,
    rules: list[ImportRule],
    plant: Plant,
    template: TemplateLookup,
    reader: str = "text",
) -> ImportPreview:
    warnings = list(extracted.warnings)
    raw = extracted.tags
    if len(raw) > MAX_TAGS:
        warnings.append(f"Solo se muestran los primeros {MAX_TAGS} tags")
        raw = raw[:MAX_TAGS]
    existing = _plant_ids(plant)
    seen: set[str] = set()
    items: list[PreviewItem] = []
    unknown: Counter[str] = Counter()
    for r in raw:
        tag = r.tag.strip()
        cid = tag_to_id(tag)
        name = (r.description.strip() or tag)[:80]
        code, rule = classify(tag, rules)
        item = PreviewItem(
            tag=tag,
            id=cid,
            name=name,
            row=r.row,
            code=code,
            status="new",
            selected=True,
            page=r.page,
            hint=r.hint,
        )
        factor = _NO_RULE_FACTOR if rule is None else _RULE_FACTOR[rule.match]
        item.confidence = round(max(0.0, min(r.confidence, 1.0)) * factor, 2)
        if rule is not None:
            item.rule_code = rule.code
            item.action = rule.action
            item.template_id = rule.template_id
            item.analog_kind = rule.analog_kind
            item.digital_kind = rule.digital_kind
            item.overrides = dict(rule.overrides)
        if cid is None:
            item.status, item.message = "invalid", "El tag no sirve como identificador"
        elif cid.lower() in seen:
            item.status, item.message = "duplicate", "Repetido en el fichero"
        elif cid in existing:
            item.status, item.message = "exists", "Ya existe en la planta (no se toca)"
        elif rule is None:
            item.status = "unknown"
            item.message = f"Sin regla para «{code}»" if code else "Sin código de letras"
            if code:
                unknown[code] += 1
        elif rule.action == "ignore":
            item.status, item.message = "ignored", f"La regla {rule.code} dice no importar"
        elif rule.action == "template" and template(rule.template_id or "") is None:
            item.status = "invalid"
            item.message = (
                f"La regla {rule.code} usa la plantilla {rule.template_id}, que no existe"
            )
        if cid is not None:
            seen.add(cid.lower())
        item.selected = item.status == "new" and item.confidence >= LOW_CONFIDENCE
        if cid is not None and cid != tag and item.status == "new":
            item.message = f"Id ajustado a {cid}"
        if item.status == "new" and not item.selected:
            item.message = (item.message + ". " if item.message else "") + (
                "Confianza baja: revísalo antes de crearlo"
            )
        items.append(item)
    counts = Counter(i.status for i in items)
    return ImportPreview(
        source=source,
        detail=extracted.detail,
        items=items,
        counts={
            s: counts.get(s, 0)
            for s in ("new", "exists", "duplicate", "unknown", "ignored", "invalid")
        },
        unknown_codes=dict(sorted(unknown.items(), key=lambda kv: (-kv[1], kv[0]))),
        warnings=warnings,
        reader=reader,
        low_confidence=sum(1 for i in items if i.confidence < LOW_CONFIDENCE),
    )


class ApplyItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=80)
    action: Literal["template", "analog_input", "digital_input"]
    template_id: str | None = None
    analog_kind: str | None = None
    digital_kind: str | None = None
    overrides: dict[str, Any] = Field(default_factory=dict)


class ApplyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ApplyItem] = Field(min_length=1, max_length=MAX_APPLY)


class ApplyResult(BaseModel):
    created: list[str]
    components: int
    analog_inputs: int
    digital_inputs: int


class ImportApplyError(Exception):
    def __init__(self, errors: list[dict[str, str]]) -> None:
        super().__init__(f"{len(errors)} equipos no se pueden crear")
        self.errors = errors


def apply(
    items: list[ApplyItem], plant: Plant, template: TemplateLookup
) -> tuple[Plant, ApplyResult]:
    """Planta nueva con los equipos añadidos, o ``ImportApplyError`` con todos los fallos."""
    candidate = plant.model_copy(deep=True)
    taken = {i.lower() for i in _plant_ids(plant)}
    errors: list[dict[str, str]] = []
    created: list[str] = []
    n_comp = n_ai = n_di = 0
    for it in items:

        def fail(message: str, it: ApplyItem = it) -> None:
            errors.append({"id": it.id, "message": message})

        if it.id.lower() in taken:
            fail("Ya existe en la planta o está repetido")
            continue
        taken.add(it.id.lower())
        if it.action == "template":
            tpl = template(it.template_id or "")
            if tpl is None:
                fail(f"No existe la plantilla {it.template_id}")
                continue
            try:
                component = instantiate(tpl, it.id, it.name, it.overrides)
            except ValidationError as exc:
                fail("; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()))
                continue
            except ValueError as exc:
                fail(str(exc))
                continue
            candidate.components.append(component)
            n_comp += 1
        elif it.action == "digital_input":
            kind = it.digital_kind or ""
            if kind not in DIGITAL_KIND_INFO:
                fail(f"Tipo de entrada digital desconocido: {kind}")
                continue
            try:
                candidate.digital_sensors.append(digital_plant_input(it.id, kind, it.name))
            except ValueError as exc:
                fail(str(exc))
                continue
            n_di += 1
        else:
            kind = it.analog_kind or ""
            if kind not in KIND_INFO:
                fail(f"Tipo de entrada analógica desconocido: {kind}")
                continue
            try:
                candidate.sensors.append(plant_input(it.id, kind, it.name))
            except ValueError as exc:
                fail(str(exc))
                continue
            n_ai += 1
        created.append(it.id)
    if not errors:
        for issue in blocking_issues(validate_plant(candidate)):
            errors.append({"id": issue.path, "message": issue.message})
    if errors:
        raise ImportApplyError(errors)
    return candidate, ApplyResult(
        created=created, components=n_comp, analog_inputs=n_ai, digital_inputs=n_di
    )


__all__ = [
    "ApplyBody",
    "ApplyItem",
    "ApplyResult",
    "ImportApplyError",
    "ImportPreview",
    "PreviewItem",
    "apply",
    "preview",
]
