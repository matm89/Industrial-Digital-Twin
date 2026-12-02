"""Componentes de la planta: depósito de agua, depósito de gas (aire/H2) y válvula.

Unidades SI. Los parámetros de protección (interruptores, válvula de alivio, rotura) son
dispositivos físicos simulados; la lógica de enclavamiento permanece en el PLC.
"""

from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from app.domain.fluids import Fluid, Gas
from app.domain.signals import Signal, SignalSpec

ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"  # admite tags de planta como 03-XV-101
PORTS: tuple[str, ...] = ("inlet", "outlet")


class ComponentBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ports: ClassVar[tuple[str, ...]] = PORTS
    label: ClassVar[str]
    summary: ClassVar[str]
    multi_port: ClassVar[bool] = False  # True: admite varias conexiones por puerto (boquillas)

    id: str = Field(pattern=ID_PATTERN, description="Identificador estable (no es un tag Siemens)")
    name: str = Field(min_length=1, max_length=80)

    @property
    def fluid(self) -> Fluid:
        raise NotImplementedError

    def signal_specs(self) -> tuple[SignalSpec, ...]:
        """Señales que esta instancia expone al PLC."""
        return ()

    def signals(self) -> list[Signal]:
        return [Signal.of(self.id, spec) for spec in self.signal_specs()]


def _switch(suffix: str, description: str) -> SignalSpec:
    return SignalSpec(
        suffix=suffix, direction="feedback", data_type="bool", description=description
    )


def _run_signals(extra: tuple[SignalSpec, ...] = ()) -> tuple[SignalSpec, ...]:
    run_cmd = SignalSpec(
        suffix="run_cmd",
        direction="command",
        data_type="bool",
        description="Orden de marcha (1 = marcha)",
    )
    return (
        run_cmd,
        *extra,
        _switch("run_fb", "Realimentación de marcha (contactor/arrancador)"),
        _switch("fault", "Fallo o disparo del equipo (protección simulada)"),
    )


class WaterTank(ComponentBase):
    label: ClassVar[str] = "Depósito de agua"
    multi_port: ClassVar[bool] = True
    summary: ClassVar[str] = "Depósito atmosférico de agua con interruptores de nivel y rebose."

    kind: Literal["water_tank"] = "water_tank"
    cross_section_area_m2: float = Field(gt=0, description="m²")
    height_m: float = Field(gt=0, description="m (rebose a esta altura)")
    initial_level_m: float = Field(ge=0, description="m")
    lsll_m: float = Field(ge=0, description="Nivel muy bajo (m)")
    lsl_m: float = Field(ge=0, description="Nivel bajo (m)")
    lsh_m: float = Field(ge=0, description="Nivel alto (m)")
    lshh_m: float = Field(ge=0, description="Nivel muy alto (m)")

    @property
    def fluid(self) -> Fluid:
        return Fluid.WATER

    def signal_specs(self) -> tuple[SignalSpec, ...]:
        note = " (polaridad NA/NC en el mapping)"
        return (
            _switch("lsll", "Interruptor de nivel muy bajo" + note),
            _switch("lsl", "Interruptor de nivel bajo" + note),
            _switch("lsh", "Interruptor de nivel alto" + note),
            _switch("lshh", "Interruptor de nivel muy alto" + note),
        )

    @model_validator(mode="after")
    def _check_levels(self) -> "WaterTank":
        if not self.lsll_m < self.lsl_m < self.lsh_m < self.lshh_m <= self.height_m:
            raise ValueError("Se exige 0 <= lsll < lsl < lsh < lshh <= height_m")
        if self.initial_level_m > self.height_m:
            raise ValueError("initial_level_m no puede superar height_m")
        return self


class GasTank(ComponentBase):
    label: ClassVar[str] = "Depósito de gas"
    multi_port: ClassVar[bool] = True
    summary: ClassVar[str] = (
        "Depósito de gas ideal (aire o H2), isotermo, con presostatos y alivio."
    )

    kind: Literal["gas_tank"] = "gas_tank"
    gas: Gas
    volume_m3: float = Field(gt=0, description="m³")
    temperature_k: float = Field(default=293.15, gt=0, description="K (isoterma)")
    initial_pressure_pa: float = Field(gt=0, description="Pa absolutos")
    psl_pa: float = Field(ge=0, description="Presión baja (Pa abs)")
    psh_pa: float = Field(gt=0, description="Presión alta (Pa abs)")
    max_working_pressure_pa: float = Field(gt=0, description="Presión máx. de trabajo (Pa abs)")
    relief_set_pa: float = Field(gt=0, description="Tarado de la válvula de alivio (Pa abs)")
    burst_pa: float = Field(gt=0, description="Presión de rotura (Pa abs)")

    @property
    def fluid(self) -> Fluid:
        return self.gas.fluid

    def signal_specs(self) -> tuple[SignalSpec, ...]:
        note = " (polaridad NA/NC en el mapping)"
        return (
            _switch("psl", "Presostato de presión baja" + note),
            _switch("psh", "Presostato de presión alta" + note),
        )

    @model_validator(mode="after")
    def _check_pressures(self) -> "GasTank":
        if not (
            self.psl_pa
            < self.psh_pa
            <= self.max_working_pressure_pa
            <= self.relief_set_pa
            < self.burst_pa
        ):
            raise ValueError("Se exige psl < psh <= max_working <= relief_set < burst")
        if self.initial_pressure_pa > self.max_working_pressure_pa:
            raise ValueError("initial_pressure_pa no puede superar max_working_pressure_pa")
        return self


def _legacy_actuation(value: object) -> object:
    """Compatibilidad: las plantas guardadas antes de v0.11.0 usan `modulating`."""
    return "proportional" if value == "modulating" else value


class Valve(ComponentBase):
    label: ClassVar[str] = "Válvula"
    summary: ClassVar[str] = "Válvula on/off o proporcional con finales de carrera y fallo seguro."

    kind: Literal["valve"] = "valve"
    fluid_type: Fluid = Field(alias="fluid", description="Fluido que maneja")
    actuation: Annotated[Literal["on_off", "proportional"], BeforeValidator(_legacy_actuation)] = (
        Field(
            description="on_off = todo/nada (open_cmd); proportional = consigna de posición 0..1 "
            "(position_sp). El valor antiguo `modulating` se acepta al cargar y se normaliza"
        )
    )
    kv_max_m3h: float = Field(gt=0, description="Kv a apertura máxima (m³/h)")
    stroke_time_s: float = Field(gt=0, description="Tiempo de carrera completa 0→1 (s)")
    fail_position: Literal["open", "closed", "last"]
    initial_position: float = Field(ge=0, le=1)
    min_position: float = Field(default=0.0, ge=0, le=1)
    max_position: float = Field(default=1.0, ge=0, le=1)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @property
    def fluid(self) -> Fluid:
        return self.fluid_type

    def signal_specs(self) -> tuple[SignalSpec, ...]:
        command = (
            SignalSpec(
                suffix="open_cmd",
                direction="command",
                data_type="bool",
                description="Orden de apertura (1 = abrir)",
            )
            if self.actuation == "on_off"
            else SignalSpec(
                suffix="position_sp",
                direction="command",
                data_type="real",
                unit="fraction",
                description="Consigna de posición 0..1 (escalado en el mapping)",
            )
        )
        return (
            command,
            _switch("zso", "Final de carrera de abierta"),
            _switch("zsc", "Final de carrera de cerrada"),
        )

    @model_validator(mode="after")
    def _check_positions(self) -> "Valve":
        if not self.min_position < self.max_position:
            raise ValueError("min_position debe ser < max_position")
        if not self.min_position <= self.initial_position <= self.max_position:
            raise ValueError("initial_position debe estar entre min_position y max_position")
        if self.actuation == "on_off":
            if self.min_position != 0.0 or self.max_position != 1.0:
                raise ValueError("Una válvula on_off exige min_position=0 y max_position=1")
            if self.initial_position not in (0.0, 1.0):
                raise ValueError("Una válvula on_off exige initial_position 0 o 1")
        return self


class MotorOverpressure(BaseModel):
    """Protección autónoma del motor: para si la presión vigilada llega al umbral.

    El usuario define qué presión vigila y el umbral según las condiciones de funcionamiento.
    El disparo se enclava hasta un ``reset_cmd`` con la presión ya por debajo del umbral.
    """

    model_config = ConfigDict(extra="forbid")

    watch: str = Field(pattern=ID_PATTERN, description="Depósito o compresor cuya presión vigila")
    port: Literal["suction", "discharge"] | None = Field(
        default=None, description="Puerto del compresor vigilado (obligatorio solo con compresor)"
    )
    trip_pressure_pa: float = Field(gt=0, allow_inf_nan=False, description="Umbral de disparo (Pa)")


class Motor(ComponentBase):
    """Motor eléctrico (bomba, ventilador…). No tiene puertos de fluido."""

    label: ClassVar[str] = "Motor"
    summary: ClassVar[str] = "Motor eléctrico de velocidad fija o variable (variador)."
    ports: ClassVar[tuple[str, ...]] = ()

    kind: Literal["motor"] = "motor"
    rated_power_w: float = Field(gt=0, description="W")
    rated_speed_rpm: float = Field(gt=0, description="rpm")
    accel_time_s: float = Field(gt=0, description="Tiempo 0→100 % de velocidad (s)")
    decel_time_s: float = Field(gt=0, description="Tiempo 100→0 % de velocidad (s)")
    variable_speed: bool = Field(default=False, description="Con variador (consigna de velocidad)")
    min_speed_fraction: float = Field(default=0.0, ge=0, lt=1, description="Velocidad mín. con run")
    overpressure_protection: MotorOverpressure | None = Field(
        default=None, description="Paro autónomo por sobrepresión (opcional)"
    )
    stop_mode: Literal["ramp", "immediate"] = Field(
        default="ramp",
        description="Parada: ramp = baja con decel_time_s; immediate = a 0 de golpe "
        "(también en disparos)",
    )

    @property
    def fluid(self) -> Fluid:
        raise ValueError("Un motor no maneja fluido")

    def signal_specs(self) -> tuple[SignalSpec, ...]:
        extra: tuple[SignalSpec, ...] = ()
        if self.overpressure_protection is not None:
            extra = (
                SignalSpec(
                    suffix="reset_cmd",
                    direction="command",
                    data_type="bool",
                    description="Reset del disparo por sobrepresión (flanco de subida)",
                ),
            )
        if not self.variable_speed:
            return _run_signals(extra)
        sp = SignalSpec(
            suffix="speed_sp",
            direction="command",
            data_type="real",
            unit="fraction",
            description="Consigna de velocidad 0..1 de la nominal (escalado en el mapping)",
        )
        return _run_signals((sp, *extra))


class Compressor(ComponentBase):
    label: ClassVar[str] = "Compresor"
    summary: ClassVar[str] = (
        "Compresor de gas (aire o H2) con curva caudal/relación de presión. El de H2 (booster) "
        "toma de un depósito; el de aire puede aspirar de la atmósfera (aspiración sin conectar)."
    )

    kind: Literal["compressor"] = "compressor"
    gas: Gas
    rated_mass_flow_kg_s: float = Field(gt=0, description="Caudal másico nominal (kg/s)")
    rated_power_w: float = Field(gt=0, description="W")
    max_pressure_ratio: float = Field(gt=1, description="Relación de presión a caudal cero")
    min_suction_pressure_pa: float = Field(gt=0, description="Disparo por aspiración baja (Pa abs)")
    max_discharge_pressure_pa: float = Field(gt=0, description="Disparo por descarga alta (Pa abs)")
    has_rearm: bool = Field(
        default=True,
        description="Con rearme propio (rearm_cmd). Sin él, reset_cmd también rearma el disparo",
    )
    min_suction_alarm_pa: float | None = Field(
        default=None,
        gt=0,
        description="Alarma menor por aspiración baja (Pa abs); None = sin alarma",
    )
    max_discharge_alarm_pa: float | None = Field(
        default=None, gt=0, description="Alarma menor por descarga alta (Pa abs); None = sin alarma"
    )
    accel_time_s: float = Field(gt=0, description="s")
    decel_time_s: float = Field(gt=0, description="s")
    stop_mode: Literal["ramp", "immediate"] = Field(
        default="ramp",
        description="Parada: ramp = baja con decel_time_s; immediate = a 0 de golpe "
        "(también en disparos)",
    )

    @property
    def fluid(self) -> Fluid:
        return self.gas.fluid

    def signal_specs(self) -> tuple[SignalSpec, ...]:
        def command(suffix: str, description: str) -> SignalSpec:
            return SignalSpec(
                suffix=suffix, direction="command", data_type="bool", description=description
            )

        rearm = (
            (command("rearm_cmd", "Rearme tras disparo de seguridad (flanco de subida)"),)
            if self.has_rearm
            else ()
        )
        reset_text = (
            "Reset de alarmas menores (flanco de subida)"
            if self.has_rearm
            else "Reset de alarmas menores y rearme del disparo (flanco de subida)"
        )
        return (
            command("run_cmd", "Orden de marcha (1 = marcha)"),
            *rearm,
            command("reset_cmd", reset_text),
            _switch("run_fb", "Realimentación de marcha (contactor/arrancador)"),
            _switch("fault", "Disparo de seguridad enclavado (hasta rearme o reset)"),
            _switch("alarm", "Alarma menor enclavada (hasta reset)"),
        )

    @model_validator(mode="after")
    def _check_pressures(self) -> "Compressor":
        low, high = self.min_suction_pressure_pa, self.max_discharge_pressure_pa
        if low >= high:
            raise ValueError("min_suction_pressure_pa debe ser < max_discharge_pressure_pa")
        s_alarm, d_alarm = self.min_suction_alarm_pa, self.max_discharge_alarm_pa
        if s_alarm is not None and not low < s_alarm < high:
            raise ValueError(
                "min_suction_alarm_pa debe estar entre el disparo de aspiración y el de descarga"
            )
        if d_alarm is not None and not low < d_alarm < high:
            raise ValueError(
                "max_discharge_alarm_pa debe estar entre los disparos de aspiración y descarga"
            )
        if s_alarm is not None and d_alarm is not None and s_alarm >= d_alarm:
            raise ValueError("min_suction_alarm_pa debe ser < max_discharge_alarm_pa")
        return self


Component = Annotated[WaterTank | GasTank | Valve | Motor | Compressor, Field(discriminator="kind")]
