from typing import Any

from app.domain.plant import Plant, validate_plant
from tests.conftest import gas_tank, valve, water_tank


def plant(components: list[dict[str, Any]], connections: list[dict[str, str]]) -> Plant:
    return Plant.model_validate({"components": components, "connections": connections})


def codes(p: Plant) -> set[str]:
    return {i.code for i in validate_plant(p).issues}


def conn(cid: str, s: str, t: str) -> dict[str, str]:
    return {"id": cid, "source": s, "target": t}


def test_valid_water_line() -> None:
    p = plant(
        [water_tank("tank_a"), valve("v_01"), water_tank("tank_b")],
        [conn("c1", "tank_a.outlet", "v_01.inlet"), conn("c2", "v_01.outlet", "tank_b.inlet")],
    )
    assert validate_plant(p).valid


def test_valid_h2_line() -> None:
    p = plant(
        [gas_tank("h2_a"), valve("v_h2", "h2"), gas_tank("h2_b")],
        [conn("c1", "h2_a.outlet", "v_h2.inlet"), conn("c2", "v_h2.outlet", "h2_b.inlet")],
    )
    assert validate_plant(p).valid


def test_h2_and_air_cannot_mix() -> None:
    p = plant(
        [gas_tank("h2_a"), gas_tank("air_a", "air")], [conn("c1", "h2_a.outlet", "air_a.inlet")]
    )
    assert "fluid_mismatch" in codes(p)


def test_water_valve_on_gas_tank_rejected() -> None:
    p = plant([gas_tank("h2_a"), valve("v_w", "water")], [conn("c1", "h2_a.outlet", "v_w.inlet")])
    assert "fluid_mismatch" in codes(p)


def test_orphan_component() -> None:
    assert codes(plant([water_tank("tank_a")], [])) == {"orphan_component"}


def test_duplicate_ids() -> None:
    p = plant([water_tank("t1"), water_tank("t1")], [])
    assert "duplicate_component_id" in codes(p)


def test_unknown_component_and_self_and_direction() -> None:
    comps = [water_tank("t1"), water_tank("t2")]
    assert "unknown_component" in codes(plant(comps, [conn("c1", "t1.outlet", "zz.inlet")]))
    assert "self_connection" in codes(plant(comps, [conn("c1", "t1.outlet", "t1.inlet")]))
    assert "wrong_direction" in codes(plant(comps, [conn("c1", "t1.inlet", "t2.outlet")]))


def test_valve_port_used_twice_is_rejected() -> None:
    comps = [valve("v1", "water"), water_tank("t2"), water_tank("t3")]
    p = plant(comps, [conn("c1", "v1.outlet", "t2.inlet"), conn("c2", "v1.outlet", "t3.inlet")])
    assert "port_already_connected" in codes(p)


def test_tank_admits_several_connections_per_port() -> None:
    comps = [
        water_tank("t1"),
        valve("v1", "water"),
        valve("v2", "water"),
        water_tank("t2"),
        water_tank("t3"),
    ]
    conns = [
        conn("c1", "t1.outlet", "v1.inlet"),
        conn("c2", "v1.outlet", "t2.inlet"),
        conn("c3", "t1.outlet", "v2.inlet"),  # segunda salida del mismo depósito
        conn("c4", "v2.outlet", "t3.inlet"),
    ]
    assert not codes(plant(comps, conns)) & {"port_already_connected", "orphan_component"}
    inlets = conns + [conn("c5", "v1.outlet", "t3.inlet")]
    assert "port_already_connected" in codes(plant(comps, inlets))  # la válvula sigue con una


def test_tank_with_two_inlets() -> None:
    comps = [
        water_tank("t1"),
        water_tank("t2"),
        valve("v1", "water"),
        valve("v2", "water"),
        water_tank("t3"),
    ]
    conns = [
        conn("c1", "t1.outlet", "v1.inlet"),
        conn("c2", "v1.outlet", "t3.inlet"),
        conn("c3", "t2.outlet", "v2.inlet"),
        conn("c4", "v2.outlet", "t3.inlet"),
    ]
    assert not codes(plant(comps, conns)) & {"port_already_connected"}


def test_duplicate_connection_id() -> None:
    comps = [water_tank("t1"), water_tank("t2"), water_tank("t3")]
    p = plant(comps, [conn("c1", "t1.outlet", "t2.inlet"), conn("c1", "t2.outlet", "t3.inlet")])
    assert "duplicate_connection_id" in codes(p)


def with_sensors(
    sensors: list[dict[str, Any]], components: list[dict[str, Any]] | None = None
) -> Plant:
    return Plant.model_validate(
        {
            "components": components if components is not None else [gas_tank("h2_01")],
            "connections": [],
            "sensors": sensors,
        }
    )


def issue_codes(p: Plant) -> set[str]:
    return {i.code for i in validate_plant(p).issues}


def test_sensor_valid_on_gas_tank() -> None:
    from tests.conftest import sensor

    p = with_sensors([sensor()])
    assert "unknown_target" not in issue_codes(p) and "unsupported_variable" not in issue_codes(p)


def test_sensor_unknown_target() -> None:
    from tests.conftest import sensor

    assert "unknown_target" in issue_codes(with_sensors([sensor(target="nada")]))


def test_sensor_unsupported_variable() -> None:
    from tests.conftest import sensor

    # LT (nivel) sobre un depósito de gas no es medible
    p = with_sensors([sensor("lt_1", "LT", "h2_01", range_max=2.0)])
    assert "unsupported_variable" in issue_codes(p)
    # TT sobre un depósito de agua: no hay modelo térmico del agua
    q = with_sensors(
        [sensor("tt_1", "TT", "t1", range_min=250.0, range_max=400.0)], [water_tank("t1")]
    )
    assert "unsupported_variable" in issue_codes(q)


def test_flow_on_connection_and_valve() -> None:
    from tests.conftest import sensor

    comps = [water_tank("ta"), valve("v1"), water_tank("tb")]
    p = Plant.model_validate(
        {
            "components": comps,
            "connections": [
                conn("c1", "ta.outlet", "v1.inlet"),
                conn("c2", "v1.outlet", "tb.inlet"),
            ],
            "sensors": [
                sensor("ft_1", "FT", "c1", range_min=0.0, range_max=0.01),
                sensor("ft_2", "FT", "v1", range_min=0.0, range_max=0.01),
                sensor("zt_1", "ZT", "v1", range_min=0.0, range_max=1.0),
                sensor("pdt_1", "PDT", "v1", range_min=0.0, range_max=500_000.0),
            ],
        }
    )
    assert validate_plant(p).valid


def test_duplicate_sensor_and_id_conflict() -> None:
    from tests.conftest import sensor

    dup = with_sensors([sensor("a1"), sensor("a1")])
    assert "duplicate_sensor_id" in issue_codes(dup)
    clash = with_sensors([sensor("h2_01")])  # mismo id que el componente
    assert "id_conflict" in issue_codes(clash)


def test_range_warning_does_not_invalidate() -> None:
    from tests.conftest import sensor

    comps = [gas_tank("h2_01")]
    p = with_sensors([sensor(range_max=500_000.0)], comps)  # por debajo de la presión de trabajo
    rep = validate_plant(p)
    warnings = [i for i in rep.issues if i.severity == "warning"]
    assert [w.code for w in warnings if w.code != "orphan_component"] == ["range_may_clip"]
    assert not any(i.code == "range_may_clip" for i in rep.issues if i.severity == "error")


def test_tt_range_must_contain_tank_temperature() -> None:
    from tests.conftest import sensor

    p = with_sensors([sensor("tt_1", "TT", "h2_01", range_min=300.0, range_max=400.0)])
    assert "range_may_clip" in issue_codes(p)  # 293.15 K queda fuera de escala
