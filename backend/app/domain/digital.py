"""Sensores digitales (ISA-5.1): presostatos, termostatos, interruptores de nivel y
elementos de operador (pulsador, selector, seta de emergencia).

Cadena de señal (en este orden):
  proceso → condición lógica con histéresis ("disparado"/"pulsado")
          → forzado (mode="forced": la condición se fija a forced_value)
          → contacto (NA: cerrado si hay condición; NC: cerrado si NO la hay)
          → línea (rotura: el PLC lee 0; cortocircuito: el PLC lee 1)
          → bit que ve el PLC.

El fallo de línea es silencioso para un módulo DI estándar: un contacto NA con el cable roto
lee 0 ("sin disparo"), mientras que uno NC lee 0 ("disparado", a prueba de fallos). La lectura
lleva ``diagnostic`` para que la interfaz lo muestre, aunque el PLC solo ve el bit.
Polaridad y direcciones concretas son del mapping; aquí solo el comportamiento del contacto.
"""

import math
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.components import ID_PATTERN

DigitalKind = Literal["PSH", "PSL", "LSH", "LSL", "TSH", "TSL", "PB", "SS", "ES"]
Contact = Literal["NO", "NC"]
DigitalLineFault = Literal["none", "open_circuit", "short_circuit"]


@dataclass(frozen=True)
class DigitalKindInfo:
    description: str
    variable: str | None  # None = elemento de operador (sin variable de proceso)
    unit: str | None
    targets: frozenset[str]
    high: bool = True  # True: dispara al subir; False: al bajar
    default_contact: Contact = "NO"


KIND_INFO: dict[str, DigitalKindInfo] = {
    "PSH": DigitalKindInfo(
        "Presostato de alta", "pressure", "Pa", frozenset({"gas_tank", "compressor"}), high=True
    ),
    "PSL": DigitalKindInfo(
        "Presostato de baja", "pressure", "Pa", frozenset({"gas_tank", "compressor"}), high=False
    ),
    "LSH": DigitalKindInfo(
        "Interruptor de nivel alto", "level", "m", frozenset({"water_tank"}), high=True
    ),
    "LSL": DigitalKindInfo(
        "Interruptor de nivel bajo", "level", "m", frozenset({"water_tank"}), high=False
    ),
    "TSH": DigitalKindInfo(
        "Termostato de alta", "temperature", "K", frozenset({"gas_tank"}), high=True
    ),
    "TSL": DigitalKindInfo(
        "Termostato de baja", "temperature", "K", frozenset({"gas_tank"}), high=False
    ),
    "PB": DigitalKindInfo("Pulsador (momentáneo)", None, None, frozenset()),
    "SS": DigitalKindInfo("Selector / interruptor (mantenido)", None, None, frozenset()),
    "ES": DigitalKindInfo("Seta de emergencia", None, None, frozenset(), default_contact="NC"),
}


class DigitalSensor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=80)
    tag: str | None = Field(default=None, max_length=20, description="Tag ISA de instrumento")
    kind: DigitalKind
    target: str | None = Field(
        default=None, pattern=ID_PATTERN, description="Componente medido (interruptores de proceso)"
    )
    port: Literal["suction", "discharge"] | None = Field(
        default=None, description="Puerto vigilado de un compresor (obligatorio solo con él)"
    )
    setpoint: float | None = Field(
        default=None, allow_inf_nan=False, description="Umbral de disparo (unidad SI)"
    )
    hysteresis: float = Field(
        default=0.0, ge=0, allow_inf_nan=False, description="Banda de rearme (unidad SI)"
    )
    contact: Contact | None = Field(
        default=None, description="NO/NC; por defecto NC en ES y NO en el resto"
    )
    initial_state: bool = Field(default=False, description="Estado inicial (elementos de operador)")
    mode: Literal["process", "forced"] = Field(
        default="process", description="forced: la condición se fija a forced_value"
    )
    forced_value: bool | None = Field(default=None, description="Condición forzada (True=disparo)")
    line_fault: DigitalLineFault = Field(default="none", description="Fallo de la línea al PLC")

    @property
    def info(self) -> DigitalKindInfo:
        return KIND_INFO[self.kind]

    @property
    def process_key(self) -> str | None:
        v = self.info.variable
        if v is None:
            return None
        return v if self.port is None else f"{self.port}_{v}"

    @property
    def is_operator(self) -> bool:
        return self.info.variable is None

    @property
    def contact_type(self) -> Contact:
        return self.contact or self.info.default_contact

    @model_validator(mode="after")
    def _check(self) -> "DigitalSensor":
        if self.is_operator:
            if self.port is not None:
                raise ValueError(f"{self.kind} es un elemento de operador: sin port")
            if self.target is not None or self.setpoint is not None:
                raise ValueError(f"{self.kind} es un elemento de operador: sin target ni setpoint")
            if self.hysteresis != 0.0:
                raise ValueError(f"{self.kind} no admite histéresis")
        else:
            if self.target is None or self.setpoint is None:
                raise ValueError(f"{self.kind} exige target y setpoint")
            if self.initial_state:
                raise ValueError("initial_state solo aplica a elementos de operador")
            if self.info.unit in ("m", "K") and self.setpoint < 0:
                raise ValueError(f"{self.kind}: setpoint no puede ser negativo")
            if self.info.unit == "Pa" and self.setpoint <= 0:
                raise ValueError(f"{self.kind}: setpoint debe ser > 0 (Pa absolutos)")
        if self.mode == "forced" and self.forced_value is None:
            raise ValueError("mode=forced exige forced_value")
        return self


@dataclass(frozen=True)
class DigitalState:
    active: bool = False  # condición de proceso con histéresis (antes de forzar)


@dataclass(frozen=True)
class DigitalReading:
    value: bool  # bit que ve el PLC
    condition: bool  # condición lógica efectiva (tras forzado, antes de contacto y línea)
    forced: bool = False
    line_state: Literal["ok", "open_circuit", "short_circuit"] = "ok"
    diagnostic: str | None = None


def _process_condition(sensor: DigitalSensor, value: float, was_active: bool) -> bool:
    assert sensor.setpoint is not None
    if sensor.info.high:
        return value >= sensor.setpoint or (
            was_active and value > sensor.setpoint - sensor.hysteresis
        )
    return value <= sensor.setpoint or (was_active and value < sensor.setpoint + sensor.hysteresis)


def step_digital(
    sensor: DigitalSensor,
    process_value: float | None,
    operator_state: bool,
    state: DigitalState,
) -> tuple[DigitalReading, DigitalState]:
    """Calcula la lectura. Función pura: el estado entra y sale explícito."""
    diagnostic: str | None = None
    if sensor.is_operator:
        active = operator_state
    elif process_value is None:
        active, diagnostic = state.active, "no_process_value"
    elif not math.isfinite(process_value):
        active, diagnostic = state.active, "invalid_process_value"
    else:
        active = _process_condition(sensor, process_value, state.active)
    new_state = DigitalState(active=active)

    forced = sensor.mode == "forced"
    condition = bool(sensor.forced_value) if forced else active
    if forced:
        diagnostic = "forced"
    closed = condition if sensor.contact_type == "NO" else not condition

    if sensor.line_fault == "open_circuit":
        reading = DigitalReading(False, condition, forced, "open_circuit", "line_open")
    elif sensor.line_fault == "short_circuit":
        reading = DigitalReading(True, condition, forced, "short_circuit", "line_short")
    else:
        reading = DigitalReading(closed, condition, forced, "ok", diagnostic)
    return reading, new_state
