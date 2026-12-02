"""Configuración del backend, cargada desde variables de entorno (prefijo ITWIN_)."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ITWIN_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: list[str] = ["http://localhost:5173"]
    data_dir: Path | None = None  # None = solo en memoria; con valor, persiste en JSON


def get_settings() -> Settings:
    return Settings()
