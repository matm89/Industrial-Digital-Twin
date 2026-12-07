"""Topología hidráulica/neumática soportada por el motor.

Cada válvula une un depósito aguas arriba con un depósito aguas abajo, o descarga a la
atmósfera si su salida no está conectada. Cada compresor lleva gas de un depósito de
aspiración a uno de descarga. La descarga es obligatoria; la aspiración también, salvo en un
compresor de aire, que sin conexión aspira de la atmósfera. Los motores no tienen puertos de
fluido y funcionan por su cuenta. Una válvula o un compresor sin ninguna conexión se simula
aislado (banco de pruebas): responde a sus órdenes, pero no mueve fluido (enlace con
``upstream`` y ``downstream`` a ``None``). Se rechazan (con un código) las configuraciones que el
motor todavía no sabe resolver; la planta debe ser además válida (`validate_plant`).
"""

from dataclasses import dataclass

from app.domain.components import Compressor, Valve
from app.domain.fluids import Fluid, Gas
from app.domain.plant import Plant, validate_plant

TANK_KINDS = ("water_tank", "gas_tank")


class ModelError(Exception):
    """El modelo no se puede cargar en el motor."""

    def __init__(self, code: str, message: str, details: list[dict[str, str]] | None = None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = details or []


@dataclass(frozen=True)
class ValveLink:
    """Elemento en línea (válvula o compresor) entre dos depósitos."""

    valve_id: str  # id del elemento (válvula o compresor)
    upstream: str | None  # depósito de la entrada (aspiración en un compresor); None = atmósfera
    downstream: str | None  # depósito de la salida; None = atmósfera (solo válvulas)
    fluid: Fluid

    @property
    def isolated(self) -> bool:
        """Elemento sin ninguna conexión: se prueba suelto y no mueve fluido."""
        return self.upstream is None and self.downstream is None


@dataclass(frozen=True)
class Topology:
    links: dict[str, ValveLink]  # id de válvula → enlace
    compressors: dict[str, ValveLink]  # id de compresor → enlace (aspiración → descarga)
    connection_element: dict[str, str]  # id de conexión → válvula o compresor que la atraviesa


def build_topology(plant: Plant) -> Topology:
    report = validate_plant(plant)
    errors = [i for i in report.issues if i.severity == "error"]
    if errors:
        raise ModelError(
            "plant_invalid",
            "La planta tiene errores de validación",
            [{"code": i.code, "message": i.message, "path": i.path} for i in errors],
        )
    by_id = {c.id: c for c in plant.components}

    def inline(comp_id: str) -> bool:
        return isinstance(by_id[comp_id], Valve | Compressor)

    into: dict[str, str] = {}  # elemento → conexión que llega a su entrada
    out_of: dict[str, str] = {}  # elemento → conexión que sale de su salida
    conn_element: dict[str, str] = {}
    for conn in plant.connections:
        src, dst = conn.source.split(".")[0], conn.target.split(".")[0]
        src_inline, dst_inline = inline(src), inline(dst)
        if not src_inline and not dst_inline:
            raise ModelError(
                "direct_tank_connection",
                f"{conn.id}: dos depósitos no pueden conectarse sin una válvula intermedia",
            )
        if src_inline and dst_inline:
            both_valves = isinstance(by_id[src], Valve) and isinstance(by_id[dst], Valve)
            raise ModelError(
                "valve_chain_not_supported" if both_valves else "element_chain_not_supported",
                f"{conn.id}: dos elementos en línea seguidos no están soportados todavía",
            )
        if dst_inline:
            into[dst], conn_element[conn.id] = conn.id, dst
        else:
            out_of[src], conn_element[conn.id] = conn.id, src

    conns = {c.id: c for c in plant.connections}
    links: dict[str, ValveLink] = {}
    compressors: dict[str, ValveLink] = {}
    for comp in plant.components:
        if not isinstance(comp, Valve | Compressor):
            continue
        if comp.id not in into and comp.id not in out_of:  # suelto: se prueba aislado
            isolated = ValveLink(comp.id, None, None, comp.fluid)
            (compressors if isinstance(comp, Compressor) else links)[comp.id] = isolated
            continue
        air_intake = isinstance(comp, Compressor) and comp.gas is Gas.AIR
        if comp.id not in into and not air_intake:
            code = (
                "valve_without_supply" if isinstance(comp, Valve) else "compressor_without_suction"
            )
            raise ModelError(code, f"{comp.id}: su entrada no está conectada a un depósito")
        upstream = conns[into[comp.id]].source.split(".")[0] if comp.id in into else None
        downstream = conns[out_of[comp.id]].target.split(".")[0] if comp.id in out_of else None
        if isinstance(comp, Compressor):
            if downstream is None:
                raise ModelError(
                    "compressor_without_discharge",
                    f"{comp.id}: su descarga debe estar conectada a un depósito",
                )
            compressors[comp.id] = ValveLink(comp.id, upstream, downstream, comp.fluid)
        else:
            links[comp.id] = ValveLink(comp.id, upstream, downstream, comp.fluid)
    return Topology(links=links, compressors=compressors, connection_element=conn_element)
