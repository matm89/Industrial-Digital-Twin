"""Seguridad OPC UA: certificados de cliente, servidores confiados y conexión cifrada.

Contra un servidor asyncua local con Basic256Sha256 (Sign/SignAndEncrypt) y None.
"""

import base64
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("asyncua")

from asyncua import ua  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.serialization import Encoding  # noqa: E402

from app.main import create_app  # noqa: E402
from app.plc.config import OpcUaSettings, PlcConfig  # noqa: E402
from app.plc.credentials import MemoryCredentialStore  # noqa: E402
from app.plc.manager import PlcManagerError, opcua_security  # noqa: E402
from app.plc.memory import PlcCommError  # noqa: E402
from app.plc.opcua_adapter import OpcUaNodes, OpcUaSecurity, list_endpoints  # noqa: E402
from app.plc.pki import (  # noqa: E402
    KEY_SECRET_URL,
    KEY_SECRET_USER,
    ClientCertificateStore,
    PkiError,
    ServerTrustStore,
    certificate_info,
    first_der_certificate,
    generate_self_signed,
    thumbprint,
)
from tests.conftest import local_client  # noqa: E402
from tests.test_opcua_adapter import LocalServer  # noqa: E402


def _pem_key(key: Any, password: bytes | None = None) -> str:
    enc = (
        serialization.BestAvailableEncryption(password)
        if password
        else serialization.NoEncryption()
    )
    pem: bytes = key.private_bytes(Encoding.PEM, serialization.PrivateFormat.PKCS8, enc)
    return pem.decode()


def _pem_cert(der: bytes) -> str:
    b64 = base64.encodebytes(der).decode()
    return f"-----BEGIN CERTIFICATE-----\n{b64}-----END CERTIFICATE-----\n"


# --- PKI ---------------------------------------------------------------------------------------


def test_generated_certificate_is_an_opcua_client_certificate() -> None:
    store = ClientCertificateStore(None, MemoryCredentialStore())
    assert store.info() is None and store.identity() is None
    info = store.generate(application_uri="urn:test:twin", hostnames=["pc1", "10.0.0.5"])
    assert info.application_uri == "urn:test:twin"
    assert set(info.hostnames) == {"pc1", "10.0.0.5"}
    assert info.key_size == 2048 and info.self_signed and not info.expired
    ident = store.identity()
    assert ident is not None and ident.application_uri == "urn:test:twin"
    assert thumbprint(ident.certificate_der) == info.thumbprint_sha256
    assert "private_key_der" not in repr(ident)


def test_private_key_is_encrypted_on_disk_and_secret_in_store(tmp_path: Path) -> None:
    secrets = MemoryCredentialStore()
    store = ClientCertificateStore(tmp_path, secrets)
    info = store.generate()
    key_file = (tmp_path / "pki" / "client_key.pem").read_text()
    assert "ENCRYPTED PRIVATE KEY" in key_file
    assert secrets.get(KEY_SECRET_URL, KEY_SECRET_USER)
    # otra instancia (reinicio) recupera la identidad con el secreto del almacén
    again = ClientCertificateStore(tmp_path, secrets)
    ident = again.identity()
    assert ident is not None and thumbprint(ident.certificate_der) == info.thumbprint_sha256
    # sin el secreto no se puede usar la clave
    secrets.delete(KEY_SECRET_URL, KEY_SECRET_USER)
    with pytest.raises(PkiError, match="almacén"):
        again.identity()
    assert again.delete() is True
    assert again.info() is None and not (tmp_path / "pki" / "client_key.pem").exists()


def test_import_pem_der_and_encrypted_key() -> None:
    der, key = generate_self_signed(
        common_name="X", application_uri="urn:x", hostnames=["h"], days=10, key_size=2048
    )
    store = ClientCertificateStore(None, MemoryCredentialStore())
    assert store.import_pem(_pem_cert(der), _pem_key(key)).application_uri == "urn:x"
    # DER en base64 y clave cifrada con contraseña
    key_der = key.private_bytes(
        Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(b"pw"),
    )
    info = store.import_pem(
        base64.b64encode(der).decode(), base64.b64encode(key_der).decode(), "pw"
    )
    assert info.thumbprint_sha256 == thumbprint(der)
    with pytest.raises(PkiError, match="contraseña"):
        store.import_pem(_pem_cert(der), _pem_key(key, b"pw"), "otra")
    other_der, _ = generate_self_signed(
        common_name="Y", application_uri="urn:y", hostnames=[], days=10, key_size=2048
    )
    with pytest.raises(PkiError, match="no corresponde"):
        store.import_pem(_pem_cert(other_der), _pem_key(key))
    with pytest.raises(PkiError):
        store.import_pem("no es un certificado", _pem_key(key))


def test_first_der_certificate_strips_the_chain() -> None:
    der, _ = generate_self_signed(
        common_name="X", application_uri="urn:x", hostnames=[], days=1, key_size=2048
    )
    assert first_der_certificate(der + der) == der
    with pytest.raises(PkiError):
        first_der_certificate(b"\x01\x02")


def test_trust_store(tmp_path: Path) -> None:
    der, _ = generate_self_signed(
        common_name="srv", application_uri="urn:srv", hostnames=[], days=1, key_size=2048
    )
    store = ServerTrustStore(tmp_path)
    assert not store.is_trusted(der)
    info = store.trust(der)
    assert store.is_trusted(der) and ServerTrustStore(tmp_path).is_trusted(der)
    assert [i.thumbprint_sha256 for i in store.list()] == [info.thumbprint_sha256]
    assert store.untrust(info.thumbprint_sha256) is True
    assert store.untrust(info.thumbprint_sha256) is False
    with pytest.raises(PkiError):
        store.untrust("../../etc")


def test_policy_and_mode_go_together() -> None:
    OpcUaSettings(url="opc.tcp://x", security_policy="Basic256Sha256", security_mode="Sign")
    for policy, mode in (("None", "Sign"), ("Basic256Sha256", "None")):
        with pytest.raises(ValueError, match="política"):
            OpcUaSettings(url="opc.tcp://x", security_policy=policy, security_mode=mode)


def test_security_needs_a_client_certificate() -> None:
    cfg = OpcUaSettings(
        url="opc.tcp://x", security_policy="Basic256Sha256", security_mode="SignAndEncrypt"
    )
    certs = ClientCertificateStore(None, MemoryCredentialStore())
    with pytest.raises(PlcManagerError) as err:
        opcua_security(cfg, certs, ServerTrustStore(None))
    assert err.value.code == "client_certificate_missing"
    assert opcua_security(OpcUaSettings(url="opc.tcp://x"), certs, ServerTrustStore(None)) is None


# --- servidor con seguridad ---------------------------------------------------------------------


class SecureServer(LocalServer):
    def __init__(self, tmp: Path) -> None:
        super().__init__()
        der, key = generate_self_signed(
            common_name="srv", application_uri="urn:freeopcua:python:server",
            hostnames=["127.0.0.1"], days=10, key_size=2048,
        )  # fmt: skip
        self.cert_der = der
        (tmp / "srv.der").write_bytes(der)
        (tmp / "srv.pem").write_text(_pem_key(key))
        self.server.load_certificate(str(tmp / "srv.der"))
        self.server.load_private_key(str(tmp / "srv.pem"))
        self.server.set_security_policy(
            [
                ua.SecurityPolicyType.NoSecurity,
                ua.SecurityPolicyType.Basic256Sha256_Sign,
                ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt,
            ]
        )


@pytest.fixture
def secure(tmp_path: Path) -> Iterator[SecureServer]:
    srv = SecureServer(tmp_path)
    srv.start()
    yield srv
    srv.stop()


def _client_identity() -> Any:
    store = ClientCertificateStore(None, MemoryCredentialStore())
    store.generate()
    return store.identity()


def test_list_endpoints_shows_policies_and_certificate(secure: SecureServer) -> None:
    eps = list_endpoints(secure.url, is_trusted=lambda der: False)
    pairs = {(e.security_policy, e.security_mode) for e in eps}
    assert pairs == {
        ("None", "None"),
        ("Basic256Sha256", "Sign"),
        ("Basic256Sha256", "SignAndEncrypt"),
    }
    enc = next(e for e in eps if e.security_mode == "SignAndEncrypt")
    assert enc.supported and not enc.deprecated and not enc.trusted
    assert enc.server_certificate is not None
    assert enc.server_certificate.thumbprint_sha256 == thumbprint(secure.cert_der)
    assert eps[0].security_level >= eps[-1].security_level  # del más seguro al menos


def test_encrypted_connection_requires_trusted_server(secure: SecureServer) -> None:
    trust = ServerTrustStore(None)
    sec = OpcUaSecurity("Basic256Sha256", "SignAndEncrypt", _client_identity(), trust.is_trusted)
    plc = OpcUaNodes(secure.url, timeout_s=2.0, reconnect_s=0.0, security=sec)
    try:
        with pytest.raises(PlcCommError, match="no está confiado"):
            plc.connect()
        trust.trust(secure.cert_der)
        plc.connect()
        assert plc.read(secure.nid("Valve.Position")) == 0
        assert plc._client.aio_obj.security_policy.Mode == ua.MessageSecurityMode.SignAndEncrypt
    finally:
        plc.close()


def test_policy_not_offered_lists_what_the_server_has(secure: SecureServer) -> None:
    sec = OpcUaSecurity("Aes256Sha256RsaPss", "SignAndEncrypt", _client_identity(), lambda d: True)
    plc = OpcUaNodes(secure.url, timeout_s=2.0, security=sec)
    with pytest.raises(PlcCommError, match="no ofrece Aes256Sha256RsaPss") as err:
        plc.connect()
    assert "Basic256Sha256/SignAndEncrypt" in str(err.value)
    plc.close()


# --- API ----------------------------------------------------------------------------------------


def test_api_full_flow_never_returns_private_key(secure: SecureServer) -> None:
    with local_client(create_app()) as client:
        base = "/api/v1/plc/opcua"
        assert client.get(f"{base}/client-certificate").json() is None

        eps = client.get(f"{base}/endpoints", params={"url": secure.url})
        assert eps.status_code == 200
        enc = next(e for e in eps.json() if e["security_mode"] == "SignAndEncrypt")
        thumb = enc["server_certificate"]["thumbprint_sha256"]
        assert enc["trusted"] is False

        # sin certificado de cliente no conecta (error claro al usar el explorador)
        cfg = {
            "opcua": {
                "url": secure.url,
                "security_policy": "Basic256Sha256",
                "security_mode": "SignAndEncrypt",
            }
        }
        assert client.put("/api/v1/plc/config", json=cfg).status_code == 200
        r = client.get(f"{base}/browse")
        assert r.status_code == 422 and r.json()["error"]["code"] == "client_certificate_missing"

        gen = client.post(f"{base}/client-certificate/generate", json={"key_size": 2048})
        assert gen.status_code == 200
        body = gen.text.lower()
        assert "private" not in body and "begin" not in body
        assert gen.json()["application_uri"].startswith("urn:")

        dl = client.get(f"{base}/client-certificate/download")
        assert dl.status_code == 200 and dl.headers["content-type"] == "application/pkix-cert"
        assert certificate_info(dl.content).thumbprint_sha256 == gen.json()["thumbprint_sha256"]
        pem = client.get(f"{base}/client-certificate/download", params={"format": "pem"})
        assert pem.text.startswith("-----BEGIN CERTIFICATE-----")

        # servidor no confiado: el explorador no conecta
        r = client.get(f"{base}/browse")
        assert r.status_code == 502 and "no está confiado" in r.json()["error"]["message"]

        # confiar con una huella que el servidor no presenta: rechazado
        bad = client.post(
            f"{base}/trusted", json={"url": secure.url, "thumbprint_sha256": "0" * 64}
        )
        assert bad.status_code == 422
        ok = client.post(f"{base}/trusted", json={"url": secure.url, "thumbprint_sha256": thumb})
        assert ok.status_code == 200
        assert [c["thumbprint_sha256"] for c in client.get(f"{base}/trusted").json()] == [thumb]
        eps2 = client.get(f"{base}/endpoints", params={"url": secure.url}).json()
        assert all(e["trusted"] for e in eps2 if e["server_certificate"])

        # el explorador usa la misma seguridad
        root = client.get(f"{base}/browse")
        assert root.status_code == 200
        assert any(i["browse_name"] == "Plant" for i in root.json())

        assert client.delete(f"{base}/trusted/{thumb}").json() == {"deleted": True}
        assert client.delete(f"{base}/client-certificate").json() == {"deleted": True}
        assert client.get(f"{base}/client-certificate").json() is None


def test_api_import_rejects_mismatched_key_and_bad_input() -> None:
    der, key = generate_self_signed(
        common_name="X", application_uri="urn:x", hostnames=[], days=10, key_size=2048
    )
    _, other = generate_self_signed(
        common_name="Y", application_uri="urn:y", hostnames=[], days=10, key_size=2048
    )
    with local_client(create_app()) as client:
        url = "/api/v1/plc/opcua/client-certificate"
        r = client.put(url, json={"certificate": _pem_cert(der), "private_key": _pem_key(other)})
        assert r.status_code == 422 and r.json()["error"]["code"] == "certificate_invalid"
        r = client.put(url, json={"certificate": _pem_cert(der), "private_key": _pem_key(key)})
        assert r.status_code == 200 and r.json()["application_uri"] == "urn:x"
        assert "BEGIN" not in r.text
        r = client.post(f"{url}/generate", json={"key_size": 1000})
        assert r.status_code == 422
        r = client.delete("/api/v1/plc/opcua/trusted/xyz")
        assert r.status_code == 422


def test_api_endpoints_unreachable() -> None:
    with local_client(create_app()) as client:
        client.put("/api/v1/plc/config", json={"timeout_s": 0.5})
        r = client.get("/api/v1/plc/opcua/endpoints", params={"url": "opc.tcp://127.0.0.1:1/x"})
        assert r.status_code == 502 and r.json()["error"]["code"] == "opcua_unreachable"


def test_config_round_trip_keeps_security() -> None:
    cfg = PlcConfig(
        opcua=OpcUaSettings(
            url="opc.tcp://x", security_policy="Aes128Sha256RsaOaep", security_mode="Sign"
        )
    )
    again = PlcConfig.model_validate(cfg.model_dump(mode="json"))
    assert again.opcua is not None and again.opcua.security_policy == "Aes128Sha256RsaOaep"
    # un plc.json antiguo (sin los campos) sigue cargando, sin cifrado
    old = PlcConfig.model_validate({"opcua": {"url": "opc.tcp://x"}})
    assert old.opcua is not None and old.opcua.security_policy == "None"
