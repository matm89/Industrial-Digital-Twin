"""Plantillas de componente: parámetros reutilizables para crear instancias.

Los valores de la librería integrada son ejemplos físicos razonables, no datos de la planta
real: hay que ajustarlos (``overrides``) o crear plantillas propias con los datos del equipo.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.catalog import COMPONENT_ADAPTER, COMPONENT_CLASSES
from app.domain.components import ID_PATTERN, Component
from app.domain.signals import SignalSpec

RESERVED_KEYS = frozenset({"kind", "id"})
PLACEHOLDER_ID = "plantilla"


def instantiate(
    template: "ComponentTemplate",
    component_id: str,
    name: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> Component:
    """Crea un componente validado a partir de una plantilla.

    Lanza ``ValueError`` si ``overrides`` intenta cambiar ``kind`` o ``id`` y
    ``pydantic.ValidationError`` si el resultado no es válido.
    """
    extra = overrides or {}
    forbidden = RESERVED_KEYS & extra.keys()
    if forbidden:
        raise ValueError(f"No se puede sobrescribir: {', '.join(sorted(forbidden))}")
    data = {
        **template.params,
        **extra,
        "kind": template.kind,
        "id": component_id,
        "name": name or extra.get("name") or template.name,
    }
    return COMPONENT_ADAPTER.validate_python(data)


class ComponentTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    kind: str
    name: str = Field(min_length=1, max_length=80, description="Nombre por defecto de la instancia")
    description: str = Field(default="", max_length=300)
    params: dict[str, Any] = Field(default_factory=dict)
    builtin: bool = False

    @model_validator(mode="after")
    def _check(self) -> "ComponentTemplate":
        if self.kind not in COMPONENT_CLASSES:
            raise ValueError(f"Tipo de componente desconocido: {self.kind}")
        instantiate(self, PLACEHOLDER_ID)  # los parámetros deben producir un componente válido
        return self

    def signal_specs(self) -> tuple[SignalSpec, ...]:
        return instantiate(self, PLACEHOLDER_ID).signal_specs()


def _builtin(tid: str, kind: str, name: str, description: str, **params: Any) -> ComponentTemplate:
    return ComponentTemplate(
        id=tid, kind=kind, name=name, description=description, params=params, builtin=True
    )


_VALVE = {"kv_max_m3h": 4.0, "fail_position": "closed", "initial_position": 0.0}
_GAS = {
    "temperature_k": 293.15,
    "initial_pressure_pa": 200_000.0,
    "psl_pa": 150_000.0,
    "psh_pa": 800_000.0,
    "max_working_pressure_pa": 1_000_000.0,
    "relief_set_pa": 1_100_000.0,
    "burst_pa": 2_000_000.0,
}

_COMPRESSOR = {
    "rated_mass_flow_kg_s": 0.0005,
    "rated_power_w": 2000.0,
    "max_pressure_ratio": 10.0,
    "min_suction_alarm_pa": 120_000.0,
    "max_discharge_alarm_pa": 900_000.0,
    "min_suction_pressure_pa": 100_000.0,
    "max_discharge_pressure_pa": 1_000_000.0,
    "accel_time_s": 3.0,
    "decel_time_s": 6.0,
}

BUILTIN_TEMPLATES: tuple[ComponentTemplate, ...] = (
    _builtin(
        "valve_on_off_water",
        "valve",
        "Válvula on/off agua",
        "Ejemplo: todo/nada, carrera 2 s",
        fluid="water",
        actuation="on_off",
        stroke_time_s=2.0,
        **_VALVE,
    ),
    _builtin(
        "valve_modulating_water",
        "valve",
        "Válvula modulante agua",
        "Ejemplo: carrera 10 s",
        fluid="water",
        actuation="modulating",
        stroke_time_s=10.0,
        **_VALVE,
    ),
    _builtin(
        "valve_on_off_h2",
        "valve",
        "Válvula on/off H2",
        "Ejemplo: todo/nada, carrera 2 s",
        fluid="h2",
        actuation="on_off",
        stroke_time_s=2.0,
        **_VALVE,
    ),
    _builtin(
        "valve_modulating_h2",
        "valve",
        "Válvula modulante H2",
        "Ejemplo: carrera 10 s",
        fluid="h2",
        actuation="modulating",
        stroke_time_s=10.0,
        **_VALVE,
    ),
    _builtin(
        "motor_fixed_speed",
        "motor",
        "Motor velocidad fija",
        "Ejemplo: 1,5 kW, 1450 rpm",
        rated_power_w=1500.0,
        rated_speed_rpm=1450.0,
        accel_time_s=2.0,
        decel_time_s=5.0,
    ),
    _builtin(
        "motor_vfd",
        "motor",
        "Motor con variador",
        "Ejemplo: 1,5 kW, variador, mín. 20 %",
        rated_power_w=1500.0,
        rated_speed_rpm=1450.0,
        accel_time_s=5.0,
        decel_time_s=8.0,
        variable_speed=True,
        min_speed_fraction=0.2,
    ),
    _builtin(
        "compressor_h2",
        "compressor",
        "Compresor H2",
        "Ejemplo: 1,8 kg/h nominal, relación 10",
        gas="h2",
        **_COMPRESSOR,
    ),
    _builtin(
        "compressor_air",
        "compressor",
        "Compresor aire",
        "Ejemplo: 1,8 kg/h nominal, relación 10",
        gas="air",
        **_COMPRESSOR,
    ),
    _builtin(
        "water_tank_1m3",
        "water_tank",
        "Depósito agua 1 m³",
        "Ejemplo: 1 m² x 1 m",
        cross_section_area_m2=1.0,
        height_m=1.0,
        initial_level_m=0.5,
        lsll_m=0.1,
        lsl_m=0.2,
        lsh_m=0.8,
        lshh_m=0.9,
    ),
    _builtin(
        "gas_tank_h2_50l",
        "gas_tank",
        "Depósito H2 50 L",
        "Ejemplo: 50 L, hasta 10 bar abs",
        gas="h2",
        volume_m3=0.05,
        **_GAS,
    ),
    _builtin(
        "gas_tank_air_100l",
        "gas_tank",
        "Depósito aire 100 L",
        "Ejemplo: 100 L, hasta 10 bar abs",
        gas="air",
        volume_m3=0.1,
        **_GAS,
    ),
)
