import os
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

# los tests nunca tocan el almacén de credenciales real del equipo
os.environ["ITWIN_CREDENTIAL_STORE"] = "memory"


def local_client(app: Any) -> TestClient:
    """Cliente como el frontend: host loopback y cabecera anti-CSRF (ver ``app.security``)."""
    return TestClient(app, base_url="http://127.0.0.1", headers={"X-Industrial-Twin": "1"})


@pytest.fixture
def client() -> Iterator[TestClient]:
    with local_client(create_app()) as c:
        yield c


def water_tank(cid: str = "tank_01", /, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "water_tank",
        "id": cid,
        "name": "Depósito agua",
        "cross_section_area_m2": 0.5,
        "height_m": 2.0,
        "initial_level_m": 1.0,
        "lsll_m": 0.1,
        "lsl_m": 0.3,
        "lsh_m": 1.6,
        "lshh_m": 1.9,
    }
    return {**base, **over}


def gas_tank(cid: str = "h2_01", gas: str = "h2", /, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "gas_tank",
        "id": cid,
        "name": "Depósito gas",
        "gas": gas,
        "volume_m3": 0.2,
        "temperature_k": 293.15,
        "initial_pressure_pa": 300_000.0,
        "psl_pa": 150_000.0,
        "psh_pa": 800_000.0,
        "max_working_pressure_pa": 1_000_000.0,
        "relief_set_pa": 1_100_000.0,
        "burst_pa": 2_000_000.0,
    }
    return {**base, **over}


def valve(cid: str = "v_01", fluid: str = "water", /, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "valve",
        "id": cid,
        "name": "Válvula",
        "fluid": fluid,
        "actuation": "proportional",
        "kv_max_m3h": 4.0,
        "stroke_time_s": 10.0,
        "fail_position": "closed",
        "initial_position": 0.0,
    }
    return {**base, **over}


def sensor(
    sid: str = "pt_101", kind: str = "PT", target: str = "h2_01", /, **over: Any
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": sid,
        "name": "Sensor",
        "kind": kind,
        "target": target,
        "range_min": 0.0,
        "range_max": 1_200_000.0,
    }
    return {**base, **over}


def mft(sid: str = "mft_101", target: str = "v_h2", /, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": sid,
        "name": "Caudal másico H2",
        "kind": "MFT",
        "target": target,
        "range_min": 0.0,
        "range_max": 0.001,
    }
    return {**base, **over}
