"""Configuración del backend, cargada desde variables de entorno (prefijo ITWIN_)."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_STATIC_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ITWIN_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: list[str] = ["http://localhost:5173"]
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


def get_settings() -> Settings:
    return Settings()
