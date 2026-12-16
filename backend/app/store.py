"""Almacenes de la planta en edición y de las plantillas propias.

Viven en memoria y, si se indica un directorio de datos, se guardan en JSON tras cada cambio
y se recargan al arrancar (``app.persistence``).
"""

import hashlib
import json
from pathlib import Path

from pydantic import ValidationError

from app.domain.components import Component
from app.domain.digital import DigitalSensor
from app.domain.plant import Connection, Plant
from app.domain.sensors import Sensor
from app.domain.templates import BUILTIN_TEMPLATES, ComponentTemplate
from app.mapping.models import MappingSet
from app.mapping.s7_symbols import S7SymbolTable
from app.persistence import (
    IMPORT_RULES_FILE,
    MAPPING_FILE,
    PLANT_FILE,
    PLC_FILE,
    S7_SYMBOLS_FILE,
    TEMPLATES_FILE,
    VISION_SETTINGS_FILE,
    PersistenceError,
    read_json,
    write_json_atomic,
)
from app.plant_import.rules import DEFAULT_RULES, ImportRules
from app.plant_import.vision import VisionSettings
from app.plc.config import PlcConfig


class PlantStore:
    def __init__(self, data_dir: Path | None = None) -> None:
        self._path = None if data_dir is None else data_dir / PLANT_FILE
        self._plant = Plant()
        if self._path is not None and (raw := read_json(self._path)) is not None:
            try:
                self._plant = Plant.model_validate(raw)
            except ValidationError as exc:
                raise PersistenceError(f"{self._path} no es una planta válida: {exc}") from exc

    def _save(self) -> None:
        if self._path is not None:
            write_json_atomic(self._path, self._plant.model_dump(mode="json"))

    def get(self) -> Plant:
        return self._plant.model_copy(deep=True)

    def replace(self, plant: Plant) -> Plant:
        self._plant = plant.model_copy(deep=True)
        self._save()
        return self.get()

    def component(self, component_id: str) -> Component | None:
        return next((c for c in self._plant.components if c.id == component_id), None)

    def add_component(self, component: Component) -> None:
        self._plant.components.append(component)
        self._save()

    def replace_component(self, component: Component) -> None:
        self._plant.components = [
            component if c.id == component.id else c for c in self._plant.components
        ]
        self._save()

    def remove_component(self, component_id: str) -> None:
        self._plant.components = [c for c in self._plant.components if c.id != component_id]
        self._save()

    def connection(self, connection_id: str) -> Connection | None:
        return next((c for c in self._plant.connections if c.id == connection_id), None)

    def add_connection(self, connection: Connection) -> None:
        self._plant.connections.append(connection)
        self._save()

    def remove_connection(self, connection_id: str) -> None:
        self._plant.connections = [c for c in self._plant.connections if c.id != connection_id]
        self._save()

    def sensor(self, sensor_id: str) -> Sensor | None:
        return next((s for s in self._plant.sensors if s.id == sensor_id), None)

    def add_sensor(self, sensor: Sensor) -> None:
        self._plant.sensors.append(sensor)
        self._save()

    def replace_sensor(self, sensor: Sensor) -> None:
        self._plant.sensors = [sensor if s.id == sensor.id else s for s in self._plant.sensors]
        self._save()

    def remove_sensor(self, sensor_id: str) -> None:
        self._plant.sensors = [s for s in self._plant.sensors if s.id != sensor_id]
        self._save()

    def digital_sensor(self, sensor_id: str) -> DigitalSensor | None:
        return next((s for s in self._plant.digital_sensors if s.id == sensor_id), None)

    def add_digital_sensor(self, sensor: DigitalSensor) -> None:
        self._plant.digital_sensors.append(sensor)
        self._save()

    def remove_digital_sensor(self, sensor_id: str) -> None:
        self._plant.digital_sensors = [s for s in self._plant.digital_sensors if s.id != sensor_id]
        self._save()


class TemplateStore:
    """Plantillas integradas (solo lectura) más las del usuario (persistentes con directorio)."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._path = None if data_dir is None else data_dir / TEMPLATES_FILE
        self._builtin = {t.id: t for t in BUILTIN_TEMPLATES}
        self._custom: dict[str, ComponentTemplate] = {}
        if self._path is not None and (raw := read_json(self._path)) is not None:
            try:
                for item in raw["templates"]:
                    template = ComponentTemplate.model_validate(item)
                    self._custom[template.id] = template
            except (ValidationError, KeyError, TypeError) as exc:
                raise PersistenceError(f"{self._path} no es válido: {exc}") from exc

    def _save(self) -> None:
        if self._path is not None:
            data = {"templates": [t.model_dump(mode="json") for t in self._custom.values()]}
            write_json_atomic(self._path, data)

    def list(self, kind: str | None = None) -> list[ComponentTemplate]:
        items = [*self._builtin.values(), *self._custom.values()]
        return [t for t in items if kind is None or t.kind == kind]

    def get(self, template_id: str) -> ComponentTemplate | None:
        return self._builtin.get(template_id) or self._custom.get(template_id)

    def add(self, template: ComponentTemplate) -> None:
        self._custom[template.id] = template
        self._save()

    def remove(self, template_id: str) -> None:
        self._custom.pop(template_id, None)
        self._save()

    def is_builtin(self, template_id: str) -> bool:
        return template_id in self._builtin


class MappingStore:
    """Mapping de señales con número de revisión y huella (versión usada en cada sesión)."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._path = None if data_dir is None else data_dir / MAPPING_FILE
        self._mapping = MappingSet()
        self._revision = 0
        if self._path is not None and (raw := read_json(self._path)) is not None:
            try:
                self._mapping = MappingSet.model_validate(raw["mapping"])
                self._revision = int(raw["revision"])
            except (ValidationError, KeyError, TypeError, ValueError) as exc:
                raise PersistenceError(f"{self._path} no es válido: {exc}") from exc

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def digest(self) -> str:
        """Huella estable del contenido (12 hex): identifica la versión exacta del mapping."""
        canonical = json.dumps(self._mapping.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]

    def get(self) -> MappingSet:
        return self._mapping.model_copy(deep=True)

    def replace(self, mapping: MappingSet) -> MappingSet:
        self._mapping = mapping.model_copy(deep=True)
        self._revision += 1
        if self._path is not None:
            write_json_atomic(
                self._path,
                {"revision": self._revision, "mapping": self._mapping.model_dump(mode="json")},
            )
        return self.get()


class PlcConfigStore:
    """Configuración de la conexión con el PLC (``plc.json``), sin secretos."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._path = None if data_dir is None else data_dir / PLC_FILE
        self._config = PlcConfig()
        if self._path is not None and (raw := read_json(self._path)) is not None:
            try:
                self._config = PlcConfig.model_validate(raw)
            except ValidationError as exc:
                raise PersistenceError(f"{self._path} no es válido: {exc}") from exc

    def get(self) -> PlcConfig:
        return self._config.model_copy(deep=True)

    def replace(self, config: PlcConfig) -> PlcConfig:
        self._config = config.model_copy(deep=True)
        if self._path is not None:
            write_json_atomic(self._path, self._config.model_dump(mode="json"))
        return self.get()


class S7SymbolStore:
    """Variables importadas de TIA Portal para el explorador S7 (``s7_symbols.json``)."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._path = None if data_dir is None else data_dir / S7_SYMBOLS_FILE
        self._table = S7SymbolTable()
        if self._path is not None and (raw := read_json(self._path)) is not None:
            try:
                self._table = S7SymbolTable.model_validate(raw)
            except ValidationError as exc:
                raise PersistenceError(f"{self._path} no es válido: {exc}") from exc

    def get(self) -> S7SymbolTable:
        return self._table.model_copy(deep=True)

    def replace(self, table: S7SymbolTable) -> S7SymbolTable:
        self._table = table.model_copy(deep=True)
        if self._path is not None:
            write_json_atomic(self._path, self._table.model_dump(mode="json"))
        return self.get()


class ImportRuleStore:
    """Reglas tag→tipo de equipo del importador (``import_rules.json``); sin fichero, las de
    partida (``DEFAULT_RULES``)."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._path = None if data_dir is None else data_dir / IMPORT_RULES_FILE
        self._rules = DEFAULT_RULES.model_copy(deep=True)
        if self._path is not None and (raw := read_json(self._path)) is not None:
            try:
                self._rules = ImportRules.model_validate(raw)
            except ValidationError as exc:
                raise PersistenceError(f"{self._path} no es válido: {exc}") from exc

    def get(self) -> ImportRules:
        return self._rules.model_copy(deep=True)

    def replace(self, rules: ImportRules) -> ImportRules:
        self._rules = rules.model_copy(deep=True)
        if self._path is not None:
            write_json_atomic(self._path, self._rules.model_dump(mode="json"))
        return self.get()


class VisionSettingsStore:
    """Ajustes del lector de P&ID con IA (``vision_settings.json``); sin fichero, desactivado.
    La API key no se guarda aquí, sino en el almacén de credenciales del sistema."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._path = None if data_dir is None else data_dir / VISION_SETTINGS_FILE
        self._settings = VisionSettings()
        if self._path is not None and (raw := read_json(self._path)) is not None:
            try:
                self._settings = VisionSettings.model_validate(raw)
            except ValidationError as exc:
                raise PersistenceError(f"{self._path} no es válido: {exc}") from exc

    def get(self) -> VisionSettings:
        return self._settings.model_copy(deep=True)

    def replace(self, settings: VisionSettings) -> VisionSettings:
        self._settings = settings.model_copy(deep=True)
        if self._path is not None:
            write_json_atomic(self._path, self._settings.model_dump(mode="json"))
        return self.get()
