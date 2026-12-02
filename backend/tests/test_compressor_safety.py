import math
from typing import Any

import pytest
from pydantic import ValidationError

from app.domain.components import Compressor
from app.domain.machines import (
    CompressorSafety,
    CompressorSafetyState,
    step_compressor_safety,
)
from tests.test_machines import comp_data

SAFE = (200_000.0, 500_000.0)  # (aspiración, descarga) sin alarma ni disparo
ALARM_HIGH = (200_000.0, 950_000.0)  # sobre la alarma (900 kPa), bajo el disparo (1 MPa)
TRIP_HIGH = (200_000.0, 1_000_000.0)
ALARM_LOW = (
    110_000.0,
    500_000.0,
)  # bajo la alarma de aspiración (120 kPa), sobre el disparo (100 kPa)
TRIP_LOW = (99_000.0, 500_000.0)


def comp(**over: Any) -> Compressor:
    return Compressor.model_validate(
        comp_data(min_suction_alarm_pa=120_000.0, max_discharge_alarm_pa=900_000.0, **over)
    )


class Rig:
    """Aplica pasos sucesivos y guarda el estado."""

    def __init__(self, c: Compressor | None = None) -> None:
        self.c = c or comp()
        self.state = CompressorSafetyState()
        self.out: CompressorSafety | None = None

    def step(
        self,
        pressures: tuple[float, float] = SAFE,
        *,
        run: bool = False,
        rearm: bool = False,
        reset: bool = False,
        speed: float = 0.0,
    ) -> CompressorSafety:
        self.out, self.state = step_compressor_safety(
            self.c,
            self.state,
            run_cmd=run,
            rearm_cmd=rearm,
            reset_cmd=reset,
            speed=speed,
            suction_pa=pressures[0],
            discharge_pa=pressures[1],
        )
        return self.out


# --- configuración de las alarmas -------------------------------------------------------
def test_alarm_thresholds_are_optional_and_ordered() -> None:
    assert Compressor.model_validate(comp_data()).max_discharge_alarm_pa is None
    for bad in (
        {"max_discharge_alarm_pa": 1_000_000.0},  # = disparo
        {"max_discharge_alarm_pa": 50_000.0},  # bajo el disparo de aspiración
        {"min_suction_alarm_pa": 100_000.0},  # = disparo de aspiración
        {"min_suction_alarm_pa": 1_000_000.0},
        {"min_suction_alarm_pa": 800_000.0, "max_discharge_alarm_pa": 700_000.0},
        {"max_discharge_alarm_pa": 0.0},
    ):
        with pytest.raises(ValidationError):
            Compressor.model_validate(comp_data(**bad))


# --- disparo, rearme y bloqueo ----------------------------------------------------------
def test_normal_run_enables_the_machine() -> None:
    rig = Rig()
    out = rig.step(run=True, speed=1.0)
    assert out.run_enabled and not out.fault and not out.alarm


def test_high_discharge_trips_and_stops_the_machine() -> None:
    rig = Rig()
    rig.step(run=True, speed=1.0)
    out = rig.step(TRIP_HIGH, run=True, speed=1.0)
    assert out.fault and out.trip_reason == "high_discharge" and not out.run_enabled


def test_low_suction_trips_while_running() -> None:
    out = Rig().step(TRIP_LOW, run=True, speed=0.5)
    assert out.fault and out.trip_reason == "low_suction"


def test_no_trip_when_stopped_and_not_requested() -> None:
    out = Rig().step(TRIP_LOW, run=False, speed=0.0)
    assert not out.fault and not out.run_enabled


def test_trip_while_coasting_down_after_run_dropped() -> None:
    out = Rig().step(TRIP_HIGH, run=False, speed=0.4)  # sigue girando
    assert out.fault


def test_starting_into_a_trip_condition_trips_immediately() -> None:
    out = Rig().step(TRIP_HIGH, run=True, speed=0.0)
    assert out.fault and not out.run_enabled


def test_trip_is_latched_even_when_the_condition_clears() -> None:
    rig = Rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    out = rig.step(SAFE, run=True, speed=0.5)
    assert out.fault and out.trip_reason == "high_discharge" and not out.run_enabled


def test_run_command_does_not_rearm() -> None:
    rig = Rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    rig.step(SAFE, run=False)
    out = rig.step(SAFE, run=True)  # volver a dar marcha no basta
    assert out.fault and not out.run_enabled


def test_reset_does_not_rearm_a_trip() -> None:
    rig = Rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    rig.step(SAFE)
    out = rig.step(SAFE, reset=True)
    assert out.fault


def test_rearm_needs_the_condition_to_be_clear() -> None:
    rig = Rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    assert rig.step(TRIP_HIGH, rearm=True).fault  # condición aún presente
    rig.step(TRIP_HIGH, rearm=False)
    assert rig.step(SAFE, rearm=True).fault is False  # flanco nuevo con condición despejada


def test_rearm_is_edge_triggered() -> None:
    rig = Rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    assert rig.step(TRIP_HIGH, rearm=True).fault  # flanco, pero condición presente
    assert rig.step(SAFE, rearm=True).fault  # rearm mantenido a 1: sin flanco nuevo
    rig.step(SAFE, rearm=False)
    assert not rig.step(SAFE, rearm=True).fault  # flanco nuevo


def test_after_rearm_the_run_command_must_be_dropped_and_given_again() -> None:
    rig = Rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    rig.step(SAFE, run=True)
    out = rig.step(SAFE, run=True, rearm=True)
    assert not out.fault and not out.run_enabled  # rearmado, pero sin rearranque automático
    assert not rig.step(SAFE, run=True).run_enabled
    assert not rig.step(SAFE, run=False).run_enabled
    assert rig.step(SAFE, run=True).run_enabled  # nueva orden de marcha


def test_rearm_with_run_already_off_allows_restart_right_away() -> None:
    rig = Rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    rig.step(SAFE, run=False)
    rig.step(SAFE, run=False, rearm=True)
    assert rig.step(SAFE, run=True).run_enabled


def test_a_second_trip_after_restart() -> None:
    rig = Rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    rig.step(SAFE, run=False)
    rig.step(SAFE, rearm=True)
    rig.step(SAFE, run=False)
    assert rig.step(SAFE, run=True, speed=1.0).run_enabled
    out = rig.step(TRIP_LOW, run=True, speed=1.0)
    assert out.fault and out.trip_reason == "low_suction"


# --- alarmas menores --------------------------------------------------------------------
def test_minor_alarm_does_not_stop_the_machine() -> None:
    out = Rig().step(ALARM_HIGH, run=True, speed=1.0)
    assert out.alarm and out.alarm_discharge and not out.fault and out.run_enabled


def test_low_suction_alarm() -> None:
    out = Rig().step(ALARM_LOW, run=True, speed=1.0)
    assert out.alarm_suction and not out.alarm_discharge and out.run_enabled


def test_alarm_is_raised_even_when_stopped() -> None:
    assert Rig().step(ALARM_HIGH, run=False).alarm


def test_alarm_is_latched_until_reset() -> None:
    rig = Rig()
    rig.step(ALARM_HIGH, run=True, speed=1.0)
    out = rig.step(SAFE, run=True, speed=1.0)
    assert out.alarm  # sigue tras desaparecer la condición


def test_reset_clears_only_cleared_alarms() -> None:
    rig = Rig()
    rig.step(ALARM_HIGH, run=True, speed=1.0)
    assert rig.step(ALARM_HIGH, run=True, speed=1.0, reset=True).alarm_discharge  # condición viva
    rig.step(SAFE, run=True, speed=1.0, reset=False)
    out = rig.step(SAFE, run=True, speed=1.0, reset=True)
    assert not out.alarm


def test_reset_is_edge_triggered() -> None:
    rig = Rig()
    rig.step(SAFE, reset=True)  # reset mantenido desde antes
    out = rig.step(ALARM_HIGH, reset=True)
    assert out.alarm  # sin flanco: la nueva alarma no se borra
    rig.step(ALARM_HIGH, reset=False)
    rig.step(SAFE, reset=False)
    assert not rig.step(SAFE, reset=True).alarm


def test_both_alarms_are_independent() -> None:
    rig = Rig()
    rig.step(ALARM_HIGH)
    out = rig.step(ALARM_LOW)
    assert out.alarm_discharge and out.alarm_suction
    rig.step(SAFE)
    out = rig.step(SAFE, reset=True)
    assert not out.alarm


def test_alarm_and_trip_are_independent() -> None:
    rig = Rig()
    rig.step(ALARM_HIGH, run=True, speed=1.0)
    out = rig.step(TRIP_HIGH, run=True, speed=1.0)
    assert out.fault and out.alarm
    rig.step(SAFE, run=False)
    out = rig.step(SAFE, run=False, rearm=True)
    assert not out.fault and out.alarm  # el rearme no borra la alarma menor


def test_without_alarm_thresholds_no_alarms() -> None:
    rig = Rig(Compressor.model_validate(comp_data()))
    assert not rig.step(ALARM_HIGH, run=True, speed=1.0).alarm
    assert not rig.step(ALARM_LOW, run=True, speed=1.0).alarm


def test_non_finite_inputs_are_rejected() -> None:
    with pytest.raises(ValueError):
        Rig().step((math.nan, 500_000.0))
    with pytest.raises(ValueError):
        Rig().step(SAFE, speed=math.inf)


# --- rearme opcional --------------------------------------------------------------------
def no_rearm_rig() -> Rig:
    return Rig(comp(has_rearm=False))


def test_rearm_signal_only_exists_when_the_compressor_has_rearm() -> None:
    with_rearm = {s.suffix for s in comp().signal_specs()}
    without = {s.suffix: s for s in comp(has_rearm=False).signal_specs()}
    assert "rearm_cmd" in with_rearm
    assert "rearm_cmd" not in without
    assert set(without) == {"run_cmd", "reset_cmd", "run_fb", "fault", "alarm"}
    assert "rearme" in without["reset_cmd"].description


def test_default_is_with_rearm() -> None:
    assert Compressor.model_validate(comp_data()).has_rearm is True


def test_without_rearm_the_trip_stays_latched_until_reset() -> None:
    rig = no_rearm_rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    out = rig.step(SAFE, run=True, speed=0.5)
    assert out.fault and not out.run_enabled  # enclavado aunque la presión baje
    assert rig.step(SAFE, run=False).fault
    assert not rig.step(SAFE, reset=True).fault  # el reset lo borra


def test_without_rearm_reset_needs_the_condition_clear_and_an_edge() -> None:
    rig = no_rearm_rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    assert rig.step(TRIP_HIGH, reset=True).fault  # condición presente
    assert rig.step(SAFE, reset=True).fault  # reset mantenido: sin flanco nuevo
    rig.step(SAFE, reset=False)
    assert not rig.step(SAFE, reset=True).fault


def test_without_rearm_the_rearm_command_is_ignored() -> None:
    rig = no_rearm_rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    rig.step(SAFE)
    assert rig.step(SAFE, rearm=True).fault


def test_without_rearm_restart_still_needs_a_new_run_command() -> None:
    rig = no_rearm_rig()
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    rig.step(SAFE, run=True)
    out = rig.step(SAFE, run=True, reset=True)
    assert not out.fault and not out.run_enabled
    assert not rig.step(SAFE, run=False).run_enabled
    assert rig.step(SAFE, run=True).run_enabled


def test_without_rearm_one_reset_clears_trip_and_cleared_alarms() -> None:
    rig = no_rearm_rig()
    rig.step(ALARM_LOW, run=False)  # alarma de aspiración enclavada
    rig.step(TRIP_HIGH, run=True, speed=1.0)
    rig.step(SAFE, run=False)
    out = rig.step(SAFE, reset=True)
    assert not out.fault and not out.alarm


def test_machine_only_stops_at_the_trip_threshold_not_at_the_alarm() -> None:
    for rig in (Rig(), no_rearm_rig()):
        out = rig.step(ALARM_HIGH, run=True, speed=1.0)
        assert out.run_enabled and out.alarm and not out.fault
        out = rig.step((200_000.0, 999_999.0), run=True, speed=1.0)
        assert out.run_enabled and not out.fault  # justo bajo el umbral
        assert rig.step(TRIP_HIGH, run=True, speed=1.0).fault  # al alcanzarlo, para
