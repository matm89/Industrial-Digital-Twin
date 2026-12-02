"""Sensor de ultrasonidos (UT) y entrada analógica genérica (AI)."""

from typing import Any

import pytest
from pydantic import ValidationError

from app.domain.plant import Plant, validate_plant
from app.domain.sensors import Sensor
from tests.conftest import sensor
from tests.test_engine import DT, big_valve, engine, run, wtank


def ut(sid: str = "ut_1", target: str = "t1", **over: Any) -> dict[str, Any]:
    base = {"mount_height_m": 3.5, "range_min": 0.2, "range_max": 3.5}
    return sensor(sid, "UT", target, **{**base, **over})


def ai(sid: str = "ai_1", target: str | None = None, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": sid,
        "name": "Entrada genérica",
        "kind": "AI",
        "range_min": 0.0,
        "range_max": 100.0,
    }
    if target is not None:
        base["target"] = target
    return {**base, **over}


def tank_plant(*sensors: dict[str, Any]) -> dict[str, Any]:
    # t1 sin conexiones: lo admite el motor? no (huérfano), así que se une a una válvula de salida
    from tests.conftest import valve

    return {
        "components": [wtank("t1", 1.0), valve("v1", "water")],
        "connections": [{"id": "k1", "source": "t1.outlet", "target": "v1.inlet"}],
        "sensors": list(sensors),
    }


def codes(plant: dict[str, Any]) -> set[str]:
    report = validate_plant(Plant.model_validate(plant))
    return {i.code for i in report.issues if i.severity == "error"}


# --- ultrasonidos -------------------------------------------------------------------------
def test_ultrasonic_reads_distance_to_the_surface() -> None:
    eng = engine(tank_plant(ut()))
    r = run(eng, 1.0)
    assert r.process["t1"]["level"] == pytest.approx(1.0)
    assert r.analog["ut_1"].value == pytest.approx(2.5)  # 3,5 − 1,0


def test_ultrasonic_distance_grows_as_the_tank_drains() -> None:
    plant = tank_plant(ut())
    plant["components"][1] = big_valve("v1", "water", 4.0)
    eng = engine(plant)
    first = run(eng, 1.0, {"v1.open_cmd": True}).analog["ut_1"].value
    later = run(eng, 60.0).analog["ut_1"].value
    assert first is not None and later is not None
    assert later > first


def test_ultrasonic_requires_mount_height_and_tank_target() -> None:
    with pytest.raises(ValidationError):
        Sensor.model_validate(sensor("ut_1", "UT", "t1", range_min=0.0, range_max=3.0))
    with pytest.raises(ValidationError):
        Sensor.model_validate(sensor("pt_1", "PT", "t1", mount_height_m=2.0))
    assert "unsupported_variable" in codes(tank_plant(ut("ut_2", "v1")))


def test_ultrasonic_scale_warning_when_mounted_below_max_level() -> None:
    plant = Plant.model_validate(tank_plant(ut(mount_height_m=2.0, range_max=2.0)))
    warnings = {i.code for i in validate_plant(plant).issues if i.severity == "warning"}
    assert "range_may_clip" in warnings


# --- AI genérica ---------------------------------------------------------------------------
def test_ai_simulated_without_target_follows_forced_value() -> None:
    plant = tank_plant(ai(mode="simulated", simulated_value=42.0, unit_label="ppm"))
    r = run(engine(plant), 1.0)
    assert r.analog["ai_1"].value == pytest.approx(42.0)
    assert (
        Sensor.model_validate(ai(mode="simulated", simulated_value=1.0, unit_label="ppm")).unit
        == "ppm"
    )


def test_ai_curve_without_target() -> None:
    curve = {"start_value": 0.0, "end_value": 100.0, "rate_per_s": 10.0}
    eng = engine(tank_plant(ai(mode="curve", curve=curve)))
    assert run(eng, 2.0).analog["ai_1"].value == pytest.approx(20.0, abs=1.5)  # sin disparador
    assert run(eng, 3.0).analog["ai_1"].value == pytest.approx(50.0, abs=1.5)


def test_ai_scales_a_process_variable_with_gain_and_bias() -> None:
    # nivel en m → mm (gain 1000)
    plant = tank_plant(ai(target="t1", source_variable="level", gain=1000.0, range_max=5000.0))
    r = run(engine(plant), 1.0)
    assert r.analog["ai_1"].value == pytest.approx(1000.0)
    plant = tank_plant(ai(target="t1", source_variable="level", gain=-1.0, bias=3.0))
    r = run(engine(plant), 1.0)
    assert r.analog["ai_1"].value == pytest.approx(2.0)


def test_ai_validation() -> None:
    with pytest.raises(ValidationError):
        Sensor.model_validate(ai())  # sin target ni valor simulado
    with pytest.raises(ValidationError):
        Sensor.model_validate(ai(target="t1"))  # con target exige source_variable
    with pytest.raises(ValidationError):
        Sensor.model_validate(sensor("pt_1", "PT", "t1", gain=2.0))
    assert "unsupported_variable" in codes(
        tank_plant(ai(target="t1", source_variable="velocidad_del_viento"))
    )
    assert codes(tank_plant(ai(target="t1", source_variable="level"))) == set()


def test_ai_can_use_compressor_and_valve_variables() -> None:
    plant = tank_plant(ai(target="v1", source_variable="position"))
    assert codes(plant) == set()
    r = run(engine(plant), DT * 2)
    assert r.analog["ai_1"].value == pytest.approx(0.0)
