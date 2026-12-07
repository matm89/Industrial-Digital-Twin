"""Contraseñas OPC UA por servidor y usuario: almacén, API y uso al conectar."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.plc.config import OpcUaSettings
from app.plc.credentials import (
    CredentialStoreUnavailable,
    KeyringCredentialStore,
    MemoryCredentialStore,
    credential_key,
)
from app.plc.manager import PlcManagerError, opcua_password
from tests.test_plc_api import manager, setup_plant_and_mapping

P = "/api/v1/plc"
C = f"{P}/credentials/opcua"
URL_A = "opc.tcp://torruspc:48450/test"
URL_B = "opc.tcp://192.168.0.10:4840"


def test_memory_store_is_per_server_and_user() -> None:
    store = MemoryCredentialStore()
    store.set(URL_A, "admin", "a")
    store.set(URL_B, "admin", "b")
    store.set(URL_A, "otro", "c")
    assert store.get(URL_A, "admin") == "a"
    assert store.get(URL_B, "admin") == "b"
    assert store.get(URL_A, "otro") == "c"
    assert store.delete(URL_A, "admin") is True
    assert store.delete(URL_A, "admin") is False
    assert store.get(URL_A, "admin") is None
    assert credential_key(f" {URL_A} ", "admin") == f"admin@{URL_A}"


def test_keyring_store_without_backend_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    import keyring
    from keyring.backends import fail

    monkeypatch.setattr(keyring, "get_keyring", lambda: fail.Keyring())
    with pytest.raises(CredentialStoreUnavailable):
        KeyringCredentialStore().get(URL_A, "admin")


def test_keyring_store_uses_service_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    import keyring
    from keyring.backend import KeyringBackend
    from keyring.errors import PasswordDeleteError

    class Fake(KeyringBackend):
        priority = 1  # type: ignore[assignment]

        def __init__(self) -> None:
            self.items: dict[tuple[str, str], str] = {}

        def get_password(self, service: str, username: str) -> str | None:
            return self.items.get((service, username))

        def set_password(self, service: str, username: str, password: str) -> None:
            self.items[(service, username)] = password

        def delete_password(self, service: str, username: str) -> None:
            if self.items.pop((service, username), None) is None:
                raise PasswordDeleteError("no existe")

    fake = Fake()
    monkeypatch.setattr(keyring, "get_keyring", lambda: fake)
    monkeypatch.setattr(keyring, "get_password", fake.get_password)
    monkeypatch.setattr(keyring, "set_password", fake.set_password)
    monkeypatch.setattr(keyring, "delete_password", fake.delete_password)
    store = KeyringCredentialStore("svc")
    store.set(URL_A, "admin", "secreto")
    assert fake.items == {("svc", f"admin@{URL_A}"): "secreto"}
    assert store.get(URL_A, "admin") == "secreto"
    assert store.delete(URL_A, "admin") is True
    assert store.delete(URL_A, "admin") is False


# --- API ---------------------------------------------------------------------------------------
def test_api_saves_changes_and_deletes_without_returning_the_password(client: TestClient) -> None:
    q = {"url": URL_A, "username": "admin"}
    assert client.get(C, params=q).json() == {**q, "stored": False}
    r = client.put(C, json={**q, "password": "s3creto"})
    assert r.status_code == 200 and r.json() == {**q, "stored": True}
    assert "s3creto" not in r.text
    assert client.get(C, params=q).json()["stored"] is True
    assert client.get(C, params={"url": URL_B, "username": "admin"}).json()["stored"] is False
    assert client.put(C, json={**q, "password": "nueva"}).status_code == 200
    assert manager(client).credentials.get(URL_A, "admin") == "nueva"
    assert client.delete(C, params=q).json()["stored"] is False
    assert manager(client).credentials.get(URL_A, "admin") is None
    # la contraseña no aparece en el estado ni en la configuración
    assert "nueva" not in client.get(P).text


@pytest.mark.parametrize(
    "body",
    [
        {"url": "http://x", "username": "a", "password": "p"},
        {"url": URL_A, "username": "", "password": "p"},
        {"url": URL_A, "username": "a", "password": ""},
        {"url": URL_A, "username": "a", "password": "p", "extra": 1},
    ],
)
def test_api_validates_credentials(client: TestClient, body: dict[str, Any]) -> None:
    assert client.put(C, json=body).status_code == 422


def test_api_reports_unavailable_store(client: TestClient) -> None:
    class Broken(MemoryCredentialStore):
        def get(self, url: str, username: str) -> str | None:
            raise CredentialStoreUnavailable("sin almacén")

        def set(self, url: str, username: str, password: str) -> None:
            raise CredentialStoreUnavailable("sin almacén")

    manager(client).credentials = Broken()
    r = client.put(C, json={"url": URL_A, "username": "a", "password": "p"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "credential_store_unavailable"


def test_config_rejects_arbitrary_password_env(client: TestClient) -> None:
    cfg = {"opcua": {"url": URL_A, "username": "admin", "password_env": "GITHUB_TOKEN"}}
    r = client.put(f"{P}/config", json=cfg)
    assert r.status_code == 422 and r.json()["error"]["code"] == "password_env_not_allowed"


# --- al conectar -------------------------------------------------------------------------------
def test_password_resolution() -> None:
    store = MemoryCredentialStore()
    anon = OpcUaSettings(url=URL_A)
    assert opcua_password(anon, {}, store) is None
    user = OpcUaSettings(url=URL_A, username="admin")
    with pytest.raises(PlcManagerError) as exc:
        opcua_password(user, {}, store)
    assert exc.value.code == "missing_credentials" and "Guardar contraseña" in exc.value.message
    store.set(URL_A, "admin", "guardada")
    assert opcua_password(user, {}, store) == "guardada"
    # la guardada gana a la variable
    both = OpcUaSettings(url=URL_A, username="admin", password_env="ITWIN_OPCUA_PW")
    assert opcua_password(both, {"ITWIN_OPCUA_PW": "env"}, store) == "guardada"
    other = OpcUaSettings(url=URL_B, username="admin", password_env="ITWIN_OPCUA_PW")
    assert opcua_password(other, {"ITWIN_OPCUA_PW": "env"}, store) == "env"
    # un plc.json antiguo con otra variable no puede leer el entorno al conectar
    legacy = OpcUaSettings(url=URL_B, username="admin", password_env="GITHUB_TOKEN")
    with pytest.raises(PlcManagerError) as exc:
        opcua_password(legacy, {"GITHUB_TOKEN": "x"}, store)
    assert exc.value.code == "password_env_not_allowed"


def test_connect_uses_the_password_of_that_server(client: TestClient) -> None:
    setup_plant_and_mapping(client)
    m = manager(client)
    m._check_libraries = False  # noqa: SLF001
    seen: list[str | None] = []

    import app.plc.manager as module

    class Spy(module.OpcUaNodes):  # type: ignore[misc,name-defined]
        def __init__(self, url: str, **kw: Any) -> None:
            seen.append(kw.get("password"))
            super().__init__(url, **kw)

        def _open(self) -> None:
            raise RuntimeError("sin servidor")

    original = module.OpcUaNodes
    module.OpcUaNodes = Spy  # type: ignore[misc]
    try:
        cfg = {"opcua": {"url": URL_A, "username": "admin"}}
        assert client.put(f"{P}/config", json=cfg).status_code == 200
        r = client.post(f"{P}/connect")
        assert r.status_code == 422 and r.json()["error"]["code"] == "missing_credentials"
        client.put(C, json={"url": URL_A, "username": "admin", "password": "pw-a"})
        client.put(C, json={"url": URL_B, "username": "admin", "password": "pw-b"})
        r = client.post(f"{P}/connect")
        assert r.status_code == 200, r.text
        assert seen == ["pw-a"]
        client.post(f"{P}/disconnect")
    finally:
        module.OpcUaNodes = original  # type: ignore[misc]
