"""Certificados OPC UA: el de cliente del gemelo y los de servidor confiados.

- **Certificado de cliente** (uno por instalación, como pide OPC UA para una aplicación): se genera
  autofirmado desde la app o se importa (PEM o DER). El certificado es público y se puede descargar
  para darlo de confianza en el servidor (TIA Portal, UaExpert…). La **clave privada nunca sale por
  la API**: se guarda en disco cifrada (PKCS#8 con contraseña) y esa contraseña, aleatoria, vive en
  el almacén de credenciales del sistema (``keyring``: Administrador de credenciales de Windows).
  La clave no cabe entera en el Administrador de credenciales (2560 bytes por entrada), por eso se
  cifra en disco y solo su contraseña va al almacén.
- **Certificados de servidor confiados**: el usuario ve la huella del certificado que presenta el
  servidor y lo confía de forma explícita; con seguridad Sign/SignAndEncrypt solo se conecta a un
  servidor cuyo certificado esté confiado.

Sin directorio de datos todo vive en memoria (se pierde al cerrar). ``cryptography`` llega con el
extra ``opcua`` (dependencia de asyncua); se importa de forma perezosa.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import re
import secrets
import socket
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.persistence import write_bytes_atomic
from app.plc.adapter_base import AdapterUnavailable
from app.plc.credentials import CredentialStore

PKI_DIR = "pki"
CLIENT_CERT_FILE = "client_cert.der"
CLIENT_KEY_FILE = "client_key.pem"  # PKCS#8 cifrado
TRUSTED_DIR = "trusted"
# entrada del almacén de credenciales con la contraseña que cifra la clave privada
KEY_SECRET_URL = "opc.tcp://industrial-twin/client-certificate"
KEY_SECRET_USER = "private-key"
APP_NAME = "IndustrialTwin"
KEY_SIZES = (2048, 3072, 4096)
THUMBPRINT_RE = re.compile(r"^[0-9a-f]{64}$")


class PkiError(Exception):
    """Certificado o clave no válidos, o petición incoherente (error del usuario, 422)."""


def _crypto() -> Any:
    try:
        import cryptography  # noqa: F401
    except ImportError as exc:  # pragma: no cover - llega con asyncua
        raise AdapterUnavailable(
            "Falta la librería cryptography: instala el extra con "
            "pip install 'industrial-twin-backend[opcua]'"
        ) from exc
    from cryptography import x509

    return x509


def default_application_uri(hostname: str | None = None) -> str:
    return f"urn:{hostname or socket.gethostname()}:{APP_NAME}"


def first_der_certificate(data: bytes) -> bytes:
    """El primer certificado de un blob DER que puede traer la cadena detrás (OPC UA lo permite)."""
    if len(data) < 2 or data[0] != 0x30:
        raise PkiError("El certificado no es DER válido")
    first = data[1]
    if first < 0x80:
        return data[: 2 + first]
    n = first & 0x7F
    if n == 0 or n > 4 or len(data) < 2 + n:
        raise PkiError("El certificado no es DER válido")
    length = int.from_bytes(data[2 : 2 + n], "big")
    return data[: 2 + n + length]


def thumbprint(der: bytes) -> str:
    """Huella SHA-256 en hexadecimal (minúsculas, sin separadores)."""
    return hashlib.sha256(der).hexdigest()


@dataclass(frozen=True)
class CertificateInfo:
    """Lo que se muestra de un certificado (todo público)."""

    thumbprint_sha256: str
    thumbprint_sha1: str
    subject: str
    issuer: str
    self_signed: bool
    not_before: str
    not_after: str
    expired: bool
    application_uri: str | None
    hostnames: list[str] = field(default_factory=list)
    key_size: int | None = None


def certificate_info(der: bytes) -> CertificateInfo:
    x509 = _crypto()
    from cryptography.hazmat.primitives.asymmetric import rsa

    der = first_der_certificate(der)
    try:
        cert = x509.load_der_x509_certificate(der)
    except ValueError as exc:
        raise PkiError(f"Certificado no válido: {exc}") from exc
    uri: str | None = None
    hosts: list[str] = []
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        uris = san.get_values_for_type(x509.UniformResourceIdentifier)
        uri = uris[0] if uris else None
        hosts = [*san.get_values_for_type(x509.DNSName)]
        hosts += [str(ip) for ip in san.get_values_for_type(x509.IPAddress)]
    except x509.ExtensionNotFound:
        pass
    key = cert.public_key()
    now = dt.datetime.now(dt.timezone.utc)
    return CertificateInfo(
        thumbprint_sha256=thumbprint(der),
        thumbprint_sha1=hashlib.sha1(der).hexdigest(),  # noqa: S324 - huella, como la muestra TIA
        subject=cert.subject.rfc4514_string(),
        issuer=cert.issuer.rfc4514_string(),
        self_signed=cert.subject == cert.issuer,
        not_before=cert.not_valid_before_utc.isoformat(),
        not_after=cert.not_valid_after_utc.isoformat(),
        expired=not (cert.not_valid_before_utc <= now <= cert.not_valid_after_utc),
        application_uri=uri,
        hostnames=hosts,
        key_size=key.key_size if isinstance(key, rsa.RSAPublicKey) else None,
    )


def _decode(text: str, what: str) -> tuple[bytes, bool]:
    """Texto PEM, o DER en base64 → (bytes, es_pem)."""
    stripped = text.strip()
    if stripped.startswith("-----BEGIN"):
        return stripped.encode("ascii", errors="strict"), True
    try:
        return base64.b64decode(stripped, validate=True), False
    except ValueError as exc:
        raise PkiError(f"{what}: debe ser PEM o DER (en base64)") from exc


def load_certificate_der(text: str) -> bytes:
    x509 = _crypto()
    data, pem = _decode(text, "Certificado")
    try:
        cert = (
            x509.load_pem_x509_certificate(data)
            if pem
            else x509.load_der_x509_certificate(first_der_certificate(data))
        )
    except (ValueError, PkiError) as exc:
        raise PkiError(f"Certificado no válido: {exc}") from exc
    from cryptography.hazmat.primitives.serialization import Encoding

    der: bytes = cert.public_bytes(Encoding.DER)
    return der


def load_private_key(text: str, password: str | None) -> Any:
    _crypto()
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    data, pem = _decode(text, "Clave privada")
    pw = password.encode("utf-8") if password else None
    try:
        key = (
            serialization.load_pem_private_key(data, pw)
            if pem
            else serialization.load_der_private_key(data, pw)
        )
    except TypeError as exc:  # cifrada sin contraseña o al revés
        raise PkiError(f"Clave privada: {exc}") from exc
    except ValueError as exc:
        raise PkiError("Clave privada no válida o contraseña incorrecta") from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise PkiError("La clave privada debe ser RSA (las políticas OPC UA usan RSA)")
    return key


def _public_numbers_match(cert_der: bytes, key: Any) -> bool:
    x509 = _crypto()
    cert = x509.load_der_x509_certificate(cert_der)
    return bool(cert.public_key().public_numbers() == key.public_key().public_numbers())


def generate_self_signed(
    *, common_name: str, application_uri: str, hostnames: list[str], days: int, key_size: int
) -> tuple[bytes, Any]:
    """Certificado de instancia de aplicación OPC UA (cliente) autofirmado → (DER, clave)."""
    x509 = _crypto()
    import ipaddress

    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import Encoding
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    if key_size not in KEY_SIZES:
        raise PkiError(f"Tamaño de clave no admitido: {key_size} (usa {KEY_SIZES})")
    key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, APP_NAME),
        ]
    )
    alt: list[Any] = [x509.UniformResourceIdentifier(application_uri)]
    for host in hostnames:
        try:
            alt.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            alt.append(x509.DNSName(host))
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))  # tolera relojes algo desfasados
        .not_valid_after(now + dt.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(alt), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=True,
                key_encipherment=True,
                data_encipherment=True,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),  # fmt: skip
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    der: bytes = cert.public_bytes(Encoding.DER)
    return der, key


@dataclass(frozen=True)
class ClientIdentity:
    """Certificado y clave de cliente listos para la conexión (solo en memoria, nunca a la API)."""

    certificate_der: bytes
    private_key_der: bytes = field(repr=False)
    application_uri: str


class ClientCertificateStore:
    """Certificado de cliente del gemelo y su clave privada protegida."""

    def __init__(self, data_dir: Path | None, secrets_store: CredentialStore) -> None:
        self._dir = None if data_dir is None else data_dir / PKI_DIR
        self._secrets = secrets_store
        self._lock = threading.Lock()
        self._mem: tuple[bytes, Any] | None = None  # sin directorio de datos

    # ------------------------------------------------------------------ lectura
    def certificate_der(self) -> bytes | None:
        with self._lock:
            if self._dir is None:
                return None if self._mem is None else self._mem[0]
            path = self._dir / CLIENT_CERT_FILE
            return path.read_bytes() if path.is_file() else None

    def info(self) -> CertificateInfo | None:
        der = self.certificate_der()
        return None if der is None else certificate_info(der)

    def identity(self) -> ClientIdentity | None:
        """Certificado + clave descifrada; None si no hay certificado."""
        from cryptography.hazmat.primitives import serialization

        with self._lock:
            if self._dir is None:
                if self._mem is None:
                    return None
                cert, key = self._mem
            else:
                cert_path, key_path = self._dir / CLIENT_CERT_FILE, self._dir / CLIENT_KEY_FILE
                if not cert_path.is_file():
                    return None
                if not key_path.is_file():
                    raise PkiError(
                        "Falta la clave privada del certificado de cliente: vuelve a generarlo"
                    )
                cert = cert_path.read_bytes()
                secret = self._secrets.get(KEY_SECRET_URL, KEY_SECRET_USER)
                if secret is None:
                    raise PkiError(
                        "No se encuentra en el almacén de credenciales la contraseña de la clave "
                        "privada: vuelve a generar o importar el certificado de cliente"
                    )
                try:
                    key = serialization.load_pem_private_key(
                        key_path.read_bytes(), secret.encode("utf-8")
                    )
                except ValueError as exc:
                    raise PkiError("No se pudo descifrar la clave privada del cliente") from exc
        key_der = key.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        uri = certificate_info(cert).application_uri or default_application_uri()
        return ClientIdentity(cert, key_der, uri)

    # ------------------------------------------------------------------ escritura
    def generate(
        self,
        *,
        common_name: str | None = None,
        application_uri: str | None = None,
        hostnames: list[str] | None = None,
        days: int = 730,
        key_size: int = 2048,
    ) -> CertificateInfo:
        host = socket.gethostname()
        der, key = generate_self_signed(
            common_name=common_name or f"{APP_NAME}@{host}",
            application_uri=application_uri or default_application_uri(host),
            hostnames=hostnames if hostnames is not None else [host],
            days=days,
            key_size=key_size,
        )
        self._save(der, key)
        return certificate_info(der)

    def import_pem(
        self, certificate: str, private_key: str, key_password: str | None = None
    ) -> CertificateInfo:
        der = load_certificate_der(certificate)
        key = load_private_key(private_key, key_password)
        if not _public_numbers_match(der, key):
            raise PkiError("La clave privada no corresponde a ese certificado")
        info = certificate_info(der)
        if info.application_uri is None:
            raise PkiError(
                "El certificado no tiene URI de aplicación (SubjectAltName URI): OPC UA la exige"
            )
        self._save(der, key)
        return info

    def delete(self) -> bool:
        with self._lock:
            if self._dir is None:
                existed, self._mem = self._mem is not None, None
                return existed
            existed = False
            for name in (CLIENT_CERT_FILE, CLIENT_KEY_FILE):
                path = self._dir / name
                if path.is_file():
                    path.unlink()
                    existed = True
            self._secrets.delete(KEY_SECRET_URL, KEY_SECRET_USER)
            return existed

    def _save(self, der: bytes, key: Any) -> None:
        from cryptography.hazmat.primitives import serialization

        with self._lock:
            if self._dir is None:
                self._mem = (der, key)
                return
            secret = secrets.token_urlsafe(32)
            # primero el almacén: si no está disponible, no se toca lo que hubiera en disco
            self._secrets.set(KEY_SECRET_URL, KEY_SECRET_USER, secret)
            encrypted = key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.BestAvailableEncryption(secret.encode("utf-8")),
            )
            write_bytes_atomic(self._dir / CLIENT_KEY_FILE, encrypted)
            write_bytes_atomic(self._dir / CLIENT_CERT_FILE, der)


class ServerTrustStore:
    """Certificados de servidor confiados, por huella SHA-256 (``pki/trusted/<huella>.der``)."""

    def __init__(self, data_dir: Path | None) -> None:
        self._dir = None if data_dir is None else data_dir / PKI_DIR / TRUSTED_DIR
        self._lock = threading.Lock()
        self._mem: dict[str, bytes] = {}

    def _all(self) -> dict[str, bytes]:
        if self._dir is None:
            return dict(self._mem)
        if not self._dir.is_dir():
            return {}
        out: dict[str, bytes] = {}
        for path in sorted(self._dir.glob("*.der")):
            if THUMBPRINT_RE.fullmatch(path.stem):
                out[path.stem] = path.read_bytes()
        return out

    def list(self) -> list[CertificateInfo]:
        with self._lock:
            items = self._all()
        return [certificate_info(der) for der in items.values()]

    def is_trusted(self, der: bytes) -> bool:
        return thumbprint(first_der_certificate(der)) in self.thumbprints()

    def thumbprints(self) -> set[str]:
        with self._lock:
            return set(self._all())

    def trust(self, der: bytes) -> CertificateInfo:
        der = first_der_certificate(der)
        info = certificate_info(der)  # valida que sea un certificado
        with self._lock:
            if self._dir is None:
                self._mem[info.thumbprint_sha256] = der
            else:
                write_bytes_atomic(self._dir / f"{info.thumbprint_sha256}.der", der)
        return info

    def untrust(self, thumb: str) -> bool:
        if not THUMBPRINT_RE.fullmatch(thumb):
            raise PkiError("Huella no válida (64 caracteres hexadecimales)")
        with self._lock:
            if self._dir is None:
                return self._mem.pop(thumb, None) is not None
            path = self._dir / f"{thumb}.der"
            if not path.is_file():
                return False
            path.unlink()
            return True
