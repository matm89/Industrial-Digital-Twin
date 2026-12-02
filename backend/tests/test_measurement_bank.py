import math

import pytest

from app.domain.measurement import MeasurementBank
from app.domain.sensors import Sensor
from tests.conftest import mft, sensor

PT = Sensor(**sensor(noise_std=500.0, time_constant_s=2.0))
MF = Sensor(**mft(noise_std=1e-6))
VALUES = {"h2_01": {"pressure": 300_000.0}, "v_h2": {"mass_flow": 5e-4}}


def run(bank: MeasurementBank, n: int = 20) -> list[tuple[float | None, float | None]]:
    out = []
    for _ in range(n):
        r = bank.step(VALUES, 0.1)
        out.append((r["pt_101"].value, r["mft_101"].value))
    return out


def test_same_seed_same_series() -> None:
    assert run(MeasurementBank([PT, MF], seed=7)) == run(MeasurementBank([PT, MF], seed=7))


def test_different_seed_different_noise() -> None:
    assert run(MeasurementBank([PT, MF], seed=7)) != run(MeasurementBank([PT, MF], seed=8))


def test_noise_independent_of_other_sensors() -> None:
    alone = MeasurementBank([PT], seed=3)
    with_other = MeasurementBank([MF, PT], seed=3)
    a = [alone.step(VALUES, 0.1)["pt_101"].value for _ in range(10)]
    b = [with_other.step(VALUES, 0.1)["pt_101"].value for _ in range(10)]
    assert a == b


def test_reset_restarts_sequence() -> None:
    bank = MeasurementBank([PT, MF], seed=1)
    first = run(bank)
    bank.reset()
    assert run(bank) == first


def test_noise_statistics() -> None:
    s = Sensor(**sensor(noise_std=100.0))
    bank = MeasurementBank([s], seed=5)
    xs = [bank.step(VALUES, 0.1)["pt_101"].value for _ in range(2000)]
    vals = [x for x in xs if x is not None]
    mean = sum(vals) / len(vals)
    std = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
    assert mean == pytest.approx(300_000.0, abs=10)
    assert std == pytest.approx(100.0, rel=0.1)


def test_missing_process_value_is_bad_not_stale() -> None:
    bank = MeasurementBank([PT], seed=0)
    bank.step(VALUES, 0.1)
    r = bank.step({}, 0.1)["pt_101"]
    assert r.value is None and r.quality == "bad" and r.diagnostic == "no_process_value"


def test_non_finite_process_value_is_bad() -> None:
    bank = MeasurementBank([PT], seed=0)
    r = bank.step({"h2_01": {"pressure": math.nan}}, 0.1)["pt_101"]
    assert r.quality == "bad" and r.diagnostic == "invalid_process_value"


def test_fault_injection_and_recovery() -> None:
    s = Sensor(**sensor())
    bank = MeasurementBank([s], seed=0)
    assert bank.step({"h2_01": {"pressure": 100_000.0}}, 0.1)["pt_101"].value == 100_000.0
    bank.set_fault("pt_101", "frozen")
    r = bank.step({"h2_01": {"pressure": 900_000.0}}, 0.1)["pt_101"]
    assert r.value == 100_000.0 and r.diagnostic == "frozen"
    bank.set_line_fault("pt_101", "open_circuit")
    assert bank.step({"h2_01": {"pressure": 900_000.0}}, 0.1)["pt_101"].quality == "bad"
    bank.set_line_fault("pt_101", "none")
    bank.set_fault("pt_101", "none")
    assert bank.step({"h2_01": {"pressure": 900_000.0}}, 0.1)["pt_101"].value == 900_000.0


def test_duplicate_ids_and_bad_dt() -> None:
    with pytest.raises(ValueError):
        MeasurementBank([PT, PT])
    with pytest.raises(ValueError):
        MeasurementBank([PT]).step(VALUES, 0.0)
