"""Contraseñas de OPC UA guardadas por servidor y usuario, fuera de los ficheros del proyecto.

Cada contraseña se identifica por ``(url, usuario)``: dos servidores, o dos usuarios del mismo
servidor, tienen cada uno la suya. Se guardan en el almacén de credenciales del sistema operativo
mediante ``keyring`` (Administrador de credenciales de Windows; Secret Service/KWallet en Linux;
Llavero en macOS), nunca en ``plc.json`` ni en el mapping. La API solo dice si hay una guardada:
nunca la devuelve.

``MemoryCredentialStore`` las guarda solo en memoria (tests, o ``ITWIN_CREDENTIAL_STORE=memory``
en un equipo sin almacén del sistema; se pierden al cerrar).
"""

from __future__ import annotations

import threading
from typing import Any, Protocol

SERVICE = "IndustrialTwin OPC UA"


class CredentialStoreUnavailable(Exception):
    """No hay almacén de credenciales del sistema utilizable."""


class CredentialStore(Protocol):
    def get(self, url: str, username: str) -> str | None: ...

    def set(self, url: str, username: str, password: str) -> None: ...

    def delete(self, url: str, username: str) -> bool:
        """Borra la contraseña; devuelve False si no había ninguna."""
        ...


def credential_key(url: str, username: str) -> str:
    """Clave de la entrada: ``usuario@url`` (la URL ya identifica host, puerto y ruta)."""
    return f"{username}@{url.strip()}"


class MemoryCredentialStore:
    def __init__(self) -> None:
        self._items: dict[str, str] = {}
        self._lock = threading.Lock()

    def get(self, url: str, username: str) -> str | None:
        with self._lock:
            return self._items.get(credential_key(url, username))

    def set(self, url: str, username: str, password: str) -> None:
        with self._lock:
            self._items[credential_key(url, username)] = password

    def delete(self, url: str, username: str) -> bool:
        with self._lock:
            return self._items.pop(credential_key(url, username), None) is not None


class KeyringCredentialStore:
    """Almacén del sistema operativo (``keyring``). Se carga de forma perezosa."""

    def __init__(self, service: str = SERVICE) -> None:
        self.service = service

    def _keyring(self) -> Any:
        try:
            import keyring
            from keyring.backends import fail
        except ImportError as exc:
            raise CredentialStoreUnavailable(
                "Falta la librería keyring: pip install keyring"
            ) from exc
        if isinstance(keyring.get_keyring(), fail.Keyring):
            raise CredentialStoreUnavailable(
                "Este equipo no tiene un almacén de credenciales del sistema disponible"
            )
        return keyring

    def _call(self, fn_name: str, *args: str) -> object:
        keyring = self._keyring()
        from keyring.errors import KeyringError, PasswordDeleteError

        try:
            return getattr(keyring, fn_name)(self.service, *args)
        except PasswordDeleteError:
            raise
        except KeyringError as exc:
            raise CredentialStoreUnavailable(f"Error del almacén de credenciales: {exc}") from exc

    def get(self, url: str, username: str) -> str | None:
        value = self._call("get_password", credential_key(url, username))
        return value if isinstance(value, str) else None

    def set(self, url: str, username: str, password: str) -> None:
        self._call("set_password", credential_key(url, username), password)

    def delete(self, url: str, username: str) -> bool:
        from keyring.errors import PasswordDeleteError

        try:
            self._call("delete_password", credential_key(url, username))
        except PasswordDeleteError:
            return False
        return True


def make_store(kind: str, service: str = SERVICE) -> CredentialStore:
    return MemoryCredentialStore() if kind == "memory" else KeyringCredentialStore(service)
