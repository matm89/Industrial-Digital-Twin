"""Motor de simulación discreto (hito 1: depósitos de agua y gas, válvulas y sensores).

Núcleo síncrono y sin dependencias de API, protocolos ni asyncio. El PLC conserva el control
y los enclavamientos: el motor solo propaga la física y expone señales.

Orden de cálculo de cada subpaso (fijo, para reproducibilidad):
  1. Actuadores: cada válvula avanza su posición hacia la orden (o al fallo seguro).
  2. Presiones de todos los depósitos con el estado del inicio del subpaso (estilo Jacobi:
     ninguna válvula ve el resultado de otra dentro del mismo subpaso).
  3. Transferencia de cada válvula, limitada por la equalización de presiones y por lo que
     el depósito de origen contiene.
  4. Integración de volúmenes (agua; el exceso rebosa) y moles (gas) y alivio ideal del gas.
Después del último subpaso: protecciones, valores de proceso, sensores analógicos y digitales.

Hipótesis (documentadas en docs/15): depósitos de agua abiertos a la atmósfera con las bases
a la misma cota; gas ideal isotermo; alivio ideal (sujeta la presión a su tarado, capacidad
ilimitada); la atmósfera solo recibe (no entra aire ni agua por una salida abierta).
"""

import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from app.domain.components import Component, Compressor, GasTank, Motor, Valve, WaterTank
from app.domain.digital import DigitalReading
from app.domain.digital_bank import DigitalBank
from app.domain.flows import (
    ATMOSPHERIC_PRESSURE_PA,
    WATER_DENSITY,
    Characteristic,
    G,
    gas_valve_mass_flow_kg_s,
    linear_characteristic,
    water_bottom_pressure_pa,
    water_valve_flow_m3_s,
)
from app.domain.fluids import R_J_PER_MOL_K, Fluid, ideal_gas_moles, ideal_gas_pressure_pa
from app.domain.machines import (
    RUN_FEEDBACK_THRESHOLD,
    CompressorSafety,
    CompressorSafetyState,
    MotorProtectionState,
    advance_motor,
    advance_speed,
    compressor_mass_flow,
    step_compressor_safety,
    step_motor_protection,
)
from app.domain.measurement import MeasurementBank
from app.domain.plant import Plant
from app.domain.protections import (
    advance_valve_position,
    evaluate_gas_tank,
    evaluate_water_tank,
    fail_safe_target,
    valve_feedback,
)
from app.domain.sensors import SensorReading
from app.sim.topology import ModelError, Topology, ValveLink, build_topology

Status = Literal["unloaded", "idle", "running", "paused", "faulted"]
SignalValue = bool | float | None
Inputs = Mapping[str, bool | float]


class SimulationError(Exception):
    """Error numérico o de uso del motor."""


@dataclass(frozen=True)
class EngineConfig:
    seed: int = 0
    max_dt_s: float = 1.0
    max_substep_s: float = 0.05
    ambient_pressure_pa: float = ATMOSPHERIC_PRESSURE_PA

    def __post_init__(self) -> None:
        for name, v in (
            ("max_dt_s", self.max_dt_s),
            ("max_substep_s", self.max_substep_s),
            ("ambient_pressure_pa", self.ambient_pressure_pa),
        ):
            if not math.isfinite(v) or v <= 0:
                raise ValueError(f"{name} debe ser finito y > 0")


@dataclass(frozen=True)
class SimEvent:
    code: str  # overflow | relief_open | supply_lost | motor_trip | compressor_*
    component_id: str
    message: str


@dataclass(frozen=True)
class StepMetrics:
    compute_time_s: float
    substeps: int
    realtime_factor: float  # tiempo simulado / tiempo de cálculo


@dataclass(frozen=True)
class StepResult:
    time_s: float
    signals: dict[str, SignalValue]  # todas las señales feedback hacia el PLC
    analog: dict[str, SensorReading]
    digital: dict[str, DigitalReading]
    process: dict[str, dict[str, float]]  # valores reales {objetivo: {variable: valor}}
    events: list[SimEvent]
    metrics: StepMetrics

    @property
    def line_faults(self) -> dict[str, str]:
        """Medidas analógicas malas por la línea (rotura/cortocircuito), para el mapping."""
        return {
            sid: r.line_state
            for sid, r in self.analog.items()
            if r.quality == "bad" and r.line_state != "ok"
        }


class SimSnapshot(BaseModel):
    """Estado dinámico serializable (``get_state``)."""

    status: Status
    time_s: float
    water_volume_m3: dict[str, float]
    gas_moles: dict[str, float]
    valve_position: dict[str, float]
    commands: dict[str, bool | float]
    overflow_m3: dict[str, float]
    vented_kg: dict[str, float]
    released_to_atmosphere: dict[str, float]
    speed: dict[str, float] = {}  # motores y compresores, fracción de la nominal
    trip_reason: dict[str, str | None] = {}  # compresores: disparo de seguridad enclavado
    alarms: dict[str, list[str]] = {}  # compresores: alarmas menores enclavadas


@dataclass
class _State:
    time_s: float = 0.0
    water_m3: dict[str, float] = field(default_factory=dict)
    gas_mol: dict[str, float] = field(default_factory=dict)
    position: dict[str, float] = field(default_factory=dict)
    commands: dict[str, bool | float] = field(default_factory=dict)
    overflow_m3: dict[str, float] = field(default_factory=dict)
    vented_kg: dict[str, float] = field(default_factory=dict)
    released: dict[str, float] = field(default_factory=dict)  # m³ (agua) o kg (gas) a atmósfera
    speed: dict[str, float] = field(default_factory=dict)
    safety: dict[str, CompressorSafetyState] = field(default_factory=dict)
    motor_safety: dict[str, MotorProtectionState] = field(default_factory=dict)
    power_lock: set[str] = field(default_factory=set)  # máquinas que perdieron alimentación


class SimulationEngine:
    def __init__(
        self,
        config: EngineConfig | None = None,
        characteristic: Characteristic = linear_characteristic,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.config = config or EngineConfig()
        self._characteristic = characteristic
        self._clock = clock
        self._status: Status = "unloaded"
        self._supply_ok = True

    # ------------------------------------------------------------------ ciclo de vida
    @property
    def status(self) -> Status:
        return self._status

    def load_model(self, plant: Plant) -> None:
        """Carga y valida el modelo. Lanza ``ModelError`` si no se puede simular."""
        topology = build_topology(plant)
        self._plant = plant.model_copy(deep=True)
        self._topology: Topology = topology
        self._components: dict[str, Component] = {c.id: c for c in self._plant.components}
        self._valves = [c for c in self._plant.components if isinstance(c, Valve)]
        self._water = [c for c in self._plant.components if isinstance(c, WaterTank)]
        self._gas = [c for c in self._plant.components if isinstance(c, GasTank)]
        self._motors = [c for c in self._plant.components if isinstance(c, Motor)]
        self._compressors = [c for c in self._plant.components if isinstance(c, Compressor)]
        self._tank_valves: dict[str, int] = {}  # elementos en línea conectados a cada depósito
        for link in [*topology.links.values(), *topology.compressors.values()]:
            for tank_id in (link.upstream, link.downstream):
                if tank_id is not None:
                    self._tank_valves[tank_id] = self._tank_valves.get(tank_id, 0) + 1
        self._command_ids: dict[str, str] = {}  # id de señal → tipo "bool" | "real"
        for c in [*self._valves, *self._motors, *self._compressors]:
            for spec in c.signal_specs():
                if spec.direction == "command":
                    self._command_ids[f"{c.id}.{spec.suffix}"] = spec.data_type
        self._operator_ids = {s.id for s in self._plant.digital_sensors if s.is_operator}
        self._reset_models()
        self._status = "idle"

    def _reset_models(self) -> None:
        self._analog_bank = MeasurementBank(self._plant.sensors, seed=self.config.seed)
        self._digital_bank = DigitalBank(self._plant.digital_sensors)
        st = _State()
        for w in self._water:
            st.water_m3[w.id] = w.cross_section_area_m2 * w.initial_level_m
            st.overflow_m3[w.id] = 0.0
        for g in self._gas:
            st.gas_mol[g.id] = ideal_gas_moles(g.initial_pressure_pa, g.volume_m3, g.temperature_k)
            st.vented_kg[g.id] = 0.0
        for v in self._valves:
            st.position[v.id] = v.initial_position
            st.released[v.id] = 0.0
            if v.actuation == "on_off":
                st.commands[f"{v.id}.open_cmd"] = v.initial_position > 0.0
            else:
                st.commands[f"{v.id}.position_sp"] = v.initial_position
        for machine in [*self._motors, *self._compressors]:
            st.speed[machine.id] = 0.0
            for spec in machine.signal_specs():
                if spec.direction == "command":
                    st.commands[f"{machine.id}.{spec.suffix}"] = (
                        False if spec.data_type == "bool" else 0.0
                    )
        for c in self._compressors:
            st.safety[c.id] = CompressorSafetyState()
        for m in self._motors:
            st.motor_safety[m.id] = MotorProtectionState()
        self._state = st
        self._last_flow = {v.id: 0.0 for v in [*self._valves, *self._compressors]}
        self._safety_out: dict[str, CompressorSafety] = {}
        self._supply_ok = True

    def _require_loaded(self) -> None:
        if self._status == "unloaded":
            raise SimulationError("No hay modelo cargado")

    def start(self) -> None:
        self._require_loaded()
        if self._status != "idle":
            raise SimulationError(f"No se puede iniciar desde el estado {self._status}")
        self._status = "running"

    def pause(self) -> None:
        if self._status != "running":
            raise SimulationError(f"No se puede pausar desde el estado {self._status}")
        self._status = "paused"

    def resume(self) -> None:
        if self._status != "paused":
            raise SimulationError(f"No se puede reanudar desde el estado {self._status}")
        self._status = "running"

    def reset(self) -> None:
        """Vuelve al estado inicial del modelo (también tras un fallo numérico)."""
        self._require_loaded()
        self._reset_models()
        self._status = "idle"

    # ------------------------------------------------------------------ acceso y diagnóstico
    @property
    def measurements(self) -> MeasurementBank:
        """Banco de sensores analógicos (forzados, curvas y fallos en caliente)."""
        self._require_loaded()
        return self._analog_bank

    @property
    def digital(self) -> DigitalBank:
        """Banco de sensores digitales (forzados, fallos de línea, pulsadores)."""
        self._require_loaded()
        return self._digital_bank

    def clear_forcings(self) -> None:
        """Quita los forzados y fallos puestos en caliente: vuelve a lo guardado en la planta."""
        self._require_loaded()
        for sensor in self._plant.sensors:
            self._analog_bank.restore(sensor)
        for dsensor in self._plant.digital_sensors:
            self._digital_bank.restore(dsensor)

    @property
    def loaded_plant(self) -> Plant:
        """La planta cargada (no se modifica; los forzados en caliente no la tocan)."""
        self._require_loaded()
        return self._plant

    def set_actuator_supply(self, ok: bool) -> None:
        """Pérdida/recuperación de energía o aire de los actuadores.

        Las válvulas van a su posición de fallo seguro (con su tiempo de carrera). Motores y
        compresores paran **de golpe** (sin rampa, sea cual sea su ``stop_mode``) y, al volver
        la alimentación, no rearrancan solos: hay que soltar y volver a dar la marcha.
        """
        self._require_loaded()
        self._supply_ok = ok

    def get_state(self) -> SimSnapshot:
        self._require_loaded()
        st = self._state
        return SimSnapshot(
            status=self._status,
            time_s=st.time_s,
            water_volume_m3=dict(st.water_m3),
            gas_moles=dict(st.gas_mol),
            valve_position=dict(st.position),
            commands=dict(st.commands),
            overflow_m3=dict(st.overflow_m3),
            vented_kg=dict(st.vented_kg),
            released_to_atmosphere=dict(st.released),
            speed=dict(st.speed),
            trip_reason={
                **{k: v.tripped for k, v in st.safety.items()},
                **{k: "overpressure" if v.tripped else None for k, v in st.motor_safety.items()},
            },
            alarms={
                k: [
                    name
                    for name, active in (
                        ("discharge_high", v.alarm_discharge),
                        ("suction_low", v.alarm_suction),
                    )
                    if active
                ]
                for k, v in st.safety.items()
            },
        )

    # ------------------------------------------------------------------ física
    def _water_level(self, tank: WaterTank) -> float:
        return self._state.water_m3[tank.id] / tank.cross_section_area_m2

    def _gas_pressure(self, tank: GasTank) -> float:
        return ideal_gas_pressure_pa(
            self._state.gas_mol[tank.id], tank.volume_m3, tank.temperature_k
        )

    def _tank_pressure(self, tank_id: str) -> float:
        comp = self._components[tank_id]
        if isinstance(comp, WaterTank):
            return water_bottom_pressure_pa(
                self._water_level(comp), self.config.ambient_pressure_pa
            )
        assert isinstance(comp, GasTank)
        return self._gas_pressure(comp)

    def _command_target(self, valve: Valve) -> float:
        current = self._state.position[valve.id]
        if not self._supply_ok:
            safe = fail_safe_target(valve)
            return current if safe is None else safe
        if valve.actuation == "on_off":
            return valve.max_position if self._state.commands[f"{valve.id}.open_cmd"] else 0.0
        return float(self._state.commands[f"{valve.id}.position_sp"])

    def _water_transfer(
        self, link: ValveLink, valve: Valve, dt: float
    ) -> tuple[str | None, str | None, float]:
        """(origen, destino, volumen ≥ 0 m³) movido por la válvula en este subpaso."""
        assert link.upstream is not None
        up = self._components[link.upstream]
        assert isinstance(up, WaterTank)
        down = self._components.get(link.downstream) if link.downstream else None
        p_up = self._tank_pressure(up.id)
        p_dn = self.config.ambient_pressure_pa if down is None else self._tank_pressure(down.id)
        opening = self._characteristic(self._state.position[valve.id])
        q = water_valve_flow_m3_s(valve.kv_max_m3h, opening, p_up - p_dn)
        if down is None:
            q = max(0.0, q)  # la atmósfera solo recibe
        volume = abs(q) * dt
        src, dst = (up, down) if q >= 0 else (down, up)
        if src is None or volume == 0.0:
            return None, None, 0.0
        assert isinstance(src, WaterTank)
        if isinstance(dst, WaterTank):  # no cruzar el equilibrio de niveles
            h_src, h_dst = self._water_level(src), self._water_level(dst)
            inv = 1.0 / src.cross_section_area_m2 + 1.0 / dst.cross_section_area_m2
            share = self._tank_valves[src.id] + self._tank_valves[dst.id] - 1
            volume = min(volume, max(0.0, (h_src - h_dst) / inv / share))
        volume = min(volume, self._state.water_m3[src.id])
        return src.id, (dst.id if dst is not None else None), volume

    def _gas_transfer(
        self, link: ValveLink, valve: Valve, dt: float
    ) -> tuple[str | None, str | None, float]:
        """(origen, destino, moles ≥ 0) movidos por la válvula en este subpaso."""
        assert link.upstream is not None
        up = self._components[link.upstream]
        assert isinstance(up, GasTank)
        down = self._components.get(link.downstream) if link.downstream else None
        assert down is None or isinstance(down, GasTank)
        p_up = self._gas_pressure(up)
        p_dn = self.config.ambient_pressure_pa if down is None else self._gas_pressure(down)
        if down is None and p_up <= p_dn:
            return None, None, 0.0  # la atmósfera solo recibe
        src, dst = (up, down) if p_up >= p_dn else (down, up)
        assert src is not None
        p_hi, p_lo = max(p_up, p_dn), min(p_up, p_dn)
        opening = self._characteristic(self._state.position[valve.id])
        mass = gas_valve_mass_flow_kg_s(
            src.gas, valve.kv_max_m3h, opening, p_hi, p_lo, src.temperature_k
        )
        moles = mass * dt / src.gas.molar_mass_kg_per_mol
        stiffness = R_J_PER_MOL_K * src.temperature_k / src.volume_m3  # dp por mol del origen
        if dst is not None:
            stiffness += R_J_PER_MOL_K * dst.temperature_k / dst.volume_m3
        share = self._tank_valves[src.id] + (self._tank_valves[dst.id] - 1 if dst else 0)
        moles = min(moles, (p_hi - p_lo) / stiffness / share)  # no cruzar el equilibrio
        moles = min(moles, self._state.gas_mol[src.id])
        return src.id, (dst.id if dst is not None else None), moles

    def _compressor_transfer(
        self, link: ValveLink, comp: Compressor, dt: float
    ) -> tuple[str | None, str | None, float]:
        """(aspiración, descarga, moles ≥ 0) bombeados por el compresor en este subpaso."""
        assert link.downstream is not None
        mass = compressor_mass_flow(
            comp,
            self._state.speed[comp.id],
            self._compressor_suction_pa(link),
            self._tank_pressure(link.downstream),
        )
        moles = mass * dt / comp.gas.molar_mass_kg_per_mol
        if link.upstream is None:  # aspira de la atmósfera: fuente ilimitada
            return None, link.downstream, moles
        suction = self._components[link.upstream]
        assert isinstance(suction, GasTank)
        return suction.id, link.downstream, min(moles, self._state.gas_mol[suction.id])

    def _compressor_discharge_pa(self, link: ValveLink) -> float | None:
        """Presión de descarga; None si el compresor está suelto (sin conexiones)."""
        return None if link.downstream is None else self._tank_pressure(link.downstream)

    def _compressor_suction_pa(self, link: ValveLink) -> float:
        if link.upstream is None:
            return self.config.ambient_pressure_pa
        return self._tank_pressure(link.upstream)

    def _machine_power_lost(
        self, machine_id: str, run_cmd: bool, events: dict[tuple[str, str], SimEvent]
    ) -> bool:
        """True si la máquina no tiene alimentación o espera a que se suelte la marcha."""
        lock = self._state.power_lock
        if not self._supply_ok:
            lock.add(machine_id)
            events.setdefault(
                ("supply_lost", machine_id),
                SimEvent(
                    "supply_lost", machine_id, f"{machine_id} para sin rampa por falta de energía"
                ),
            )
            return True
        if machine_id in lock and not run_cmd:
            lock.discard(machine_id)
        return machine_id in lock

    def _watched_pressure(self, motor: Motor) -> float | None:
        cfg = motor.overpressure_protection
        if cfg is None:
            return None
        if cfg.watch in self._topology.compressors:
            link = self._topology.compressors[cfg.watch]
            if link.isolated:
                return None  # compresor suelto: no hay presión que vigilar
            if cfg.port == "suction":
                return self._compressor_suction_pa(link)
            assert link.downstream is not None
            return self._tank_pressure(link.downstream)
        return self._tank_pressure(cfg.watch)

    def _advance_machines(self, dt: float, events: dict[tuple[str, str], SimEvent]) -> None:
        """Rampas de motores y compresores y seguridad autónoma del compresor."""
        st = self._state
        for motor in self._motors:
            run_cmd = bool(st.commands[f"{motor.id}.run_cmd"])
            enabled, new_motor_state = step_motor_protection(
                motor,
                st.motor_safety[motor.id],
                run_cmd=run_cmd,
                reset_cmd=bool(st.commands.get(f"{motor.id}.reset_cmd", False)),
                speed=st.speed[motor.id],
                pressure_pa=self._watched_pressure(motor),
            )
            if not st.motor_safety[motor.id].tripped and new_motor_state.tripped:
                events.setdefault(
                    ("motor_trip", motor.id),
                    SimEvent("motor_trip", motor.id, f"{motor.id} para por sobrepresión"),
                )
            st.motor_safety[motor.id] = new_motor_state
            sp = st.commands.get(f"{motor.id}.speed_sp")
            if self._machine_power_lost(motor.id, run_cmd, events):
                st.speed[motor.id] = 0.0
                continue
            st.speed[motor.id] = advance_motor(
                motor, st.speed[motor.id], enabled, None if sp is None else float(sp), dt
            ).speed
        for comp in self._compressors:
            link = self._topology.compressors[comp.id]
            safety, new_state = step_compressor_safety(
                comp,
                st.safety[comp.id],
                run_cmd=bool(st.commands[f"{comp.id}.run_cmd"]),
                rearm_cmd=bool(st.commands.get(f"{comp.id}.rearm_cmd", False)),
                reset_cmd=bool(st.commands[f"{comp.id}.reset_cmd"]),
                speed=st.speed[comp.id],
                suction_pa=None if link.isolated else self._compressor_suction_pa(link),
                discharge_pa=self._compressor_discharge_pa(link),
            )
            before = st.safety[comp.id]
            if before.tripped is None and new_state.tripped is not None:
                events.setdefault(
                    ("compressor_trip", comp.id),
                    SimEvent(
                        "compressor_trip",
                        comp.id,
                        f"{comp.id} dispara por seguridad ({new_state.tripped})",
                    ),
                )
            if before.tripped is not None and new_state.tripped is None:
                events.setdefault(
                    ("compressor_rearmed", comp.id),
                    SimEvent("compressor_rearmed", comp.id, f"{comp.id} rearmado"),
                )
            if (new_state.alarm_discharge and not before.alarm_discharge) or (
                new_state.alarm_suction and not before.alarm_suction
            ):
                events.setdefault(
                    ("compressor_alarm", comp.id),
                    SimEvent("compressor_alarm", comp.id, f"{comp.id}: alarma menor"),
                )
            st.safety[comp.id] = new_state
            self._safety_out[comp.id] = safety
            if self._machine_power_lost(comp.id, bool(st.commands[f"{comp.id}.run_cmd"]), events):
                st.speed[comp.id] = 0.0
                continue
            st.speed[comp.id] = advance_speed(
                comp.accel_time_s,
                comp.decel_time_s,
                st.speed[comp.id],
                1.0 if safety.run_enabled else 0.0,
                dt,
                immediate_stop=comp.stop_mode == "immediate",
            )

    def _limit_by_availability(
        self, transfers: list[tuple[ValveLink, str | None, str | None, float]]
    ) -> list[tuple[ValveLink, str | None, str | None, float]]:
        """Si varias válvulas vacían el mismo depósito, reparte lo que contiene (proporcional)."""
        drawn: dict[str, float] = {}
        for _, src, _, amount in transfers:
            if src is not None:
                drawn[src] = drawn.get(src, 0.0) + amount
        scale: dict[str, float] = {}
        for src, total in drawn.items():
            held = (
                self._state.water_m3[src]
                if src in self._state.water_m3
                else self._state.gas_mol[src]
            )
            scale[src] = min(1.0, held / total) if total > 0 else 1.0
        return [
            (link, src, dst, amount * (scale[src] if src is not None else 1.0))
            for link, src, dst, amount in transfers
        ]

    def _substep(self, dt: float, events: dict[tuple[str, str], SimEvent]) -> None:
        st = self._state
        for valve in self._valves:  # 1. actuadores
            if not self._supply_ok:
                events.setdefault(
                    ("supply_lost", valve.id),
                    SimEvent("supply_lost", valve.id, f"{valve.id} en posición de fallo seguro"),
                )
            st.position[valve.id] = advance_valve_position(
                st.position[valve.id], self._command_target(valve), dt, valve
            )
        self._advance_machines(dt, events)
        # 2-3. transferencias con el estado del inicio del subpaso
        transfers: list[tuple[ValveLink, str | None, str | None, float]] = []
        for valve in self._valves:
            link = self._topology.links[valve.id]
            if link.isolated:  # válvula suelta: se mueve, pero no hay fluido que pasar
                continue
            assert link.upstream is not None
            if isinstance(self._components[link.upstream], WaterTank):
                src, dst, amount = self._water_transfer(link, valve, dt)
            else:
                src, dst, amount = self._gas_transfer(link, valve, dt)
            transfers.append((link, src, dst, amount))
        for comp in self._compressors:
            link = self._topology.compressors[comp.id]
            if link.isolated:  # compresor suelto: gira, pero no bombea a ningún depósito
                continue
            src, dst, amount = self._compressor_transfer(link, comp, dt)
            transfers.append((link, src, dst, amount))
        transfers = self._limit_by_availability(transfers)
        # 4. integración
        for link, src, dst, amount in transfers:
            self._last_flow[link.valve_id] = 0.0
            if src is None and dst is not None and amount > 0.0:
                # compresor de aire aspirando de la atmósfera
                comp_air = self._components[link.valve_id]
                assert isinstance(comp_air, Compressor)
                st.gas_mol[dst] += amount
                self._last_flow[link.valve_id] = amount * comp_air.gas.molar_mass_kg_per_mol / dt
                continue
            if src is None or amount == 0.0:
                continue
            sign = 1.0 if src == link.upstream else -1.0
            if src in st.water_m3:
                self._last_flow[link.valve_id] = sign * amount / dt  # m³/s
            else:
                molar = self._components[src]
                assert isinstance(molar, GasTank)
                self._last_flow[link.valve_id] = (
                    sign * amount * molar.gas.molar_mass_kg_per_mol / dt
                )  # kg/s
            if src in st.water_m3:
                st.water_m3[src] -= amount
                if dst is None:
                    st.released[link.valve_id] += amount
                else:
                    st.water_m3[dst] += amount
            else:
                source_tank = self._components[src]
                assert isinstance(source_tank, GasTank)
                st.gas_mol[src] -= amount
                if dst is None:
                    st.released[link.valve_id] += amount * source_tank.gas.molar_mass_kg_per_mol
                else:
                    st.gas_mol[dst] += amount
        for w in self._water:
            vmax = w.cross_section_area_m2 * w.height_m
            if st.water_m3[w.id] > vmax:
                excess = st.water_m3[w.id] - vmax
                st.overflow_m3[w.id] += excess
                st.water_m3[w.id] = vmax
                events.setdefault(("overflow", w.id), SimEvent("overflow", w.id, f"{w.id} rebosa"))
            st.water_m3[w.id] = max(0.0, st.water_m3[w.id])
        for g in self._gas:
            if self._gas_pressure(g) > g.relief_set_pa:
                target = ideal_gas_moles(g.relief_set_pa, g.volume_m3, g.temperature_k)
                st.vented_kg[g.id] += (st.gas_mol[g.id] - target) * g.gas.molar_mass_kg_per_mol
                st.gas_mol[g.id] = target
                events.setdefault(
                    ("relief_open", g.id),
                    SimEvent("relief_open", g.id, f"{g.id} descarga por la válvula de alivio"),
                )
        self._check_finite()

    def _check_finite(self) -> None:
        st = self._state
        for mapping in (st.water_m3, st.gas_mol, st.position, st.speed):
            for key, value in mapping.items():
                if not math.isfinite(value):
                    self._status = "faulted"
                    raise SimulationError(f"Valor no finito en {key}")

    # ------------------------------------------------------------------ valores de proceso
    def _process_values(self) -> dict[str, dict[str, float]]:
        process: dict[str, dict[str, float]] = {}
        for w in self._water:
            level = self._water_level(w)
            process[w.id] = {"level": level, "pressure": WATER_DENSITY * G * level}
        for g in self._gas:
            process[g.id] = {"pressure": self._gas_pressure(g), "temperature": g.temperature_k}
        for valve in self._valves:
            link = self._topology.links[valve.id]
            p_dn = (
                self.config.ambient_pressure_pa
                if link.downstream is None
                else self._tank_pressure(link.downstream)
            )
            # suelta: atmósfera a ambos lados
            p_up = p_dn if link.upstream is None else self._tank_pressure(link.upstream)
            flow_key = "flow" if link.fluid is Fluid.WATER else "mass_flow"
            flow = self._last_flow[valve.id]
            process[valve.id] = {
                "position": self._state.position[valve.id],
                "differential_pressure": p_up - p_dn,
                flow_key: flow,
            }
        for machine in self._motors:
            process[machine.id] = {"speed_fraction": self._state.speed[machine.id]}
        for comp in self._compressors:
            clink = self._topology.compressors[comp.id]
            discharge = self._compressor_discharge_pa(clink)
            process[comp.id] = {
                "speed_fraction": self._state.speed[comp.id],
                "suction_pressure": self._compressor_suction_pa(clink),
                # suelto: descarga libre a la atmósfera
                "discharge_pressure": self.config.ambient_pressure_pa
                if discharge is None
                else discharge,
            }
        for conn_id, element_id in self._topology.connection_element.items():
            link = self._topology.links.get(element_id) or self._topology.compressors[element_id]
            flow_key = "flow" if link.fluid is Fluid.WATER else "mass_flow"
            process[conn_id] = {flow_key: self._last_flow[element_id]}
        return process

    def _switch_signals(self) -> dict[str, SignalValue]:
        signals: dict[str, SignalValue] = {}
        for w in self._water:
            sw = evaluate_water_tank(w, self._water_level(w))
            signals.update(
                {
                    f"{w.id}.lsll": sw.lsll,
                    f"{w.id}.lsl": sw.lsl,
                    f"{w.id}.lsh": sw.lsh,
                    f"{w.id}.lshh": sw.lshh,
                }
            )
        for g in self._gas:
            pr = evaluate_gas_tank(g, self._gas_pressure(g))
            signals.update({f"{g.id}.psl": pr.psl, f"{g.id}.psh": pr.psh})
        for v in self._valves:
            fb = valve_feedback(self._state.position[v.id])
            signals.update({f"{v.id}.zso": fb.zso, f"{v.id}.zsc": fb.zsc})
        for m in self._motors:
            signals.update(
                {
                    f"{m.id}.run_fb": self._state.speed[m.id] >= RUN_FEEDBACK_THRESHOLD,
                    f"{m.id}.fault": self._state.motor_safety[m.id].tripped,
                }
            )
        for c in self._compressors:
            out = self._safety_out.get(c.id)
            signals.update(
                {
                    f"{c.id}.run_fb": self._state.speed[c.id] >= RUN_FEEDBACK_THRESHOLD,
                    f"{c.id}.fault": out.fault if out else False,
                    f"{c.id}.alarm": out.alarm if out else False,
                }
            )
        return signals

    # ------------------------------------------------------------------ paso
    def validate_inputs(self, inputs: Inputs) -> tuple[dict[str, bool | float], dict[str, bool]]:
        """Valida entradas sin aplicarlas: (órdenes, elementos de operador)."""
        self._require_loaded()
        staged: dict[str, bool | float] = {}
        operator: dict[str, bool] = {}
        for key, value in inputs.items():
            if key in self._operator_ids:
                if not isinstance(value, bool):
                    raise SimulationError(f"{key} debe ser booleano")
                operator[key] = value
            elif key in self._command_ids:
                if self._command_ids[key] == "bool":
                    if not isinstance(value, bool):
                        raise SimulationError(f"{key} debe ser booleano")
                else:
                    if isinstance(value, bool) or not math.isfinite(value):
                        raise SimulationError(f"{key} debe ser un número finito")
                staged[key] = value
            else:
                raise SimulationError(f"Entrada desconocida: {key}")
        return staged, operator

    def _apply_inputs(self, inputs: Inputs) -> None:
        staged, operator = self.validate_inputs(inputs)
        self._state.commands.update(staged)
        for key, pressed in operator.items():
            self._digital_bank.set_input(key, pressed)

    def step(self, dt_s: float, inputs: Inputs | None = None) -> StepResult:
        self._require_loaded()
        if self._status != "running":
            raise SimulationError(f"El motor no está en marcha (estado: {self._status})")
        if not math.isfinite(dt_s) or dt_s <= 0 or dt_s > self.config.max_dt_s:
            raise SimulationError(f"dt_s debe estar en (0, {self.config.max_dt_s}]")
        self._apply_inputs(inputs or {})
        started = self._clock()
        substeps = math.ceil(dt_s / self.config.max_substep_s - 1e-12)
        sub_dt = dt_s / substeps
        events: dict[tuple[str, str], SimEvent] = {}
        for _ in range(substeps):
            self._substep(sub_dt, events)
        self._state.time_s += dt_s

        process = self._process_values()
        analog = self._analog_bank.step(process, dt_s)
        digital = self._digital_bank.step(process)
        signals = self._switch_signals()
        signals.update({sid: r.value for sid, r in analog.items()})
        signals.update({sid: r.value for sid, r in digital.items()})
        elapsed = max(self._clock() - started, 1e-12)
        return StepResult(
            time_s=self._state.time_s,
            signals=signals,
            analog=analog,
            digital=digital,
            process=process,
            events=list(events.values()),
            metrics=StepMetrics(elapsed, substeps, dt_s / elapsed),
        )


__all__ = [
    "EngineConfig",
    "ModelError",
    "SimEvent",
    "SimSnapshot",
    "SimulationEngine",
    "SimulationError",
    "StepMetrics",
    "StepResult",
]
