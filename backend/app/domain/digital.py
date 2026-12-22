"""Sensores digitales (ISA-5.1): presostatos, flujostatos, termostatos, interruptores de nivel,
elementos de operador (pulsador, selector, seta de emergencia) y entrada digital genérica (DI).

Cadena de señal (en este orden):
  proceso → condición lógica con histéresis ("disparado"/"pulsado")
          → avería del interruptor (fault: stuck_inactive no conmuta aunque llegue la
            condición; stuck_active se queda disparado)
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
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.components import ID_PATTERN

DigitalKind = Literal[
    "PSH", "PSL", "FSH", "FSL", "LSH", "LSL", "TSH", "TSL", "PB", "SS", "ES", "DI"
]  # fmt: skip
Contact = Literal["NO", "NC"]
DigitalLineFault = Literal["none", "open_circuit", "short_circuit"]
DigitalFault = Literal["none", "stuck_inactive", "stuck_active"]


@dataclass(frozen=True)
class DigitalKindInfo:
    description: str
    variable: str | None  # None = operador o genérica (sin variable de proceso)
    unit: str | None
    targets: frozenset[str]
    high: bool = True  # True: dispara al subir; False: al bajar
    default_contact: Contact = "NO"
    gas_variable: str | None = None  # variable con gas (H2, aire) si difiere de la del agua
    gas_unit: str | None = None

    def variable_for(self, fluid: str | None) -> str | None:
        if fluid is not None and fluid != "water" and self.gas_variable is not None:
            return self.gas_variable
        return self.variable

    def unit_for(self, fluid: str | None) -> str | None:
        if fluid is not None and fluid != "water" and self.gas_unit is not None:
            return self.gas_unit
        return self.unit


KIND_INFO: dict[str, DigitalKindInfo] = {
    "PSH": DigitalKindInfo(
        "Presostato de alta",
        "pressure",
        "Pa",
        frozenset({"gas_tank", "water_tank", "compressor"}),
        high=True,
    ),
    "PSL": DigitalKindInfo(
        "Presostato de baja",
        "pressure",
        "Pa",
        frozenset({"gas_tank", "water_tank", "compressor"}),
        high=False,
    ),
    "FSH": DigitalKindInfo(
        "Flujostato de alto caudal (agua: m3/s; gas: kg/s)",
        "flow",
        "m3/s",
        frozenset({"valve", "connection"}),
        high=True,
        gas_variable="mass_flow",
        gas_unit="kg/s",
    ),
    "FSL": DigitalKindInfo(
        "Flujostato de bajo caudal (agua: m3/s; gas: kg/s)",
        "flow",
        "m3/s",
        frozenset({"valve", "connection"}),
        high=False,
        gas_variable="mass_flow",
        gas_unit="kg/s",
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
    "DI": DigitalKindInfo("Entrada digital genérica (estado propio)", None, None, frozenset()),
}


def digital_plant_input(sensor_id: str, kind: str, name: str | None = None) -> "DigitalSensor":
    """Entrada digital de planta recién creada: en reposo y con el contacto propio de su tipo."""
    if KIND_INFO[kind].variable is not None:
        raise ValueError(f"{kind} no puede ser una entrada de planta (necesita medir un equipo)")
    return DigitalSensor(id=sensor_id, name=name or sensor_id, kind=cast(DigitalKind, kind))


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
    initial_state: bool = Field(
        default=False, description="Estado inicial (entradas sin equipo medido)"
    )
    mode: Literal["process", "forced"] = Field(
        default="process", description="forced: la condición se fija a forced_value"
    )
    forced_value: bool | None = Field(default=None, description="Condición forzada (True=disparo)")
    fault: DigitalFault = Field(
        default="none",
        description="Avería del interruptor: stuck_inactive (no conmuta) o stuck_active "
        "(se queda disparado)",
    )
    line_fault: DigitalLineFault = Field(default="none", description="Fallo de la línea al PLC")

    @property
    def info(self) -> DigitalKindInfo:
        return KIND_INFO[self.kind]

    def process_key(self, fluid: str | None = None) -> str | None:
        """Clave en los valores de proceso del objetivo (el caudal depende del fluido)."""
        v = self.info.variable_for(fluid)
        if v is None:
            return None
        return v if self.port is None else f"{self.port}_{v}"

    @property
    def is_operator(self) -> bool:
        """Sin variable de proceso: su estado lo pone el usuario (operador o genérica)."""
        return self.info.variable is None

    @property
    def contact_type(self) -> Contact:
        return self.contact or self.info.default_contact

    @model_validator(mode="after")
    def _check(self) -> "DigitalSensor":
        if self.is_operator:
            if self.port is not None:
                raise ValueError(f"{self.kind} no mide ningún equipo: sin port")
            if self.target is not None or self.setpoint is not None:
                raise ValueError(f"{self.kind} no mide ningún equipo: sin target ni setpoint")
            if self.hysteresis != 0.0:
                raise ValueError(f"{self.kind} no admite histéresis")
        else:
            if self.target is None or self.setpoint is None:
                raise ValueError(f"{self.kind} exige target y setpoint")
            if self.initial_state:
                raise ValueError("initial_state solo aplica a entradas sin equipo medido")
            if self.info.unit in ("m", "K") and self.setpoint < 0:
                raise ValueError(f"{self.kind}: setpoint no puede ser negativo")
            if self.info.unit == "Pa" and self.setpoint <= 0:
                raise ValueError(f"{self.kind}: setpoint debe ser > 0")
            if self.info.variable == "flow" and self.setpoint <= 0:
                raise ValueError(f"{self.kind}: setpoint debe ser > 0")
        if self.mode == "forced" and self.forced_value is None:
            raise ValueError("mode=forced exige forced_value")
        return self


@dataclass(frozen=True)
class DigitalState:
    active: bool = False  # condición de proceso con histéresis (antes de forzar)


@dataclass(frozen=True)
class DigitalReading:
    value: bool  # bit que ve el PLC
    condition: bool  # condición lógica efectiva (tras avería y forzado, antes de contacto y línea)
    forced: bool = False
    line_state: Literal["ok", "open_circuit", "short_circuit"] = "ok"
    diagnostic: str | None = None
    process_condition: bool = False  # condición real del proceso (con histéresis)
    fault: DigitalFault = "none"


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

    device = active  # lo que hace el interruptor, tras su posible avería
    if sensor.fault == "stuck_inactive":
        device, diagnostic = False, "stuck_inactive"
    elif sensor.fault == "stuck_active":
        device, diagnostic = True, "stuck_active"

    forced = sensor.mode == "forced"
    condition = bool(sensor.forced_value) if forced else device
    if forced:
        diagnostic = "forced"
    closed = condition if sensor.contact_type == "NO" else not condition

    line: Literal["ok", "open_circuit", "short_circuit"]
    if sensor.line_fault == "open_circuit":
        value, line, diagnostic = False, "open_circuit", "line_open"
    elif sensor.line_fault == "short_circuit":
        value, line, diagnostic = True, "short_circuit", "line_short"
    else:
        value, line = closed, "ok"
    reading = DigitalReading(
        value,
        condition,
        forced,
        line,
        diagnostic,
        process_condition=active,
        fault=sensor.fault,
    )
    return reading, new_state
