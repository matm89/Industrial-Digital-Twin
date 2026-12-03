"""Actualización desde las Releases de GitHub.

El ejecutable empaquetado (``app.desktop``) consulta al arrancar la última Release publicada
del repositorio, descarga el binario de su plataforma, comprueba su SHA-256 (fichero
``<binario>.sha256`` publicado junto a él) y se sustituye. La API usa :class:`UpdateChecker` solo
para informar de la última versión disponible; nunca instala nada con la simulación en marcha.

Sin dependencias nuevas: ``urllib`` de la biblioteca estándar, solo HTTPS.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel

log = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
DEFAULT_REPO = "matm89/Industrial-Digital-Twin"
APP_NAME = "IndustrialTwin"
OLD_SUFFIX = ".old"
_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class UpdateError(Exception):
    """Fallo al consultar, descargar, verificar o instalar una actualización."""


def parse_version(text: str) -> tuple[int, int, int]:
    """``"v0.12.0"`` o ``"0.12.0"`` → ``(0, 12, 0)``. Solo versiones X.Y.Z."""
    match = _VERSION_RE.match(text.strip())
    if match is None:
        raise ValueError(f"versión no válida: {text!r} (se espera X.Y.Z)")
    major, minor, patch = (int(g) for g in match.groups())
    return major, minor, patch


def is_newer(candidate: str, current: str) -> bool:
    return parse_version(candidate) > parse_version(current)


def asset_name(system: str | None = None, machine: str | None = None) -> str | None:
    """Nombre del binario publicado para esta plataforma, o ``None`` si no se publica."""
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    if machine not in {"x86_64", "amd64"}:
        return None
    if system == "windows":
        return f"{APP_NAME}-windows-x64.exe"
    if system == "linux":
        return f"{APP_NAME}-linux-x64"
    return None


@dataclass(frozen=True)
class Release:
    version: str
    tag: str
    html_url: str
    assets: dict[str, str]  # nombre → URL de descarga


class Http(Protocol):
    def get_json(self, url: str) -> Any: ...

    def get_text(self, url: str) -> str: ...

    def download(self, url: str, dest: Path) -> str:
        """Guarda ``url`` en ``dest`` y devuelve su SHA-256 en hexadecimal."""
        ...


class UrllibHttp:
    """Cliente HTTPS mínimo para la API de GitHub."""

    def __init__(self, timeout_s: float = 10.0) -> None:
        self.timeout_s = timeout_s

    def _open(self, url: str, accept: str) -> Any:
        if not url.startswith("https://"):
            raise UpdateError(f"solo se admiten URL https: {url}")
        req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": APP_NAME})
        try:
            return urllib.request.urlopen(req, timeout=self.timeout_s)  # noqa: S310 (solo https)
        except urllib.error.HTTPError as exc:
            hint = " (¿aún no hay Releases publicadas?)" if exc.code == 404 else ""
            raise UpdateError(f"GitHub respondió {exc.code} para {url}{hint}") from exc
        except OSError as exc:
            raise UpdateError(f"no se pudo acceder a {url}: {exc}") from exc

    def get_json(self, url: str) -> Any:
        with self._open(url, "application/vnd.github+json") as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get_text(self, url: str) -> str:
        with self._open(url, "application/octet-stream") as resp:
            return str(resp.read().decode("utf-8"))

    def download(self, url: str, dest: Path) -> str:
        digest = hashlib.sha256()
        with self._open(url, "application/octet-stream") as resp, dest.open("wb") as out:
            while chunk := resp.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        return digest.hexdigest()


def fetch_latest_release(repo: str, http: Http) -> Release:
    """Última Release publicada (GitHub excluye borradores y *pre-releases*)."""
    if not _REPO_RE.match(repo):
        raise UpdateError(f"repositorio no válido: {repo!r} (se espera propietario/nombre)")
    data = http.get_json(f"{GITHUB_API}/repos/{repo}/releases/latest")
    try:
        tag = str(data["tag_name"])
        assets = {str(a["name"]): str(a["browser_download_url"]) for a in data.get("assets", [])}
        html_url = str(data.get("html_url", f"https://github.com/{repo}/releases"))
    except (KeyError, TypeError) as exc:
        raise UpdateError(f"respuesta de GitHub inesperada: falta {exc}") from exc
    try:
        major, minor, patch = parse_version(tag)
    except ValueError as exc:
        raise UpdateError(str(exc)) from exc
    return Release(f"{major}.{minor}.{patch}", tag, html_url, assets)


def download_verified(release: Release, name: str, dest: Path, http: Http) -> Path:
    """Descarga el binario ``name`` y comprueba su SHA-256; borra el fichero si no coincide."""
    url = release.assets.get(name)
    sha_url = release.assets.get(f"{name}.sha256")
    if url is None or sha_url is None:
        raise UpdateError(f"la Release {release.tag} no publica {name} y {name}.sha256")
    words = http.get_text(sha_url).split()  # formato de sha256sum: "<hash>  <nombre>"
    expected = words[0].lower() if words else ""
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise UpdateError(f"{name}.sha256 no contiene un SHA-256 válido")
    actual = http.download(url, dest)
    if actual.lower() != expected:
        dest.unlink(missing_ok=True)
        raise UpdateError(f"SHA-256 de {name} no coincide: descarga descartada")
    return dest


def install(new_file: Path, exe: Path) -> None:
    """Sustituye ``exe`` por ``new_file``.

    En Windows un ejecutable en uso no se puede sobrescribir, pero sí renombrar: el actual pasa a
    ``<exe>.old`` (se borra en el siguiente arranque) y el nuevo ocupa su lugar.
    """
    try:
        if os.name == "nt":
            old = exe.with_name(exe.name + OLD_SUFFIX)
            old.unlink(missing_ok=True)
            os.replace(exe, old)
        else:
            new_file.chmod(0o755)
        os.replace(new_file, exe)
    except OSError as exc:
        raise UpdateError(f"no se pudo instalar la actualización en {exe}: {exc}") from exc


def cleanup_previous(exe: Path) -> None:
    """Borra el ejecutable sustituido en la actualización anterior y descargas a medias."""
    for leftover in (exe.with_name(exe.name + OLD_SUFFIX), exe.with_name(exe.name + ".download")):
        try:
            leftover.unlink(missing_ok=True)
        except OSError:
            log.warning("no se pudo borrar %s", leftover)


def update_executable(exe: Path, current: str, repo: str, http: Http) -> Release | None:
    """Instala la última Release si es más nueva. Devuelve la Release instalada o ``None``."""
    name = asset_name()
    if name is None:
        raise UpdateError(f"no se publican binarios para {platform.system()} {platform.machine()}")
    release = fetch_latest_release(repo, http)
    if not is_newer(release.version, current):
        return None
    tmp = exe.with_name(exe.name + ".download")
    download_verified(release, name, tmp, http)
    install(tmp, exe)
    return release


UpdateState = Literal["disabled", "unknown", "checking", "up_to_date", "update_available", "error"]


class UpdateStatus(BaseModel):
    current: str
    latest: str | None = None
    state: UpdateState = "unknown"
    release_url: str | None = None
    checked_at: datetime | None = None
    message: str | None = None


class UpdateChecker:
    """Consulta (en segundo plano y con caché) la última Release para mostrarla en la API.

    ``status()`` no bloquea: devuelve el último resultado y, si está caducado, lanza una nueva
    consulta en un hilo. No descarga ni instala nada.
    """

    def __init__(
        self,
        current: str,
        repo: str = DEFAULT_REPO,
        *,
        enabled: bool = True,
        http: Http | None = None,
        ttl: timedelta = timedelta(hours=1),
    ) -> None:
        self._repo = repo
        self._enabled = enabled
        self._http = http or UrllibHttp()
        self._ttl = ttl
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._status = UpdateStatus(current=current, state="unknown" if enabled else "disabled")

    def status(self) -> UpdateStatus:
        with self._lock:
            if self._enabled and self._is_stale() and self._thread is None:
                self._status = self._status.model_copy(update={"state": "checking"})
                self._thread = threading.Thread(target=self.check, name="update-check", daemon=True)
                self._thread.start()
            return self._status.model_copy()

    def _is_stale(self) -> bool:
        checked = self._status.checked_at
        return checked is None or datetime.now(timezone.utc) - checked >= self._ttl

    def check(self) -> UpdateStatus:
        """Consulta GitHub ahora (bloqueante) y guarda el resultado."""
        current = self._status.current
        now = datetime.now(timezone.utc)
        try:
            release = fetch_latest_release(self._repo, self._http)
            newer = is_newer(release.version, current)
            result = UpdateStatus(
                current=current,
                latest=release.version,
                state="update_available" if newer else "up_to_date",
                release_url=release.html_url,
                checked_at=now,
            )
        except UpdateError as exc:
            log.info("consulta de actualizaciones fallida: %s", exc)
            result = UpdateStatus(current=current, state="error", checked_at=now, message=str(exc))
        with self._lock:
            self._status = result
            self._thread = None
        return result
