import math
from typing import Any

import pytest

from app.domain.fluids import Gas, ideal_gas_moles
from app.domain.plant import Plant
from app.sim.engine import EngineConfig, SimulationEngine, SimulationError, StepResult
from app.sim.topology import ModelError
from tests.conftest import gas_tank, sensor, valve, water_tank

DT = 0.1


def conn(cid: str, src: str, dst: str) -> dict[str, str]:
    return {"id": cid, "source": f"{src}.outlet", "target": f"{dst}.inlet"}


def water_plant(**extra: Any) -> dict[str, Any]:
    """Depósito alto (1,5 m) → válvula → depósito bajo (vacío)."""
    plant: dict[str, Any] = {
        "components": [
            water_tank(
                "ta",
                initial_level_m=1.5,
                height_m=2.0,
                lsll_m=0.1,
                lsl_m=0.3,
                lsh_m=1.6,
                lshh_m=1.9,
            ),
            valve("v1", "water", actuation="on_off", kv_max_m3h=4.0, stroke_time_s=2.0),
            water_tank(
                "tb",
                initial_level_m=0.0,
                height_m=2.0,
                lsll_m=0.1,
                lsl_m=0.3,
                lsh_m=1.6,
                lshh_m=1.9,
            ),
        ],
        "connections": [conn("c1", "ta", "v1"), conn("c2", "v1", "tb")],
    }
    plant.update(extra)
    return plant


def gas_plant(p_a: float = 800_000.0, p_b: float = 200_000.0, **extra: Any) -> dict[str, Any]:
    plant: dict[str, Any] = {
        "components": [
            gas_tank("ga", "h2", volume_m3=0.05, initial_pressure_pa=p_a),
            valve("v2", "h2", actuation="on_off", kv_max_m3h=2.0, stroke_time_s=1.0),
            gas_tank("gb", "h2", volume_m3=0.1, initial_pressure_pa=p_b),
        ],
        "connections": [conn("c1", "ga", "v2"), conn("c2", "v2", "gb")],
    }
    plant.update(extra)
    return plant


def status_of(eng: SimulationEngine) -> str:
    return eng.status


def engine(plant: dict[str, Any], **cfg: Any) -> SimulationEngine:
    eng = SimulationEngine(EngineConfig(**cfg))
    eng.load_model(Plant.model_validate(plant))
    eng.start()
    return eng


def run(eng: SimulationEngine, seconds: float, inputs: dict[str, Any] | None = None) -> StepResult:
    result: StepResult | None = None
    for i in range(round(seconds / DT)):
        result = eng.step(DT, inputs if i == 0 else None)
    assert result is not None
    return result


def total_water(eng: SimulationEngine) -> float:
    s = eng.get_state()
    return (
        sum(s.water_volume_m3.values())
        + sum(s.overflow_m3.values())
        + sum(s.released_to_atmosphere.values())
    )


def total_h2_kg(eng: SimulationEngine) -> float:
    s = eng.get_state()
    m = Gas.H2.molar_mass_kg_per_mol
    return (
        sum(n * m for n in s.gas_moles.values())
        + sum(s.vented_kg.values())
        + sum(s.released_to_atmosphere.values())
    )


# --- ciclo de vida --------------------------------------------------------------------------
def test_lifecycle_and_errors() -> None:
    eng = SimulationEngine()
    assert status_of(eng) == "unloaded"
    with pytest.raises(SimulationError):
        eng.start()
    with pytest.raises(SimulationError):
        eng.get_state()
    eng.load_model(Plant.model_validate(water_plant()))
    assert status_of(eng) == "idle"
    with pytest.raises(SimulationError):
        eng.step(DT)  # sin start
    eng.start()
    eng.step(DT)
    eng.pause()
    with pytest.raises(SimulationError):
        eng.step(DT)
    eng.resume()
    eng.step(DT)
    with pytest.raises(SimulationError):
        eng.resume()
    eng.reset()
    assert status_of(eng) == "idle" and eng.get_state().time_s == 0.0


@pytest.mark.parametrize("dt", [0.0, -0.1, math.nan, math.inf, 5.0])
def test_bad_dt(dt: float) -> None:
    with pytest.raises(SimulationError):
        engine(water_plant()).step(dt)


def test_config_validation() -> None:
    bad: list[dict[str, Any]] = [
        {"max_dt_s": 0.0},
        {"max_substep_s": math.nan},
        {"ambient_pressure_pa": -1.0},
    ]
    for kw in bad:
        with pytest.raises(ValueError):
            EngineConfig(**kw)


# --- carga del modelo -----------------------------------------------------------------------
def load(plant: dict[str, Any]) -> None:
    SimulationEngine().load_model(Plant.model_validate(plant))


def test_rejects_invalid_plant() -> None:
    with pytest.raises(ModelError) as exc:
        load({"components": [water_tank("t"), water_tank("t")]})  # id duplicado
    assert exc.value.code == "plant_invalid" and exc.value.details


def test_rejects_unsupported_topologies() -> None:
    with pytest.raises(ModelError) as exc:
        load(
            {"components": [water_tank("a"), water_tank("b")], "connections": [conn("c", "a", "b")]}
        )
    assert exc.value.code == "direct_tank_connection"

    chain = {
        "components": [water_tank("a"), valve("v1", "water"), valve("v2", "water")],
        "connections": [conn("c1", "a", "v1"), conn("c2", "v1", "v2")],
    }
    with pytest.raises(ModelError) as exc:
        load(chain)
    assert exc.value.code == "valve_chain_not_supported"

    only_out = {
        "components": [valve("v1", "water"), water_tank("a")],
        "connections": [conn("c1", "v1", "a")],
    }
    with pytest.raises(ModelError) as exc:
        load(only_out)
    assert exc.value.code == "valve_without_supply"


def test_engine_copies_the_plant() -> None:
    plant = Plant.model_validate(water_plant())
    eng = SimulationEngine()
    eng.load_model(plant)
    plant.components.clear()
    eng.start()
    eng.step(DT)  # sigue funcionando


# --- agua: válvula cerrada, conservación, límites --------------------------------------------
def test_closed_valve_gives_zero_flow() -> None:
    eng = engine(water_plant())
    r = run(eng, 5.0)
    assert r.process["v1"]["flow"] == 0.0 and r.process["c1"]["flow"] == 0.0
    s = eng.get_state()
    assert s.water_volume_m3["ta"] == pytest.approx(0.5 * 1.5) and s.water_volume_m3["tb"] == 0.0


def test_water_volume_is_conserved_and_flows_downhill() -> None:
    eng = engine(water_plant())
    start = total_water(eng)
    r = run(eng, 30.0, {"v1.open_cmd": True})
    assert total_water(eng) == pytest.approx(start, rel=1e-12)
    s = eng.get_state()
    assert 0 < s.water_volume_m3["tb"] < start
    assert r.process["v1"]["flow"] > 0  # de ta hacia tb
    assert r.process["ta"]["level"] < 1.5


def test_levels_equalize_without_overshoot() -> None:
    plant = water_plant()
    plant["components"][1] = valve(
        "v1", "water", actuation="on_off", kv_max_m3h=40.0, stroke_time_s=2.0
    )
    eng = engine(plant, max_substep_s=0.1)
    levels = []
    for i in range(6000):
        r = eng.step(DT, {"v1.open_cmd": True} if i == 0 else None)
        levels.append((r.process["ta"]["level"], r.process["tb"]["level"]))
    assert all(a >= b - 1e-9 for a, b in levels)  # nunca cruza el equilibrio
    assert levels[-1][0] == pytest.approx(levels[-1][1], abs=5e-3)
    assert levels[-1][0] == pytest.approx(0.75, abs=1e-2)  # mismo área, 1,5 m repartidos


def test_open_drain_empties_tank_and_never_goes_negative() -> None:
    plant = water_plant()
    plant["components"] = plant["components"][:2]
    plant["connections"] = plant["connections"][:1]
    plant["components"][1] = valve(
        "v1", "water", actuation="on_off", kv_max_m3h=100.0, stroke_time_s=2.0
    )
    eng = engine(plant)
    start = total_water(eng)
    for i in range(3000):
        r = eng.step(DT, {"v1.open_cmd": True} if i == 0 else None)
        assert r.process["ta"]["level"] >= 0.0
    s = eng.get_state()
    assert s.water_volume_m3["ta"] == pytest.approx(0.0, abs=1e-4)
    assert s.released_to_atmosphere["v1"] == pytest.approx(start, rel=1e-3)
    assert total_water(eng) == pytest.approx(start, rel=1e-12)


def test_atmosphere_never_pushes_water_back() -> None:
    plant = water_plant()
    plant["components"] = plant["components"][:2]
    plant["connections"] = plant["connections"][:1]
    plant["components"][0] = water_tank("ta", initial_level_m=0.0)
    r = run(engine(plant), 3.0, {"v1.open_cmd": True})
    assert r.process["v1"]["flow"] == 0.0


def test_overflow_is_reported_and_counted() -> None:
    plant = water_plant()
    plant["components"][0] = water_tank(
        "ta",
        cross_section_area_m2=5.0,
        height_m=5.0,
        initial_level_m=4.0,
        lsll_m=0.1,
        lsl_m=0.3,
        lsh_m=4.2,
        lshh_m=4.5,
    )
    plant["components"][2] = water_tank("tb", initial_level_m=1.99, height_m=2.0)
    plant["components"][1] = valve(
        "v1", "water", actuation="on_off", kv_max_m3h=200.0, stroke_time_s=0.5
    )
    eng = engine(plant)
    start = total_water(eng)
    events = []
    for i in range(100):
        events += eng.step(DT, {"v1.open_cmd": True} if i == 0 else None).events
    state = eng.get_state()
    assert state.water_volume_m3["tb"] == pytest.approx(0.5 * 2.0)  # lleno
    assert state.overflow_m3["tb"] > 0
    assert any(e.code == "overflow" and e.component_id == "tb" for e in events)
    assert total_water(eng) == pytest.approx(start, rel=1e-12)


def test_flow_increases_monotonically_with_opening() -> None:
    flows = []
    for sp in (0.2, 0.4, 0.6, 0.8, 1.0):
        plant = water_plant()
        plant["components"][1] = valve("v1", "water", actuation="proportional", stroke_time_s=1.0)
        r = run(engine(plant), 5.0, {"v1.position_sp": sp})
        flows.append(r.process["v1"]["flow"])
    assert all(a < b for a, b in zip(flows, flows[1:], strict=False))


def test_valve_follows_stroke_time_and_limit_switches() -> None:
    eng = engine(water_plant())  # carrera 2 s
    r = eng.step(DT)
    assert r.signals["v1.zsc"] is True and r.signals["v1.zso"] is False
    r = eng.step(DT, {"v1.open_cmd": True})
    assert r.signals["v1.zsc"] is False and r.signals["v1.zso"] is False
    r = run(eng, 1.0)
    assert r.signals["v1.zsc"] is False and r.signals["v1.zso"] is False
    assert eng.get_state().valve_position["v1"] == pytest.approx(0.55, abs=1e-9)
    r = run(eng, 1.5)
    assert r.signals["v1.zso"] is True


def test_commands_persist_between_steps() -> None:
    eng = engine(water_plant())
    run(eng, 3.0, {"v1.open_cmd": True})
    assert eng.get_state().valve_position["v1"] == 1.0  # sin reenviar la orden
    run(eng, 3.0, {"v1.open_cmd": False})
    assert eng.get_state().valve_position["v1"] == 0.0


def test_fail_safe_on_supply_loss() -> None:
    eng = engine(water_plant())
    run(eng, 3.0, {"v1.open_cmd": True})
    eng.set_actuator_supply(False)
    r = run(eng, 3.0)
    assert eng.get_state().valve_position["v1"] == 0.0  # fail_position = closed
    assert any(e.code == "supply_lost" for e in r.events)
    eng.set_actuator_supply(True)
    run(eng, 3.0)
    assert eng.get_state().valve_position["v1"] == 1.0  # recupera la orden vigente


def test_fail_last_holds_position() -> None:
    plant = water_plant()
    plant["components"][1] = valve(
        "v1", "water", actuation="on_off", stroke_time_s=2.0, fail_position="last"
    )
    eng = engine(plant)
    run(eng, 1.0, {"v1.open_cmd": True})
    pos = eng.get_state().valve_position["v1"]
    eng.set_actuator_supply(False)
    run(eng, 2.0)
    assert eng.get_state().valve_position["v1"] == pos


def test_level_switches_follow_the_level() -> None:
    eng = engine(water_plant())
    r = run(eng, 0.5)
    assert r.signals["ta.lsh"] is False and r.signals["ta.lsl"] is False
    assert r.signals["tb.lsll"] is True and r.signals["tb.lsl"] is True


# --- gas -------------------------------------------------------------------------------------
def test_gas_closed_valve_keeps_pressures() -> None:
    eng = engine(gas_plant())
    r = run(eng, 5.0)
    assert r.process["ga"]["pressure"] == pytest.approx(800_000.0)
    assert r.process["v2"]["mass_flow"] == 0.0


def test_gas_mass_conserved_and_pressures_equalize() -> None:
    eng = engine(gas_plant())
    start = total_h2_kg(eng)
    r = run(eng, 60.0, {"v2.open_cmd": True})
    assert total_h2_kg(eng) == pytest.approx(start, rel=1e-12)
    pa, pb = r.process["ga"]["pressure"], r.process["gb"]["pressure"]
    assert pa == pytest.approx(pb, rel=1e-3)
    # equilibrio isotermo: n_total·R·T/V_total
    n_tot = ideal_gas_moles(800_000, 0.05, 293.15) + ideal_gas_moles(200_000, 0.1, 293.15)
    assert pa == pytest.approx(n_tot * 8.314462618 * 293.15 / 0.15, rel=1e-3)


def test_gas_never_crosses_equilibrium_or_goes_negative() -> None:
    eng = engine(gas_plant(), max_substep_s=0.5, max_dt_s=1.0)
    for i in range(400):
        r = eng.step(1.0, {"v2.open_cmd": True} if i == 0 else None)
        assert r.process["ga"]["pressure"] >= r.process["gb"]["pressure"] - 1e-6
        assert r.process["gb"]["pressure"] > 0


def test_gas_vents_to_atmosphere_and_stops_at_ambient() -> None:
    plant = gas_plant()
    plant["components"] = plant["components"][:2]
    plant["connections"] = plant["connections"][:1]
    eng = engine(plant)
    start = total_h2_kg(eng)
    r = run(eng, 200.0, {"v2.open_cmd": True})
    assert r.process["ga"]["pressure"] == pytest.approx(101_325.0, rel=1e-3)
    assert eng.get_state().released_to_atmosphere["v2"] > 0
    assert total_h2_kg(eng) == pytest.approx(start, rel=1e-12)


def test_relief_valve_clamps_pressure_and_counts_vented_mass() -> None:
    plant = gas_plant()
    plant["components"][0] = gas_tank(
        "ga",
        "h2",
        volume_m3=0.05,
        initial_pressure_pa=2_000_000.0,
        max_working_pressure_pa=2_000_000.0,
        relief_set_pa=2_100_000.0,
        burst_pa=3_000_000.0,
    )
    plant["components"][2] = gas_tank("gb", "h2", volume_m3=0.001, initial_pressure_pa=100_000.0)
    eng = engine(plant)
    start = total_h2_kg(eng)
    events: list[Any] = []
    peak = 0.0
    for i in range(400):
        r = eng.step(DT, {"v2.open_cmd": True} if i == 0 else None)
        events += r.events
        peak = max(peak, r.process["gb"]["pressure"])
    assert peak <= 1_100_000.0 * (1 + 1e-9)  # tarado de alivio de gb
    assert peak > 1_000_000.0  # llegó a trabajar contra el alivio
    assert eng.get_state().vented_kg["gb"] > 0
    assert any(e.code == "relief_open" and e.component_id == "gb" for e in events)
    assert total_h2_kg(eng) == pytest.approx(start, rel=1e-12)


def test_gas_pressure_switch_signals() -> None:
    eng = engine(gas_plant(p_a=900_000.0))
    r = run(eng, 0.3)
    assert r.signals["ga.psh"] is True  # 9 bar >= psh_pa (8 bar)
    assert r.signals["gb.psl"] is False  # 2 bar > psl 1,5 bar


# --- sensores y señales ----------------------------------------------------------------------
def sensored_water() -> dict[str, Any]:
    return water_plant(
        sensors=[
            sensor("lt_a", "LT", "ta", range_min=0.0, range_max=2.0),
            sensor("ft_1", "FT", "v1", range_min=0.0, range_max=0.01),
            sensor("zt_1", "ZT", "v1", range_min=0.0, range_max=1.0),
            sensor("pdt_1", "PDT", "v1", range_min=0.0, range_max=50_000.0),
            sensor("ft_c1", "FT", "c1", range_min=0.0, range_max=0.01),
        ],
        digital_sensors=[
            {
                "id": "lsh_b",
                "name": "LSH b",
                "kind": "LSH",
                "target": "tb",
                "setpoint": 0.2,
                "hysteresis": 0.05,
            },
            {"id": "pb_open", "name": "Abrir", "kind": "PB"},
        ],
    )


def test_analog_sensors_read_the_process() -> None:
    eng = engine(sensored_water())
    r = run(eng, 4.0, {"v1.open_cmd": True})
    assert r.analog["lt_a"].value == pytest.approx(r.process["ta"]["level"])
    assert r.signals["lt_a"] == r.analog["lt_a"].value
    assert (
        r.analog["ft_1"].value == pytest.approx(r.process["v1"]["flow"])
        and r.process["v1"]["flow"] > 0
    )
    assert r.analog["ft_c1"].value == pytest.approx(r.analog["ft_1"].value)
    assert r.analog["zt_1"].value == pytest.approx(1.0)
    assert r.analog["pdt_1"].value == pytest.approx(r.process["v1"]["differential_pressure"])


def test_digital_sensor_and_operator_input() -> None:
    eng = engine(sensored_water())
    assert run(eng, 0.2).signals["lsh_b"] is False and run(eng, 0.1).signals["pb_open"] is False
    assert run(eng, 0.1, {"pb_open": True}).signals["pb_open"] is True
    r = run(eng, 400.0, {"v1.open_cmd": True})
    assert r.signals["lsh_b"] is True  # nivel de tb > 0,2 m


def test_forcing_and_line_fault_flow_through_the_engine() -> None:
    eng = engine(sensored_water())
    eng.measurements.set_simulated("lt_a", 1.9)
    assert run(eng, 0.5).analog["lt_a"].value == pytest.approx(1.9)
    eng.measurements.set_simulated("lt_a", None)
    eng.measurements.set_line_fault("lt_a", "open_circuit")
    r = run(eng, 0.5)
    assert r.analog["lt_a"].value is None and r.signals["lt_a"] is None
    eng.digital.set_forced("lsh_b", True)
    assert run(eng, 0.2).signals["lsh_b"] is True


def test_invalid_inputs_are_rejected_without_side_effects() -> None:
    eng = engine(sensored_water())
    for bad in (
        {"v1.open_cmd": 1.0},
        {"nada": True},
        {"pb_open": 1.0},
        {"v1.zso": True},  # una señal feedback no se puede escribir
    ):
        with pytest.raises(SimulationError):
            eng.step(DT, bad)
    assert eng.get_state().commands["v1.open_cmd"] is False
    assert eng.get_state().time_s == 0.0
    plant = water_plant()
    plant["components"][1] = valve("v1", "water", actuation="proportional")
    eng2 = engine(plant)
    for bad in ({"v1.position_sp": math.nan}, {"v1.position_sp": True}, {"v1.open_cmd": True}):
        with pytest.raises(SimulationError):
            eng2.step(DT, bad)


def test_all_feedback_signals_are_published() -> None:
    plant = Plant.model_validate(sensored_water())
    eng = SimulationEngine()
    eng.load_model(plant)
    eng.start()
    r = eng.step(DT)
    expected = (
        {s.id for c in plant.components for s in c.signals() if s.direction == "feedback"}
        | {s.id for s in plant.sensors}
        | {s.id for s in plant.digital_sensors}
    )
    assert expected <= set(r.signals)


# --- reproducibilidad y métricas -------------------------------------------------------------
def noisy_plant() -> dict[str, Any]:
    plant = water_plant()
    plant["sensors"] = [sensor("lt_a", "LT", "ta", range_min=0.0, range_max=2.0, noise_std=0.01)]
    return plant


def trace(seed: int) -> list[float | None]:
    eng = engine(noisy_plant(), seed=seed)
    return [
        eng.step(DT, {"v1.open_cmd": True} if i == 0 else None).analog["lt_a"].value
        for i in range(200)
    ]


def test_same_seed_same_results_and_different_seed_differs() -> None:
    assert trace(3) == trace(3)
    assert trace(3) != trace(4)


def test_reset_replays_identically() -> None:
    eng = engine(noisy_plant(), seed=5)
    first = [
        eng.step(DT, {"v1.open_cmd": True} if i == 0 else None).analog["lt_a"].value
        for i in range(50)
    ]
    eng.reset()
    eng.start()
    second = [
        eng.step(DT, {"v1.open_cmd": True} if i == 0 else None).analog["lt_a"].value
        for i in range(50)
    ]
    assert first == second


def test_substepping_does_not_change_the_result_much() -> None:
    def final_level(sub: float) -> float:
        eng = engine(water_plant(), max_substep_s=sub)
        return run(eng, 20.0, {"v1.open_cmd": True}).process["tb"]["level"]

    assert final_level(0.1) == pytest.approx(final_level(0.01), rel=0.02)


def test_metrics_use_injected_clock() -> None:
    ticks = iter([10.0, 10.5, 20.0, 20.5])
    eng = SimulationEngine(clock=lambda: next(ticks))
    eng.load_model(Plant.model_validate(water_plant()))
    eng.start()
    m = eng.step(0.1).metrics
    assert m.compute_time_s == pytest.approx(0.5) and m.substeps == 2
    assert m.realtime_factor == pytest.approx(0.1 / 0.5)


def test_time_accumulates() -> None:
    eng = engine(water_plant())
    run(eng, 2.0)
    assert eng.get_state().time_s == pytest.approx(2.0)


# --- varias entradas y salidas por depósito ---------------------------------------------------
def big_valve(vid: str, fluid: str, kv: float = 40.0) -> dict[str, Any]:
    return valve(vid, fluid, actuation="on_off", kv_max_m3h=kv, stroke_time_s=0.5)


def wtank(tid: str, level: float, area: float = 1.0) -> dict[str, Any]:
    return water_tank(
        tid,
        cross_section_area_m2=area,
        height_m=3.0,
        initial_level_m=level,
        lsll_m=0.1,
        lsl_m=0.3,
        lsh_m=2.5,
        lshh_m=2.8,
    )


def two_outlets_water() -> dict[str, Any]:
    return {
        "components": [
            wtank("ta", 2.0),
            big_valve("v1", "water"),
            wtank("tb", 0.0),
            big_valve("v2", "water"),
            wtank("tc", 0.5),
        ],
        "connections": [
            conn("c1", "ta", "v1"),
            conn("c2", "v1", "tb"),
            conn("c3", "ta", "v2"),
            conn("c4", "v2", "tc"),
        ],
        "sensors": [
            sensor("ft1", "FT", "c1", range_min=0.0, range_max=0.05),
            sensor("ft2", "FT", "c3", range_min=0.0, range_max=0.05),
        ],
    }


def test_tank_with_two_outlets_conserves_and_equalizes() -> None:
    eng = engine(two_outlets_water())
    start = total_water(eng)
    opened = {"v1.open_cmd": True, "v2.open_cmd": True}
    for i in range(8000):
        r = eng.step(DT, opened if i == 0 else None)
        la, lb, lc = (r.process[t]["level"] for t in ("ta", "tb", "tc"))
        # principio del máximo: ningún nivel sale del rango inicial [0, 2] m
        # (tc puede superar un instante a ta: el flujo por la válvula se invierte, es físico)
        assert all(-1e-9 <= x <= 2.0 + 1e-9 for x in (la, lb, lc))
    assert total_water(eng) == pytest.approx(start, rel=1e-12)
    la, lb, lc = (r.process[t]["level"] for t in ("ta", "tb", "tc"))
    assert la == pytest.approx(lb, abs=1e-2) and la == pytest.approx(lc, abs=1e-2)
    assert la == pytest.approx((2.0 + 0.0 + 0.5) / 3, abs=1e-2)


def test_each_connection_reports_its_own_valve_flow() -> None:
    eng = engine(two_outlets_water())
    r = run(eng, 5.0, {"v1.open_cmd": True})  # solo v1 abierta
    assert (
        r.analog["ft1"].value == pytest.approx(r.process["v1"]["flow"])
        and r.process["v1"]["flow"] > 0
    )
    assert r.analog["ft2"].value == 0.0
    r = run(eng, 5.0, {"v2.open_cmd": True})
    assert r.analog["ft2"].value is not None and r.analog["ft2"].value > 0


def test_tank_with_two_inlets_receives_both() -> None:
    plant = {
        "components": [
            wtank("ta", 2.0),
            big_valve("v1", "water"),
            wtank("tc", 0.0),
            wtank("tb", 2.0),
            big_valve("v2", "water"),
        ],
        "connections": [
            conn("c1", "ta", "v1"),
            conn("c2", "v1", "tc"),
            conn("c3", "tb", "v2"),
            conn("c4", "v2", "tc"),
        ],
    }
    eng = engine(plant)
    start = total_water(eng)
    r = run(eng, 10.0, {"v1.open_cmd": True, "v2.open_cmd": True})
    assert r.process["v1"]["flow"] > 0 and r.process["v2"]["flow"] > 0
    assert total_water(eng) == pytest.approx(start, rel=1e-12)
    levels = [eng.step(DT).process["tc"]["level"] for _ in range(3000)]
    assert all(a <= 2.0 + 1e-9 for a in levels)  # nunca supera a los orígenes


def test_two_drains_share_the_contents_of_a_small_tank() -> None:
    plant = {
        "components": [
            wtank("ta", 0.05, area=0.1),
            big_valve("v1", "water", 400.0),
            big_valve("v2", "water", 400.0),
        ],
        "connections": [conn("c1", "ta", "v1"), conn("c2", "ta", "v2")],
    }
    eng = engine(plant)
    start = total_water(eng)
    for i in range(200):
        r = eng.step(DT, {"v1.open_cmd": True, "v2.open_cmd": True} if i == 0 else None)
        assert r.process["ta"]["level"] >= 0.0
    s = eng.get_state()
    assert s.water_volume_m3["ta"] == pytest.approx(0.0, abs=1e-9)
    assert s.released_to_atmosphere["v1"] + s.released_to_atmosphere["v2"] == pytest.approx(start)
    assert total_water(eng) == pytest.approx(start, rel=1e-12)


def two_outlets_gas() -> dict[str, Any]:
    return {
        "components": [
            gas_tank("ga", "h2", volume_m3=0.05, initial_pressure_pa=800_000.0),
            big_valve("v1", "h2", 4.0),
            gas_tank("gb", "h2", volume_m3=0.1, initial_pressure_pa=200_000.0),
            big_valve("v2", "h2", 4.0),
            gas_tank("gc", "h2", volume_m3=0.02, initial_pressure_pa=150_000.0),
        ],
        "connections": [
            conn("c1", "ga", "v1"),
            conn("c2", "v1", "gb"),
            conn("c3", "ga", "v2"),
            conn("c4", "v2", "gc"),
        ],
    }


def test_gas_tank_with_two_outlets_conserves_mass_and_equalizes() -> None:
    eng = engine(two_outlets_gas(), max_substep_s=0.5)
    start = total_h2_kg(eng)
    opened = {"v1.open_cmd": True, "v2.open_cmd": True}
    for i in range(600):
        r = eng.step(1.0, opened if i == 0 else None)
        pa, pb, pc = (r.process[t]["pressure"] for t in ("ga", "gb", "gc"))
        # principio del máximo: ninguna presión sale del rango inicial [150, 800] kPa
        assert all(150_000.0 - 1e-6 <= p <= 800_000.0 + 1e-6 for p in (pa, pb, pc))
    assert total_h2_kg(eng) == pytest.approx(start, rel=1e-12)
    assert pa == pytest.approx(pb, rel=2e-3) and pa == pytest.approx(pc, rel=2e-3)


def test_gas_pass_through_tank_with_inlet_and_outlet() -> None:
    plant = {
        "components": [
            gas_tank("g_in", "h2", volume_m3=0.1, initial_pressure_pa=900_000.0),
            big_valve("v1", "h2", 4.0),
            gas_tank("g_mid", "h2", volume_m3=0.01, initial_pressure_pa=200_000.0),
            big_valve("v2", "h2", 4.0),
            gas_tank("g_out", "h2", volume_m3=0.1, initial_pressure_pa=100_000.0),
        ],
        "connections": [
            conn("c1", "g_in", "v1"),
            conn("c2", "v1", "g_mid"),
            conn("c3", "g_mid", "v2"),
            conn("c4", "v2", "g_out"),
        ],
    }
    eng = engine(plant, max_substep_s=0.5)
    start = total_h2_kg(eng)
    for i in range(400):
        r = eng.step(1.0, {"v1.open_cmd": True, "v2.open_cmd": True} if i == 0 else None)
        p_in, p_mid, p_out = (r.process[t]["pressure"] for t in ("g_in", "g_mid", "g_out"))
        assert all(100_000.0 - 1e-6 <= p <= 900_000.0 + 1e-6 for p in (p_in, p_mid, p_out))
    assert total_h2_kg(eng) == pytest.approx(start, rel=1e-12)
    assert p_in == pytest.approx(p_out, rel=5e-3)


def test_two_vents_share_a_small_gas_tank() -> None:
    plant = {
        "components": [
            gas_tank("ga", "h2", volume_m3=0.001, initial_pressure_pa=900_000.0),
            big_valve("v1", "h2", 100.0),
            big_valve("v2", "h2", 100.0),
        ],
        "connections": [conn("c1", "ga", "v1"), conn("c2", "ga", "v2")],
    }
    eng = engine(plant)
    start = total_h2_kg(eng)
    for i in range(300):
        r = eng.step(DT, {"v1.open_cmd": True, "v2.open_cmd": True} if i == 0 else None)
        assert r.process["ga"]["pressure"] >= 101_325.0 * (1 - 1e-9)
    assert r.process["ga"]["pressure"] == pytest.approx(101_325.0, rel=1e-3)
    assert total_h2_kg(eng) == pytest.approx(start, rel=1e-12)
