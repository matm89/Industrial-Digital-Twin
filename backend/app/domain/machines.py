"""Física simple de máquinas rotativas: motor y compresor (funciones puras).

Seguridad propia del compresor (autónoma): disparo por descarga alta o aspiración baja,
enclavado hasta un **rearme** (orden aparte de la marcha) con la condición ya despejada, y
alarmas menores enclavadas hasta un **reset** (que no rearma el disparo). El rearme es opcional
(`has_rearm`): sin él, el reset también rearma el disparo. Solo se para al alcanzar el umbral de
disparo; las alarmas menores nunca paran la máquina. Tras rearmar hay
que soltar y volver a dar la marcha: no hay rearranque automático. La lógica de marcha, las
secuencias y el resto de enclavamientos de proceso siguen en el PLC. Velocidad como fracción
de la nominal.
"""

import math
from dataclasses import dataclass
from typing import Literal

from app.domain.components import Compressor, Motor

RUN_FEEDBACK_THRESHOLD = 0.05  # fracción de velocidad a partir de la cual hay realimentación

TripReason = Literal["high_discharge", "low_suction"]


@dataclass(frozen=True)
class MotorStatus:
    speed: float  # fracción de la nominal, 0..1
    run_fb: bool


def _finite(**values: float) -> None:
    for name, v in values.items():
        if not math.isfinite(v):
            raise ValueError(f"{name} no es finito")


def motor_target_speed(motor: Motor, run: bool, speed_sp: float | None = None) -> float:
    """Velocidad objetivo: 0 sin marcha; 1 a velocidad fija; consigna acotada con variador."""
    if not run:
        return 0.0
    if not motor.variable_speed:
        return 1.0
    sp = 1.0 if speed_sp is None else speed_sp
    _finite(speed_sp=sp)
    return min(1.0, max(motor.min_speed_fraction, sp))


def advance_speed(
    accel_time_s: float,
    decel_time_s: float,
    speed: float,
    target: float,
    dt_s: float,
    *,
    immediate_stop: bool = False,
) -> float:
    """Rampa lineal hacia el objetivo (sube a 1/accel por s, baja a 1/decel por s).

    Con ``immediate_stop`` una parada (objetivo 0) es de golpe; reducir la consigna sin
    parar sigue siendo por rampa.
    """
    _finite(speed=speed, target=target, dt_s=dt_s)
    if dt_s <= 0:
        raise ValueError("dt_s debe ser > 0")
    if target >= speed:
        return min(target, speed + dt_s / accel_time_s)
    if immediate_stop and target <= 0.0:
        return 0.0
    return max(target, speed - dt_s / decel_time_s)


def advance_motor(
    motor: Motor, speed: float, run: bool, speed_sp: float | None, dt_s: float
) -> MotorStatus:
    new = advance_speed(
        motor.accel_time_s,
        motor.decel_time_s,
        speed,
        motor_target_speed(motor, run, speed_sp),
        dt_s,
        immediate_stop=motor.stop_mode == "immediate",
    )
    return MotorStatus(speed=new, run_fb=new >= RUN_FEEDBACK_THRESHOLD)


@dataclass(frozen=True)
class MotorProtectionState:
    tripped: bool = False
    lockout: bool = False  # tras un disparo hay que soltar la marcha antes de volver a arrancar
    reset_prev: bool = False


def step_motor_protection(
    motor: Motor,
    state: MotorProtectionState,
    *,
    run_cmd: bool,
    reset_cmd: bool,
    speed: float,
    pressure_pa: float | None,
) -> tuple[bool, MotorProtectionState]:
    """Un paso de la protección por sobrepresión. Devuelve (marcha efectiva, nuevo estado).

    Sin ``overpressure_protection`` no hay disparo. Se evalúa con la máquina pedida o girando;
    el disparo se enclava hasta flanco de ``reset_cmd`` con la presión ya por debajo del umbral
    y hay que soltar la marcha antes de volver a arrancar.
    """
    _finite(speed=speed)
    cfg = motor.overpressure_protection
    reset_edge = reset_cmd and not state.reset_prev
    tripped, lockout = state.tripped, state.lockout
    if cfg is not None and pressure_pa is not None:
        _finite(pressure_pa=pressure_pa)
        over = pressure_pa >= cfg.trip_pressure_pa
        if not tripped and over and (run_cmd or speed > 0.0):
            tripped, lockout = True, True
        elif tripped and reset_edge and not over:
            tripped = False
    if not tripped and lockout and not run_cmd:
        lockout = False
    new = MotorProtectionState(tripped=tripped, lockout=lockout, reset_prev=reset_cmd)
    return run_cmd and not tripped and not lockout, new


def compressor_trip(comp: Compressor, suction_pa: float, discharge_pa: float) -> TripReason | None:
    """Motivo de disparo (descarga alta tiene prioridad) o None. Sin histéresis."""
    _finite(suction_pa=suction_pa, discharge_pa=discharge_pa)
    if discharge_pa >= comp.max_discharge_pressure_pa:
        return "high_discharge"
    if suction_pa < comp.min_suction_pressure_pa:
        return "low_suction"
    return None


@dataclass(frozen=True)
class CompressorSafetyState:
    tripped: TripReason | None = None  # disparo de seguridad enclavado
    lockout: bool = False  # exige soltar la marcha tras un disparo antes de volver a arrancar
    alarm_discharge: bool = False  # alarma menor enclavada: descarga alta
    alarm_suction: bool = False  # alarma menor enclavada: aspiración baja
    rearm_prev: bool = False
    reset_prev: bool = False


@dataclass(frozen=True)
class CompressorSafety:
    run_enabled: bool  # marcha efectiva (orden del PLC y sin disparo ni bloqueo)
    fault: bool  # disparo de seguridad enclavado
    trip_reason: TripReason | None
    alarm: bool  # alguna alarma menor enclavada
    alarm_discharge: bool
    alarm_suction: bool


def step_compressor_safety(
    comp: Compressor,
    state: CompressorSafetyState,
    *,
    run_cmd: bool,
    rearm_cmd: bool,
    reset_cmd: bool,
    speed: float,
    suction_pa: float | None,
    discharge_pa: float | None,
) -> tuple[CompressorSafety, CompressorSafetyState]:
    """Un paso de la seguridad del compresor. Función pura: el estado entra y sale explícito.

    El disparo se evalúa mientras la máquina está pedida o girando (``run_cmd`` o velocidad
    > 0); parado y sin orden no hay nada que proteger (los presostatos del depósito siguen
    informando al PLC). Un disparo se rearma solo con flanco de ``rearm_cmd`` y la condición
    despejada. Las alarmas menores se anotan siempre y se borran con flanco de ``reset_cmd``
    cuando su condición ya no se cumple.

    Con ``suction_pa`` y ``discharge_pa`` a ``None`` (compresor suelto, sin conexiones) no hay
    presiones que vigilar: no hay disparos ni alarmas de presión nuevos.
    """
    _finite(speed=speed)
    reset_edge = reset_cmd and not state.reset_prev
    # sin rearme propio, el reset hace de rearme (y rearm_cmd se ignora)
    rearm_edge = (rearm_cmd and not state.rearm_prev) if comp.has_rearm else reset_edge
    condition = (
        compressor_trip(comp, suction_pa, discharge_pa)
        if suction_pa is not None and discharge_pa is not None
        else None
    )

    tripped, lockout = state.tripped, state.lockout
    if tripped is None and condition is not None and (run_cmd or speed > 0.0):
        tripped, lockout = condition, True
    elif tripped is not None and rearm_edge and condition is None:
        tripped = None  # rearmado; sigue el bloqueo hasta soltar la marcha
    if tripped is None and lockout and not run_cmd:
        lockout = False

    high = comp.max_discharge_alarm_pa
    low = comp.min_suction_alarm_pa
    discharge_now = high is not None and discharge_pa is not None and discharge_pa >= high
    suction_now = low is not None and suction_pa is not None and suction_pa <= low
    alarm_discharge = state.alarm_discharge or discharge_now
    alarm_suction = state.alarm_suction or suction_now
    if reset_edge:
        alarm_discharge = alarm_discharge and discharge_now
        alarm_suction = alarm_suction and suction_now

    new_state = CompressorSafetyState(
        tripped=tripped,
        lockout=lockout,
        alarm_discharge=alarm_discharge,
        alarm_suction=alarm_suction,
        rearm_prev=rearm_cmd,
        reset_prev=reset_cmd,
    )
    safety = CompressorSafety(
        run_enabled=run_cmd and tripped is None and not lockout,
        fault=tripped is not None,
        trip_reason=tripped,
        alarm=alarm_discharge or alarm_suction,
        alarm_discharge=alarm_discharge,
        alarm_suction=alarm_suction,
    )
    return safety, new_state


def compressor_mass_flow(
    comp: Compressor, speed: float, suction_pa: float, discharge_pa: float
) -> float:
    """Caudal másico (kg/s): lineal en velocidad y decreciente con la relación de presión.

    flujo = nominal · velocidad · (1 − (r − 1)/(r_max − 1)), con r = P_desc / P_asp (r ≥ 1).
    """
    _finite(speed=speed, suction_pa=suction_pa, discharge_pa=discharge_pa)
    if speed <= 0 or suction_pa <= 0:
        return 0.0
    ratio = max(1.0, discharge_pa / suction_pa)
    if ratio >= comp.max_pressure_ratio:
        return 0.0
    derate = 1.0 - (ratio - 1.0) / (comp.max_pressure_ratio - 1.0)
    return comp.rated_mass_flow_kg_s * min(1.0, speed) * derate
