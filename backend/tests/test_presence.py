"""Cierre del ejecutable al cerrar la última pestaña del navegador."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.presence import ClientPresence


def run(coro: object) -> None:
    asyncio.run(coro)  # type: ignore[arg-type]


def test_closes_after_grace_when_last_tab_closes() -> None:
    calls: list[int] = []

    async def scenario() -> None:
        p = ClientPresence(grace_s=0.05, on_idle=lambda: calls.append(1))
        p.open("a")
        p.open("b")
        p.close("a")
        await asyncio.sleep(0.1)
        assert calls == [] and p.clients == 1  # aún queda una pestaña
        p.close("b")
        assert p.closing
        await asyncio.sleep(0.1)
        assert calls == [1] and not p.closing

    run(scenario())


def test_reload_within_grace_cancels_the_exit() -> None:
    calls: list[int] = []

    async def scenario() -> None:
        p = ClientPresence(grace_s=0.05, on_idle=lambda: calls.append(1))
        p.open("a")
        p.close("a")
        p.open("a2")  # recarga: la página nueva se anuncia enseguida
        await asyncio.sleep(0.1)
        assert calls == [] and not p.closing

    run(scenario())


def test_without_on_idle_only_counts() -> None:
    async def scenario() -> None:
        p = ClientPresence(grace_s=0.01)
        p.open("a")
        p.close("a")
        assert not p.closing and p.clients == 0

    run(scenario())


def test_unknown_close_before_any_tab_still_schedules_exit_once() -> None:
    calls: list[int] = []

    async def scenario() -> None:
        p = ClientPresence(grace_s=0.02, on_idle=lambda: calls.append(1))
        p.close("x")
        p.close("y")  # no se programa dos veces
        await asyncio.sleep(0.06)
        assert calls == [1]

    run(scenario())


def test_grace_must_be_positive() -> None:
    with pytest.raises(ValueError):
        ClientPresence(grace_s=0)


def test_session_api(client: TestClient) -> None:
    assert client.get("/api/v1/session").json() == {
        "clients": 0,
        "exit_on_close": False,  # sin lanzador del ejecutable no se cierra nada
        "closing": False,
    }
    assert client.post("/api/v1/session/clients/tab-1").status_code == 204
    assert client.get("/api/v1/session").json()["clients"] == 1
    assert client.post("/api/v1/session/clients/tab-1/close").status_code == 204
    assert client.get("/api/v1/session").json()["clients"] == 0
    assert client.post("/api/v1/session/clients/bad%20id").status_code == 422


def test_session_api_triggers_exit_through_on_idle(client: TestClient) -> None:
    calls: list[int] = []
    presence = client.app.state.presence  # type: ignore[attr-defined]
    presence.grace_s = 0.01
    presence.on_idle = lambda: calls.append(1)
    client.post("/api/v1/session/clients/t1")
    client.post("/api/v1/session/clients/t1/close")
    assert client.get("/api/v1/session").json()["closing"] is True
    # el temporizador corre en el bucle del TestClient: se da tiempo y se fuerza una vuelta
    import time

    time.sleep(0.05)
    client.get("/api/v1/session")
    assert calls == [1]
