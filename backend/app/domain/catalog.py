"""Catálogo de tipos de componente: registro único de lo que la planta puede contener.

Añadir un tipo nuevo (motor, compresor…) = crear su clase en ``components.py``, incluirla en la
unión ``Component`` y registrarla en ``COMPONENT_CLASSES``. Un test comprueba que ambas
listas coinciden.
"""

from typing import Any, get_args

from pydantic import BaseModel, TypeAdapter

from app.domain.components import (
    Component,
    ComponentBase,
    Compressor,
    GasTank,
    Motor,
    Valve,
    WaterTank,
)

COMPONENT_CLASSES: dict[str, type[ComponentBase]] = {
    "water_tank": WaterTank,
    "gas_tank": GasTank,
    "valve": Valve,
    "motor": Motor,
    "compressor": Compressor,
}

COMPONENT_ADAPTER: TypeAdapter[Component] = TypeAdapter(Component)


class ComponentType(BaseModel):
    kind: str
    label: str
    summary: str
    ports: list[str]
    multi_port: bool  # varias conexiones por puerto (depósitos)
    json_schema: dict[str, Any]


def union_kinds() -> set[str]:
    """Valores de ``kind`` de la unión discriminada ``Component``."""
    union = get_args(Component)[0]
    return {str(get_args(cls.model_fields["kind"].annotation)[0]) for cls in get_args(union)}


def component_types() -> list[ComponentType]:
    return [
        ComponentType(
            kind=kind,
            label=cls.label,
            summary=cls.summary,
            ports=list(cls.ports),
            multi_port=cls.multi_port,
            json_schema=cls.model_json_schema(),
        )
        for kind, cls in COMPONENT_CLASSES.items()
    ]
