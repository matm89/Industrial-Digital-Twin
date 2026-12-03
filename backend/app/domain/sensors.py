"""Instrumentos de campo (ISA-5.1): transmisores analógicos vinculados a un componente.

Unidades SI internas; la conversión a unidades de ingeniería/PLC vive en el mapping.
El id hace de tag de instrumento (p. ej. "03-PT-101"); no es un tag del PLC.
La medida es una función pura: el ruido llega como muestra N(0,1) generada por el motor
con semilla fija, de modo que el resultado es reproducible.

Cadena de señal (en este orden):
  proceso → transmisor (filtro 1er orden, offset, ruido, saturación, congelado)
          → valor simulado (si mode="simulated", sustituye la salida del transmisor)
          → señal eléctrica (4-20 mA o 0-10 V, proporcional a la escala del sensor)
          → línea (rotura, cortocircuito, intermitente).

El fallo de línea depende del tipo de señal:
  4-20 mA: la rotura da 0 mA y el cortocircuito una corriente fuera de rango; el PLC lo
           detecta, así que la lectura queda sin valor y mala (el mapping escribe su valor
           de fallo).
  0-10 V:  rotura y cortocircuito dan 0 V; el PLC no lo distingue de un valor real, así que
           la lectura es **buena** con valor ``range_min`` (diagnóstico ``*_undetected``).
"""

import math
from dataclasses import dataclass
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.components import ID_PATTERN
from app.domain.curves import SimulatedCurve

SignalType = Literal["4-20mA", "0-10V"]
SIGNAL_SPAN: dict[str, tuple[float, float, str]] = {
    "4-20mA": (4.0, 20.0, "mA"),
    "0-10V": (0.0, 10.0, "V"),
}
OPEN_CIRCUIT_ELECTRICAL = 0.0  # mA o V: sin corriente / sin tensión
SHORT_CIRCUIT_MA = 24.0  # corriente limitada del lazo en cortocircuito (> 22,8 mA: desbordamiento)

SensorKind = Literal["LT", "PT", "TT", "FT", "MFT", "ZT", "PDT", "ST", "UT", "AI"]
TargetKind = Literal["water_tank", "gas_tank", "valve", "motor", "compressor", "connection"]


@dataclass(frozen=True)
class KindInfo:
    variable: str
    unit: str
    targets: frozenset[str]
    description: str
    fluids: frozenset[str] | None = None  # None = cualquier fluido
    # Escala inicial (SI) al crear una entrada analógica de planta; None = no admite ir sin target
    default_range: tuple[float, float] | None = None


KIND_INFO: dict[str, KindInfo] = {
    "LT": KindInfo(
        "level", "m", frozenset({"water_tank"}), "Transmisor de nivel", default_range=(0.0, 2.0)
    ),
    "PT": KindInfo(
        "pressure",
        "Pa",
        frozenset({"gas_tank", "water_tank", "compressor"}),
        "Transmisor de presión (gas: absoluta; agua: manométrica en el fondo; en un compresor, "
        "aspiración o descarga según `port`)",
        default_range=(0.0, 1_000_000.0),
    ),
    "TT": KindInfo(
        "temperature",
        "K",
        frozenset({"gas_tank"}),
        "Transmisor de temperatura",
        default_range=(273.15, 373.15),
    ),
    "FT": KindInfo(
        "flow",
        "m3/s",
        frozenset({"valve", "connection"}),
        "Transmisor de caudal volumétrico (líquidos)",
        frozenset({"water"}),
        default_range=(0.0, 0.01),
    ),
    "MFT": KindInfo(
        "mass_flow",
        "kg/s",
        frozenset({"valve", "connection"}),
        "Transmisor de caudal másico (gases: H2, aire)",
        frozenset({"h2", "air"}),
        default_range=(0.0, 0.1),
    ),
    "ZT": KindInfo(
        "position",
        "fraction",
        frozenset({"valve"}),
        "Posición de válvula (0..1)",
        default_range=(0.0, 1.0),
    ),
    "ST": KindInfo(
        "speed_fraction",
        "fraction",
        frozenset({"motor", "compressor"}),
        "Transmisor de velocidad (fracción de la nominal, 0..1)",
        default_range=(0.0, 1.0),
    ),
    "UT": KindInfo(
        "level",
        "m",
        frozenset({"water_tank"}),
        "Sensor de ultrasonidos: distancia del sensor a la superficie (mount_height_m − nivel)",
    ),
    "AI": KindInfo(
        "generic",
        "",
        frozenset({"water_tank", "gas_tank", "valve", "motor", "compressor", "connection"}),
        "Entrada analógica genérica: señal simulada/curva, o una variable de proceso con "
        "ganancia y desplazamiento (valor = gain·x + bias) en la unidad que defina el usuario",
        default_range=(0.0, 100.0),
    ),
    "PDT": KindInfo(
        "differential_pressure",
        "Pa",
        frozenset({"valve"}),
        "Presión diferencial a través de la válvula",
        default_range=(0.0, 100_000.0),
    ),
}


def plant_input(sensor_id: str, kind: str, name: str | None = None) -> "Sensor":
    """Entrada analógica de planta recién creada: escala inicial del tipo y valor simulado en su
    inicio de escala. Los parámetros se ajustan después."""
    info = KIND_INFO[kind]
    if info.default_range is None:
        raise ValueError(f"{kind} no puede ser una entrada de planta (necesita medir un equipo)")
    low, high = info.default_range
    return Sensor(
        id=sensor_id,
        name=name or sensor_id,
        kind=cast(SensorKind, kind),
        range_min=low,
        range_max=high,
        mode="simulated",
        simulated_value=low,
    )


class Sensor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1, max_length=80)
    kind: SensorKind
    target: str | None = Field(
        default=None,
        pattern=ID_PATTERN,
        description="Id del componente o conexión medida; sin target es una entrada analógica "
        "de planta con su propio valor de proceso simulado (mode simulated o curve)",
    )
    source_variable: str | None = Field(
        default=None, description="AI: variable de proceso del objetivo (p. ej. level, pressure)"
    )
    gain: float = Field(default=1.0, allow_inf_nan=False, description="AI: valor = gain·x + bias")
    bias: float = Field(default=0.0, allow_inf_nan=False, description="AI: valor = gain·x + bias")
    mount_height_m: float | None = Field(
        default=None, gt=0, allow_inf_nan=False, description="UT: altura del sensor sobre el fondo"
    )
    unit_label: str | None = Field(
        default=None, max_length=12, description="AI: unidad que muestra la interfaz (p. ej. mm)"
    )
    port: Literal["suction", "discharge"] | None = Field(
        default=None, description="Puerto medido de un compresor (obligatorio solo con él)"
    )
    signal: SignalType = Field(
        default="4-20mA", description="Señal eléctrica del transmisor: 4-20mA o 0-10V"
    )
    range_min: float = Field(allow_inf_nan=False, description="Inicio de escala (unidad SI)")
    range_max: float = Field(allow_inf_nan=False, description="Fin de escala (unidad SI)")
    offset: float = Field(default=0.0, allow_inf_nan=False, description="Error de cero (unidad SI)")
    noise_std: float = Field(default=0.0, ge=0, allow_inf_nan=False, description="σ del ruido")
    time_constant_s: float = Field(default=0.0, ge=0, allow_inf_nan=False, description="s")
    fault: Literal["none", "frozen"] = Field(
        default="none", description="Fallo del transmisor (no de la línea)"
    )
    mode: Literal["process", "simulated", "curve"] = Field(
        default="process",
        description="simulated: salida fija a simulated_value; curve: sigue la curva simulada",
    )
    curve: SimulatedCurve | None = Field(default=None, description="Curva simulada (modo curve)")
    simulated_value: float | None = Field(
        default=None, allow_inf_nan=False, description="Valor forzado (unidad SI)"
    )
    line_fault: Literal["none", "open_circuit", "short_circuit", "intermittent"] = Field(
        default="none", description="Fallo de la línea de señal entre transmisor y PLC"
    )
    intermittent_period_s: float = Field(default=10.0, gt=0, allow_inf_nan=False)
    intermittent_open_fraction: float = Field(default=0.2, ge=0, le=1, allow_inf_nan=False)

    @property
    def variable(self) -> str:
        if self.kind == "AI":
            return self.source_variable or "generic"
        return KIND_INFO[self.kind].variable

    @property
    def process_key(self) -> str:
        """Clave en los valores de proceso del objetivo (con puerto: p. ej. discharge_pressure)."""
        return self.variable if self.port is None else f"{self.port}_{self.variable}"

    @property
    def electrical_unit(self) -> str:
        return SIGNAL_SPAN[self.signal][2]

    def to_electrical(self, value: float) -> float:
        """Valor (SI, dentro de la escala) → mA o V de la señal."""
        low, high, _ = SIGNAL_SPAN[self.signal]
        fraction = (value - self.range_min) / (self.range_max - self.range_min)
        return low + (high - low) * fraction

    @property
    def unit(self) -> str:
        if self.kind == "AI":
            return self.unit_label or "-"
        return KIND_INFO[self.kind].unit

    def transform(self, value: float) -> float:
        """De la variable de proceso a la magnitud que mide el instrumento."""
        if self.kind == "UT":
            assert self.mount_height_m is not None
            return self.mount_height_m - value
        if self.kind == "AI":
            return self.gain * value + self.bias
        return value

    @model_validator(mode="after")
    def _check(self) -> "Sensor":
        if not self.range_min < self.range_max:
            raise ValueError("range_min debe ser < range_max")
        if self.kind in ("LT", "TT") and self.range_min < 0:
            raise ValueError(f"{self.kind}: range_min no puede ser negativo")
        if self.kind in ("ZT", "ST") and not (0.0 <= self.range_min and self.range_max <= 1.0):
            raise ValueError(f"{self.kind}: la escala debe estar dentro de 0..1")
        if self.kind == "UT":
            if self.mount_height_m is None or self.target is None:
                raise ValueError("UT exige target y mount_height_m")
        elif self.mount_height_m is not None:
            raise ValueError("mount_height_m solo aplica a UT")
        if self.target is None:
            # Entrada analógica de planta: su valor de proceso es simulado, no mide un equipo.
            if self.mode == "process":
                raise ValueError(
                    "una entrada sin target es un valor de proceso simulado: "
                    "exige mode simulated o curve"
                )
            if self.source_variable is not None or self.port is not None:
                raise ValueError("una entrada sin target no tiene source_variable ni port")
        if self.kind == "AI":
            if self.target is not None and self.source_variable is None:
                raise ValueError("AI con target exige source_variable")
        else:
            if self.source_variable is not None or self.unit_label is not None:
                raise ValueError("source_variable y unit_label solo aplican a AI")
            if self.gain != 1.0 or self.bias != 0.0:
                raise ValueError("gain y bias solo aplican a AI")
        if self.mode == "simulated" and self.simulated_value is None:
            raise ValueError("mode=simulated exige simulated_value")
        if self.mode == "curve" and self.curve is None:
            raise ValueError("mode=curve exige curve")
        if self.curve is not None:
            for name, v in (
                ("start_value", self.curve.start_value),
                ("end_value", self.curve.end_value),
            ):
                if not self.range_min <= v <= self.range_max:
                    raise ValueError(f"curve.{name} debe estar dentro de la escala del sensor")
            for cond in (self.curve.start_when, self.curve.stop_when):
                if cond is not None and cond.sensor_id == self.id:
                    raise ValueError("una curva no puede dispararse con su propio sensor")
        if self.simulated_value is not None and not (
            self.range_min <= self.simulated_value <= self.range_max
        ):
            raise ValueError("simulated_value debe estar dentro de la escala del sensor")
        return self


LineState = Literal["ok", "open_circuit", "short_circuit"]


@dataclass(frozen=True)
class SensorState:
    filtered: float | None = None  # salida del filtro de primer orden
    held: float | None = None  # valor retenido si el sensor está congelado
    last: float | None = None  # última salida del transmisor
    elapsed_s: float = 0.0  # tiempo propio del sensor (fase del fallo intermitente)


@dataclass(frozen=True)
class SensorReading:
    value: float | None  # None si la calidad es mala
    quality: Literal["good", "bad"]
    saturated: bool  # la medida se recortó a la escala
    diagnostic: str | None  # "frozen" | "simulated" | "open_circuit" | "short_circuit" | ...
    line_state: LineState = "ok"
    simulated: bool = False  # la salida del transmisor está forzada
    electrical: float | None = None  # mA (4-20 mA) o V (0-10 V); None sin medida
    electrical_unit: str | None = None


def _line_state(sensor: Sensor, elapsed_s: float) -> LineState:
    if sensor.line_fault == "open_circuit":
        return "open_circuit"
    if sensor.line_fault == "short_circuit":
        return "short_circuit"
    if sensor.line_fault == "intermittent":
        period = sensor.intermittent_period_s
        phase = elapsed_s % period
        if phase >= period * (1.0 - sensor.intermittent_open_fraction):
            return "open_circuit"
    return "ok"


def step_sensor(
    sensor: Sensor,
    true_value: float | None,
    dt_s: float,
    state: SensorState,
    noise_sample: float = 0.0,
    curve_value: float | None = None,
) -> tuple[SensorReading, SensorState]:
    """Un paso de medida. `true_value` puede ser None solo en modo simulado o curva.

    En modo `curve`, `curve_value` es la salida de la curva (la calcula `step_curve`).
    """
    if true_value is not None and not math.isfinite(true_value):
        raise ValueError("true_value no es finito")
    if not math.isfinite(dt_s) or dt_s <= 0:
        raise ValueError("dt_s debe ser finito y > 0")
    if not math.isfinite(noise_sample):
        raise ValueError("noise_sample no es finito")
    if true_value is None and sensor.mode == "process":
        raise ValueError("true_value es obligatorio en modo process")
    if sensor.mode == "curve" and (curve_value is None or not math.isfinite(curve_value)):
        raise ValueError("curve_value es obligatorio y finito en modo curve")

    # El filtro sigue al proceso incluso con el valor forzado, para una vuelta suave.
    filtered = state.filtered
    if true_value is not None:
        if filtered is None or sensor.time_constant_s == 0:
            filtered = true_value
        else:
            alpha = 1.0 - math.exp(-dt_s / sensor.time_constant_s)
            filtered = filtered + alpha * (true_value - filtered)

    saturated = False
    diagnostic: str | None = None
    held: float | None = None
    forced = sensor.mode != "process"
    if forced:
        forced_value = curve_value if sensor.mode == "curve" else sensor.simulated_value
        assert forced_value is not None  # garantizado por el validador / la comprobación previa
        out = min(max(forced_value, sensor.range_min), sensor.range_max)
        diagnostic = sensor.mode
    else:
        assert filtered is not None
        raw = filtered + sensor.offset + sensor.noise_std * noise_sample
        out = min(max(raw, sensor.range_min), sensor.range_max)
        saturated = out != raw
        if sensor.fault == "frozen":
            # Al congelarse retiene la última salida del transmisor (o la actual si no hay).
            held = state.held
            if held is None:
                held = state.last if state.last is not None else out
            out, saturated, diagnostic = held, False, "frozen"

    simulated = forced
    new_state = SensorState(
        filtered=filtered,
        held=held,
        last=state.last if sensor.fault == "frozen" and not simulated else out,
        elapsed_s=state.elapsed_s + dt_s,
    )

    unit = sensor.electrical_unit
    line = _line_state(sensor, state.elapsed_s)
    if line != "ok":
        if sensor.signal == "0-10V":
            # 0 V: el PLC ve el inicio de escala como un valor bueno, sin aviso.
            return SensorReading(
                sensor.range_min,
                "good",
                False,
                f"line_{'open' if line == 'open_circuit' else 'short'}_undetected",
                line,
                simulated,
                OPEN_CIRCUIT_ELECTRICAL,
                unit,
            ), new_state
        current = OPEN_CIRCUIT_ELECTRICAL if line == "open_circuit" else SHORT_CIRCUIT_MA
        return SensorReading(None, "bad", False, line, line, simulated, current, unit), new_state
    return SensorReading(
        out, "good", saturated, diagnostic, "ok", simulated, sensor.to_electrical(out), unit
    ), new_state
