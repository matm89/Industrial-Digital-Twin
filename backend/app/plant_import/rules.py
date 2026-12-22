"""Reglas de importación: qué tipo de equipo de la app corresponde a cada tag de la planta.

Un tag de P&ID o de listado de equipos lleva un **código de letras** (``XV``, ``HPS``, ``FCV``…)
rodeado de números de área/lazo: ``03-XV-101``, ``XV101``, ``HPS-01``. Cada regla asocia un código
con una plantilla de componente (y sus parámetros fijos, p. ej. el fluido), con un tipo de
entrada analógica o digital de planta o con «no importar». Las reglas son del usuario: se editan
en la app y se guardan en ``import_rules.json``. Los valores por defecto son solo un punto de
partida.

Sin red ni PLC: solo texto.
"""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.components import ID_PATTERN
from app.domain.digital import KIND_INFO as DIGITAL_KIND_INFO
from app.domain.sensors import KIND_INFO

Action = Literal["template", "analog_input", "digital_input", "ignore"]
MatchMode = Literal["exact", "prefix", "contains"]
MAX_RULES = 300
_ID_RE = re.compile(ID_PATTERN)
_CODE_RE = re.compile(r"[A-Za-z]+")


class ImportRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(
        pattern=r"^[A-Za-z0-9_-]{1,20}$",
        description="Código de letras del tag (XV, HPS, FCV…) o texto que contiene (contains)",
    )
    match: MatchMode = Field(
        default="exact",
        description=(
            "exact: código idéntico; prefix: el código empieza por él; contains: el tag lo "
            "contiene en cualquier parte (en prefix y contains gana el más largo)"
        ),
    )
    action: Action = "template"
    template_id: str | None = Field(default=None, description="Plantilla si action=template")
    analog_kind: str | None = Field(default=None, description="Tipo (PT, TT…) si analog_input")
    digital_kind: str | None = Field(default=None, description="Tipo (DI, PB…) si digital_input")
    overrides: dict[str, Any] = Field(
        default_factory=dict, description="Parámetros fijos de la plantilla (fluido, gas…)"
    )
    description: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def _check(self) -> "ImportRule":
        self.code = self.code.upper()
        if self.match != "contains" and not re.fullmatch(r"[A-Z]{1,10}", self.code):
            raise ValueError(
                f"{self.code}: en «exacto» y «empieza por» el código son solo letras (1 a 10)"
            )
        if self.action == "template":
            if not self.template_id:
                raise ValueError(f"{self.code}: falta la plantilla")
            self.analog_kind = None
            self.digital_kind = None
        elif self.action == "analog_input":
            info = KIND_INFO.get(self.analog_kind or "")
            if info is None or info.default_range is None:
                raise ValueError(
                    f"{self.code}: {self.analog_kind!r} no es un tipo de entrada analógica"
                )
            self.template_id = None
            self.digital_kind = None
            self.overrides = {}
        elif self.action == "digital_input":
            digital = DIGITAL_KIND_INFO.get(self.digital_kind or "")
            if digital is None or digital.variable is not None:
                raise ValueError(
                    f"{self.code}: {self.digital_kind!r} no es un tipo de entrada digital"
                )
            self.template_id = None
            self.analog_kind = None
            self.overrides = {}
        else:
            self.template_id = None
            self.analog_kind = None
            self.digital_kind = None
            self.overrides = {}
        return self


class ImportRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    rules: list[ImportRule] = Field(default_factory=list, max_length=MAX_RULES)

    @model_validator(mode="after")
    def _unique(self) -> "ImportRules":
        seen: set[tuple[str, str]] = set()
        for r in self.rules:
            key = (r.code, r.match)
            if key in seen:
                raise ValueError(f"Regla repetida para el código {r.code}")
            seen.add(key)
        return self


def _rule(code: str, template: str, description: str, match: MatchMode = "exact") -> ImportRule:
    return ImportRule(code=code, match=match, template_id=template, description=description)


DEFAULT_RULES = ImportRules(
    rules=[
        _rule("XV", "valve_on_off", "Válvula todo/nada (on/off)"),
        _rule("SV", "valve_on_off", "Válvula solenoide"),
        _rule("HV", "valve_on_off", "Válvula manual"),
        _rule("FCV", "valve_proportional", "Válvula de control de caudal"),
        _rule("PCV", "valve_proportional", "Válvula de control de presión"),
        _rule("LCV", "valve_proportional", "Válvula de control de nivel"),
        _rule("TCV", "valve_proportional", "Válvula de control de temperatura"),
        _rule("CV", "valve_proportional", "Válvula de control"),
        _rule("HPS", "gas_tank", "Depósito de almacenamiento a presión"),
        _rule("HP", "gas_tank", "Depósito a presión"),
        _rule("TK", "water_tank", "Tanque de agua"),
        _rule("M", "motor", "Motor"),
        _rule("K", "compressor", "Compresor"),
    ]
)


def tag_codes(tag: str) -> list[str]:
    """Grupos de letras del tag en orden (``U100-XV-101A`` → ``["U", "XV", "A"]``)."""
    return [g.upper() for g in _CODE_RE.findall(tag)]


def classify(tag: str, rules: list[ImportRule]) -> tuple[str | None, ImportRule | None]:
    """Código del tag y regla que le corresponde.

    Se prueba cada grupo de letras del tag en orden: primero las reglas exactas y luego las de
    prefijo (gana el prefijo más largo). Así ``U100-XV-101`` es una XV aunque empiece por ``U``.
    Si ningún grupo tiene regla, se prueban las reglas «contiene» sobre el tag entero (gana el
    texto más largo). Sin regla, el código es el primer grupo de letras (para proponer una regla).
    """
    codes = tag_codes(tag)
    exact = {r.code: r for r in rules if r.match == "exact"}
    prefix = sorted((r for r in rules if r.match == "prefix"), key=lambda r: -len(r.code))
    for code in codes:
        if code in exact:
            return code, exact[code]
        for r in prefix:
            if code.startswith(r.code):
                return code, r
    upper = tag.upper()
    contains = sorted((r for r in rules if r.match == "contains"), key=lambda r: -len(r.code))
    for r in contains:
        if r.code in upper:
            return (codes[0] if codes else None), r
    return (codes[0] if codes else None), None


def tag_to_id(tag: str) -> str | None:
    """Id de componente a partir del tag: lo que no sea letra, número, «-» o «_» pasa a «-»."""
    clean = re.sub(r"[^A-Za-z0-9_-]+", "-", tag.strip())
    clean = re.sub(r"-{2,}", "-", clean).strip("-_")[:64].rstrip("-_")
    return clean if _ID_RE.fullmatch(clean) else None


__all__ = [
    "DEFAULT_RULES",
    "ImportRule",
    "ImportRules",
    "classify",
    "tag_codes",
    "tag_to_id",
]
