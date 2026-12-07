"""Configuración del backend, cargada desde variables de entorno (prefijo ITWIN_)."""

import sys
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_STATIC_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ITWIN_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: list[str] = ["http://localhost:5173"]
    # Nombres de host aceptados en la cabecera Host (protección frente a DNS rebinding). Si se
    # escucha fuera de loopback (ITWIN_HOST=0.0.0.0) y no se fija, se aceptan todos (con aviso).
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost", "::1"])
    data_dir: Path | None = None  # None = solo en memoria; con valor, persiste en JSON
    # Frontend compilado (``npm run build``). Por defecto, ``frontend/dist`` del repositorio.
    static_dir: Path | None = DEFAULT_STATIC_DIR
    # Releases de GitHub: consulta de la última versión (API) y autoactualización del ejecutable.
    update_repo: str = "matm89/Industrial-Digital-Twin"
    update_check: bool = True  # la API consulta la última Release (solo lectura)
    auto_update: bool = True  # el ejecutable se actualiza al arrancar
    # El ejecutable se cierra cuando se cierra la última pestaña del navegador (tras el margen).
    exit_on_close: bool = True
    close_grace_s: float = Field(default=10.0, gt=0)
    # Contraseñas OPC UA: almacén del sistema (keyring) o solo memoria (se pierden al cerrar).
    credential_store: Literal["keyring", "memory"] = "keyring"


LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


def get_settings() -> Settings:
    # El ejecutable no lee un .env de la carpeta actual (suele ser «Descargas»): alguien podría
    # dejar ahí uno que cambie el repositorio de actualizaciones o la interfaz de escucha. Las
    # variables ITWIN_* del entorno siguen funcionando.
    if getattr(sys, "frozen", False):
        return Settings(_env_file=None)
    return Settings()


def effective_allowed_hosts(settings: Settings) -> list[str]:
    """Hosts aceptados: con escucha en red y sin lista propia, todos (lo decide el usuario)."""
    if settings.host not in LOOPBACK and "allowed_hosts" not in settings.model_fields_set:
        return ["*"]
    return settings.allowed_hosts
