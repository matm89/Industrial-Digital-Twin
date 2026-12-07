"""Ciclo de vida de la conexión con el PLC.

Construye adaptadores, puente y enlace y los acopla al runner. Es el único sitio que une
configuración + mapping + planta + runner. Las escrituras al PLC empiezan siempre vetadas en cada
conexión (``set_write_enabled`` es una decisión explícita).
"""

import importlib.util
import os
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import Any

from app.domain.plant import plant_signals
from app.mapping.validate import validate_mapping
from app.plc.adapter_base import AdapterUnavailable, ReconnectingAdapter
from app.plc.bridge import MappingBridge
from app.plc.config import OpcUaSettings, PlcConfig, PlcSimSettings, S7Settings
from app.plc.credentials import CredentialStore, CredentialStoreUnavailable, MemoryCredentialStore
from app.plc.link import PlcLink
from app.plc.memory import PlcCommError
from app.plc.opcua_adapter import OpcUaNodes
from app.plc.plcsim_adapter import PlcSimTags
from app.plc.s7_adapter import S7Memory
from app.sim.engine import SimEvent
from app.sim.runner import SimulationRunner
from app.store import MappingStore, PlantStore, PlcConfigStore

LIBRARIES = {"s7": "snap7", "opcua": "asyncua", "plcsim": "pythonnet"}
EXTRAS = {"s7": "s7", "opcua": "opcua", "plcsim": "plcsim"}


class PlcManagerError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def libraries_available() -> dict[str, bool]:
    found = {name: importlib.util.find_spec(mod) is not None for name, mod in LIBRARIES.items()}
    found["plcsim"] = found["plcsim"] and sys.platform == "win32"  # PLCSIM Advanced es de Windows
    return found


def _default_s7(cfg: S7Settings, plc: PlcConfig) -> ReconnectingAdapter:
    return S7Memory(
        cfg.host, rack=cfg.rack, slot=cfg.slot, port=cfg.port,
        timeout_s=plc.timeout_s, reconnect_s=plc.reconnect_s,
    )  # fmt: skip


# Solo variables propias: el nombre lo elige quien configura la conexión y la contraseña se envía
# al servidor indicado, así que no se puede dejar leer cualquier variable del entorno.
PASSWORD_ENV_RE = re.compile(r"^ITWIN_OPCUA_[A-Z0-9_]+$")


def check_password_env(name: str | None) -> None:
    if name is not None and not PASSWORD_ENV_RE.fullmatch(name):
        raise PlcManagerError(
            422,
            "password_env_not_allowed",
            f"La variable {name} no está permitida: usa un nombre que empiece por ITWIN_OPCUA_ "
            "o, mejor, guarda la contraseña desde la pantalla Conexión PLC",
        )


def opcua_password(
    cfg: OpcUaSettings, env: Mapping[str, str], credentials: CredentialStore
) -> str | None:
    """Contraseña para ``cfg``: la guardada para (url, usuario) o, si no hay, la variable."""
    if cfg.username is None:
        return None
    try:
        stored = credentials.get(cfg.url, cfg.username)
    except CredentialStoreUnavailable as exc:
        if cfg.password_env is None:
            raise PlcManagerError(503, "credential_store_unavailable", str(exc)) from exc
        stored = None
    if stored is not None:
        return stored
    if cfg.password_env is not None:
        check_password_env(cfg.password_env)
        password = env.get(cfg.password_env)
        if password is None:
            raise PlcManagerError(
                422,
                "missing_credentials",
                f"La variable de entorno {cfg.password_env} no está definida",
            )
        return password
    raise PlcManagerError(
        422,
        "missing_credentials",
        f"No hay contraseña guardada para {cfg.username} en {cfg.url}: escríbela en "
        "Conexión PLC y pulsa «Guardar contraseña»",
    )


def _default_opcua(
    cfg: OpcUaSettings, plc: PlcConfig, env: Mapping[str, str], credentials: CredentialStore
) -> ReconnectingAdapter:
    return OpcUaNodes(
        cfg.url, username=cfg.username, password=opcua_password(cfg, env, credentials),
        timeout_s=plc.timeout_s, reconnect_s=plc.reconnect_s,
    )  # fmt: skip


def _default_plcsim(cfg: PlcSimSettings, plc: PlcConfig) -> ReconnectingAdapter:
    return PlcSimTags(cfg.instance, api_dll=cfg.api_dll, reconnect_s=plc.reconnect_s)


class PlcManager:
    def __init__(
        self,
        runner: SimulationRunner,
        mappings: MappingStore,
        plants: PlantStore,
        configs: PlcConfigStore,
        *,
        s7_factory: Callable[[S7Settings, PlcConfig], ReconnectingAdapter] = _default_s7,
        opcua_factory: Callable[[OpcUaSettings, PlcConfig], ReconnectingAdapter] | None = None,
        plcsim_factory: Callable[
            [PlcSimSettings, PlcConfig], ReconnectingAdapter
        ] = _default_plcsim,
        env: Mapping[str, str] | None = None,
        credentials: CredentialStore | None = None,
        check_libraries: bool = True,
    ) -> None:
        self._runner, self._mappings = runner, mappings
        self._plants, self._configs = plants, configs
        self._env = os.environ if env is None else env
        self.credentials: CredentialStore = credentials or MemoryCredentialStore()
        self._s7_factory = s7_factory
        self._opcua_factory = opcua_factory or (
            lambda c, p: _default_opcua(c, p, self._env, self.credentials)
        )
        self._plcsim_factory = plcsim_factory
        self._check_libraries = check_libraries
        self.link: PlcLink | None = None
        self._connected_revision: int | None = None

    # ------------------------------------------------------------------ conexión
    def connect(self) -> dict[str, str]:
        """Conecta con el PLC. Devuelve los errores de la primera conexión por transporte.

        Un fallo al conectar no impide el acoplamiento: el enlace sigue reintentando con espera y
        el estado lo muestra. Los errores de configuración sí abortan (no hay nada que reintentar).
        """
        if self.link is not None:
            raise PlcManagerError(409, "plc_already_connected", "Ya hay una conexión con el PLC")
        mapping = self._mappings.get()
        signals = plant_signals(self._plants.get())
        report = validate_mapping(mapping, signals)
        if not report.valid:
            errors = [i.model_dump() for i in report.issues if i.severity == "error"]
            raise PlcManagerError(422, "mapping_invalid", "El mapping tiene errores", errors)
        transports = sorted({m.transport for m in mapping.mappings if m.enabled})
        if not transports:
            raise PlcManagerError(422, "no_mapping", "No hay señales con mapping activo")
        cfg = self._configs.get()
        missing = [t for t in transports if getattr(cfg, t) is None]
        if missing:
            raise PlcManagerError(
                422, "transport_not_configured",
                f"Falta configurar la conexión de: {', '.join(missing)}", missing,
            )  # fmt: skip
        if self._check_libraries:
            libs = libraries_available()
            absent = [t for t in transports if not libs[t]]
            if absent:
                hint = ", ".join(
                    "PLCSIM Advanced solo funciona en Windows"
                    if t == "plcsim" and sys.platform != "win32"
                    else f"pip install 'industrial-twin-backend[{EXTRAS[t]}]'"
                    for t in absent
                )
                raise PlcManagerError(
                    422, "adapter_unavailable", f"Falta una librería de PLC: {hint}", absent
                )
        adapters: dict[str, ReconnectingAdapter] = {}
        if "s7" in transports:
            assert cfg.s7 is not None
            adapters["s7"] = self._s7_factory(cfg.s7, cfg)
        if "opcua" in transports:
            assert cfg.opcua is not None
            adapters["opcua"] = self._opcua_factory(cfg.opcua, cfg)
        if "plcsim" in transports:
            assert cfg.plcsim is not None
            adapters["plcsim"] = self._plcsim_factory(cfg.plcsim, cfg)
        bridge = MappingBridge(
            mapping,
            signals,
            memory=adapters.get("s7"),  # type: ignore[arg-type]
            nodes=adapters.get("opcua"),  # type: ignore[arg-type]
            tags=adapters.get("plcsim"),  # type: ignore[arg-type]
            write_enabled=False,
        )
        link = PlcLink(bridge, adapters, poll_s=cfg.poll_s, stale_after_s=cfg.stale_after_s)
        first_errors: dict[str, str] = {}
        for name, adapter in adapters.items():
            try:
                adapter.connect()
            except PlcCommError as exc:
                first_errors[name] = str(exc)
            except AdapterUnavailable as exc:  # p. ej. no se encuentra la DLL de PLCSIM
                for opened in adapters.values():
                    opened.close()
                raise PlcManagerError(422, "adapter_unavailable", str(exc), [name]) from exc
        self._runner.comm_loss_policy = cfg.on_comm_loss
        self._runner.attach_bridge(link)
        link.start()
        self.link = link
        self._connected_revision = self._mappings.revision
        return first_errors

    def disconnect(self) -> None:
        link, self.link = self.link, None
        self._connected_revision = None
        if link is not None:
            link.stop()
        self._runner.attach_bridge(None)

    def shutdown(self) -> None:
        self.disconnect()

    def set_write_enabled(self, enabled: bool) -> None:
        if self.link is None:
            raise PlcManagerError(409, "plc_not_connected", "No hay conexión con el PLC")
        if self.link.write_enabled == enabled:
            return
        self.link.set_write_enabled(enabled)
        text = "habilitada" if enabled else "deshabilitada"
        self._runner.events.append(SimEvent("plc_write_enabled", "plc", f"Escritura al PLC {text}"))

    # ------------------------------------------------------------------ estado
    def status(self) -> dict[str, Any]:
        link = self.link
        return {
            "connected": link is not None,
            "write_enabled": link is not None and link.write_enabled,
            "link": None if link is None else asdict(link.status()),
            "mapping_changed": link is not None
            and self._connected_revision != self._mappings.revision,
            "libraries": libraries_available(),
            "config": self._configs.get().model_dump(mode="json"),
        }
