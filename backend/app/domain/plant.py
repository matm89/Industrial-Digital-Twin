"""Planta: conjunto de componentes y conexiones, con validación estructural."""

from collections import Counter
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.components import ID_PATTERN, PORTS, Component, GasTank, Motor, WaterTank
from app.domain.digital import KIND_INFO as DIGITAL_KIND_INFO
from app.domain.digital import DigitalSensor
from app.domain.flows import WATER_DENSITY, G
from app.domain.sensors import KIND_INFO, Sensor
from app.domain.signals import Signal

PORT_REF_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(inlet|outlet)$"


# Errores que no impiden guardar un borrador; solo bloquean la ejecución. (Un componente sin
# conexiones ya no es un error: es un aviso y el motor lo simula aislado.)
DRAFT_ALLOWED_CODES: frozenset[str] = frozenset()


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    source: str = Field(pattern=PORT_REF_PATTERN, description="<componente>.outlet")
    target: str = Field(pattern=PORT_REF_PATTERN, description="<componente>.inlet")


class Plant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    name: str = Field(default="Planta", min_length=1, max_length=80)
    components: list[Component] = Field(default_factory=list)
    connections: list[Connection] = Field(default_factory=list)
    sensors: list[Sensor] = Field(default_factory=list)
    digital_sensors: list[DigitalSensor] = Field(default_factory=list)


class Issue(BaseModel):
    severity: Literal["error", "warning"]
    code: str
    message: str
    path: str


class ValidationReport(BaseModel):
    valid: bool
    issues: list[Issue]


def _split(ref: str) -> tuple[str, str]:
    comp, port = ref.split(".", 1)
    return comp, port


Reporter = Callable[[str, str, str], None]


def _expected_range(sensor: Sensor, target: Component) -> tuple[float, float] | None:
    """Rango físico esperable de la variable medida, si se conoce."""
    if isinstance(target, WaterTank):
        if sensor.kind == "LT":
            return 0.0, target.height_m
        if sensor.kind == "PT":
            return 0.0, WATER_DENSITY * G * target.height_m
        if sensor.kind == "UT" and sensor.mount_height_m is not None:
            return sensor.mount_height_m - target.height_m, sensor.mount_height_m
    if isinstance(target, GasTank):
        if sensor.kind == "PT":
            return 0.0, target.max_working_pressure_pa
        if sensor.kind == "TT":
            return target.temperature_k, target.temperature_k
    return None


def _target_fluid(
    target_id: str, by_id: dict[str, Component], connections: list[Connection]
) -> str | None:
    """Fluido del objetivo: el del componente, o el del origen de la conexión."""
    if target_id in by_id:
        return by_id[target_id].fluid.value
    for conn in connections:
        if conn.id == target_id:
            source = by_id.get(conn.source.split(".")[0])
            return source.fluid.value if source is not None else None
    return None


def _port_ok(port: str | None, target_kind: str, variable: str | None) -> bool:
    """Las presiones de un compresor exigen puerto (aspiración/descarga); nada más lo admite."""
    return (port is not None) == (target_kind == "compressor" and variable == "pressure")


def _port_message(sensor_id: str, port: str | None, target_kind: str) -> str:
    if port is None:
        return f"{sensor_id}: la presión de un compresor exige port (suction o discharge)"
    return f"{sensor_id}: port solo aplica a presiones de un compresor, no a {target_kind}"


# Variables de proceso que publica el motor de simulación, por tipo de objetivo
PROCESS_VARIABLES: dict[str, frozenset[str]] = {
    "water_tank": frozenset({"level", "pressure"}),
    "gas_tank": frozenset({"pressure", "temperature"}),
    "valve": frozenset({"position", "differential_pressure", "flow", "mass_flow"}),
    "motor": frozenset({"speed_fraction"}),
    "compressor": frozenset({"speed_fraction", "suction_pressure", "discharge_pressure"}),
    "connection": frozenset({"flow", "mass_flow"}),
}


def _validate_sensors(
    plant: Plant, by_id: dict[str, Component], err: Reporter, warn: Reporter
) -> None:
    conn_ids = {c.id for c in plant.connections}
    namespaces: dict[str, set[str]] = {}
    for kind, ids in (
        ("componente", {c.id for c in plant.components}),
        ("conexión", conn_ids),
        ("sensor", {s.id for s in plant.sensors}),
        ("sensor digital", {s.id for s in plant.digital_sensors}),
    ):
        for i in ids:
            namespaces.setdefault(i, set()).add(kind)
    for i, kinds in namespaces.items():
        if len(kinds) > 1:
            err("id_conflict", f"El id {i} se usa en: {', '.join(sorted(kinds))}", i)

    for sid, n in Counter(s.id for s in plant.sensors).items():
        if n > 1:
            err("duplicate_sensor_id", f"Sensor duplicado: {sid}", f"sensors.{sid}")

    for s in plant.sensors:
        path = f"sensors.{s.id}"
        if s.mode == "simulated" and s.target is not None:  # en una entrada de planta es lo normal
            warn("sensor_simulated", f"{s.id} está en modo simulado ({s.simulated_value})", path)
        if s.mode == "curve" and s.target is not None:
            warn("sensor_curve", f"{s.id} sigue una curva simulada", path)
        if s.curve is not None:
            for cond in (s.curve.start_when, s.curve.stop_when):
                if cond is not None and cond.sensor_id not in {x.id for x in plant.sensors}:
                    err(
                        "unknown_trigger_sensor",
                        f"La curva de {s.id} usa un sensor inexistente: {cond.sensor_id}",
                        path,
                    )
        if s.fault != "none":
            warn("sensor_fault_active", f"{s.id} tiene el fallo de transmisor {s.fault}", path)
        if s.line_fault != "none":
            warn("sensor_line_fault_active", f"{s.id} tiene fallo de línea {s.line_fault}", path)
        info = KIND_INFO[s.kind]
        if s.target is None:  # AI puramente simulada: no mide nada del proceso
            continue
        target = by_id.get(s.target)
        target_kind: str
        if target is not None:
            target_kind = target.kind
        elif s.target in conn_ids:
            target_kind = "connection"
        else:
            err(
                "unknown_target", f"El sensor {s.id} mide un objetivo inexistente: {s.target}", path
            )
            continue
        if target_kind not in info.targets:
            err(
                "unsupported_variable",
                f"{s.kind} ({info.variable}) no se puede medir en {target_kind} {s.target}",
                path,
            )
            continue
        if s.kind == "AI" and s.source_variable not in PROCESS_VARIABLES.get(target_kind, ()):
            err(
                "unsupported_variable",
                f"{s.id}: {target_kind} {s.target} no publica la variable {s.source_variable}; "
                f"disponibles: {sorted(PROCESS_VARIABLES.get(target_kind, ()))}",
                path,
            )
            continue
        if not _port_ok(s.port, target_kind, info.variable):
            err("invalid_port", _port_message(s.id, s.port, target_kind), path)
            continue
        if info.fluids is not None:
            fluid = _target_fluid(s.target, by_id, plant.connections)
            if fluid is not None and fluid not in info.fluids:
                err(
                    "unsupported_fluid",
                    f"{s.kind} no mide {fluid} ({s.target}); admite: {sorted(info.fluids)}",
                    path,
                )
                continue
        if target is not None and (expected := _expected_range(s, target)) is not None:
            low, high = expected
            if s.range_min > low or s.range_max < high:
                warn(
                    "range_may_clip",
                    f"La escala de {s.id} [{s.range_min}, {s.range_max}] {s.unit} no cubre "
                    f"el rango esperable [{low:.4g}, {high:.4g}]",
                    path,
                )


def _validate_digital(
    plant: Plant, by_id: dict[str, Component], err: Reporter, warn: Reporter
) -> None:
    conn_ids = {c.id for c in plant.connections}
    for sid, n in Counter(s.id for s in plant.digital_sensors).items():
        if n > 1:
            err("duplicate_sensor_id", f"Sensor digital duplicado: {sid}", f"digital_sensors.{sid}")
    for s in plant.digital_sensors:
        path = f"digital_sensors.{s.id}"
        if s.mode == "forced":
            warn("digital_forced", f"{s.id} está forzado a {s.forced_value}", path)
        if s.fault != "none":
            warn("digital_fault_active", f"{s.id} tiene la avería {s.fault}", path)
        if s.line_fault != "none":
            warn("digital_line_fault_active", f"{s.id} tiene fallo de línea {s.line_fault}", path)
        if s.is_operator:
            continue
        assert s.target is not None
        target = by_id.get(s.target)
        target_kind: str
        if target is not None:
            target_kind = target.kind
        elif s.target in conn_ids:
            target_kind = "connection"
        else:
            err("unknown_target", f"{s.id} vigila un objetivo inexistente: {s.target}", path)
            continue
        if target_kind not in DIGITAL_KIND_INFO[s.kind].targets:
            err(
                "unsupported_variable",
                f"{s.kind} ({s.info.variable}) no se puede vigilar en {target_kind} {s.target}",
                path,
            )
        elif not _port_ok(s.port, target_kind, s.info.variable):
            err("invalid_port", _port_message(s.id, s.port, target_kind), path)


def _validate_motors(plant: Plant, by_id: dict[str, Component], err: Reporter) -> None:
    for m in plant.components:
        if not isinstance(m, Motor) or m.overpressure_protection is None:
            continue
        cfg = m.overpressure_protection
        path = f"components.{m.id}.overpressure_protection"
        watched = by_id.get(cfg.watch)
        if watched is None:
            err("unknown_target", f"{m.id} vigila un componente inexistente: {cfg.watch}", path)
        elif watched.kind not in ("gas_tank", "water_tank", "compressor"):
            err(
                "unsupported_variable",
                f"{m.id} no puede vigilar la presión de {watched.kind} {cfg.watch}",
                path,
            )
        elif not _port_ok(cfg.port, watched.kind, "pressure"):
            err("invalid_port", _port_message(m.id, cfg.port, watched.kind), path)


def validate_plant(plant: Plant) -> ValidationReport:
    issues: list[Issue] = []

    def err(code: str, message: str, path: str) -> None:
        issues.append(Issue(severity="error", code=code, message=message, path=path))

    def warn(code: str, message: str, path: str) -> None:
        issues.append(Issue(severity="warning", code=code, message=message, path=path))

    ids = Counter(c.id for c in plant.components)
    for cid, n in ids.items():
        if n > 1:
            err("duplicate_component_id", f"Componente duplicado: {cid}", f"components.{cid}")
    by_id = {c.id: c for c in plant.components}

    conn_ids = Counter(c.id for c in plant.connections)
    for cid, n in conn_ids.items():
        if n > 1:
            err("duplicate_connection_id", f"Conexión duplicada: {cid}", f"connections.{cid}")

    used_ports: Counter[str] = Counter()
    connected: set[str] = set()
    for conn in plant.connections:
        path = f"connections.{conn.id}"
        s_comp, s_port = _split(conn.source)
        t_comp, t_port = _split(conn.target)
        ok = True
        for comp, ref in ((s_comp, conn.source), (t_comp, conn.target)):
            if comp not in by_id:
                err("unknown_component", f"Componente inexistente en {ref}", path)
                ok = False
        if s_port != "outlet" or t_port != "inlet":
            err("wrong_direction", "Una conexión va de un outlet a un inlet", path)
            ok = False
        for comp, port in ((s_comp, s_port), (t_comp, t_port)):
            if comp in by_id and port not in by_id[comp].ports:
                err("unknown_port", f"{comp} ({by_id[comp].kind}) no tiene puerto {port}", path)
                ok = False
        if s_comp == t_comp:
            err("self_connection", "Un componente no puede conectarse consigo mismo", path)
            ok = False
        if not ok:
            continue
        if by_id[s_comp].fluid != by_id[t_comp].fluid:
            err(
                "fluid_mismatch",
                f"Fluidos incompatibles: {s_comp} ({by_id[s_comp].fluid.value}) "
                f"con {t_comp} ({by_id[t_comp].fluid.value})",
                path,
            )
        for ref in (conn.source, conn.target):
            used_ports[ref] += 1
            if used_ports[ref] == 2 and not by_id[_split(ref)[0]].multi_port:
                err("port_already_connected", f"Puerto ya conectado: {ref}", path)
        connected.update((s_comp, t_comp))

    for cid, component in by_id.items():
        if component.ports and cid not in connected:
            warn(
                "orphan_component",
                f"Componente sin conexiones: {cid}. Se simula aislado (sin intercambio de fluido)",
                f"components.{cid}",
            )

    _validate_sensors(plant, by_id, err, warn)
    _validate_digital(plant, by_id, err, warn)
    _validate_motors(plant, by_id, err)
    return ValidationReport(valid=not any(i.severity == "error" for i in issues), issues=issues)


def plant_signals(plant: Plant) -> list[Signal]:
    """Señales que la planta expone al PLC: componentes y sensores analógicos y digitales."""
    signals = [sig for c in plant.components for sig in c.signals()]
    signals += [
        Signal(
            id=s.id,
            source="sensor",
            owner_id=s.target or s.id,
            direction="feedback",
            data_type="real",
            unit=s.unit,
            description=KIND_INFO[s.kind].description,
            range_min=s.range_min,
            range_max=s.range_max,
            electrical_signal=s.signal,
        )
        for s in plant.sensors
    ]
    signals += [
        Signal(
            id=d.id,
            source="sensor",
            owner_id=d.target or d.id,
            direction="feedback",
            data_type="bool",
            description=f"{d.info.description} (contacto {d.contact_type})",
        )
        for d in plant.digital_sensors
    ]
    return signals


def blocking_issues(report: ValidationReport) -> list[Issue]:
    """Errores que impiden incluso guardar un borrador."""
    return [i for i in report.issues if i.severity == "error" and i.code not in DRAFT_ALLOWED_CODES]


__all__ = [
    "plant_signals",
    "PORTS",
    "PORT_REF_PATTERN",
    "Connection",
    "Issue",
    "Plant",
    "ValidationReport",
    "blocking_issues",
    "validate_plant",
]
