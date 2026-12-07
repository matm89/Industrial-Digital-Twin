"""Adaptador S7-PLCSIM Advanced por nombre simbólico de variable. Implementa ``NodeAccess``.

Lee y escribe las variables del PLC virtual directamente con la API de Runtime de PLCSIM Advanced
(``Siemens.Simatic.Simulation.Runtime.Api.x64.dll``), sin pasar por OPC UA ni S7comm. Al usar
nombres simbólicos (``DB_TwinToPLC.Tank01.Level``) funciona también con DB optimizados.

- Solo Windows y con PLCSIM Advanced instalado; la DLL es de Siemens y se carga desde su ruta de
  instalación (nunca se distribuye). Desde Python se usa ``pythonnet``: ``pip install ".[plcsim]"``.
- Todo lo que toca .NET vive en ``_DotNetInstance`` y ``_dotnet_connector``; el resto se prueba
  con una instancia falsa que cumple ``PlcSimInstance``.
- Un código de error de la API que se refiere a la variable (no existe, tipo distinto) falla esa
  señal; cualquier otro (instancia apagada, enlace con el Runtime Manager) falla el transporte.
- La lista de variables se carga al conectar (``UpdateTagList``). Si se descarga un programa
  nuevo en el PLC virtual, desconectar y volver a conectar la refresca.
"""

import re
import sys
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import Any, Protocol

from app.plc.adapter_base import AdapterUnavailable, Clock, ReconnectingAdapter
from app.plc.memory import PlcMemoryError

Value = bool | int | float

DLL_NAME = "Siemens.Simatic.Simulation.Runtime.Api.x64.dll"
DEFAULT_API_ROOT = Path(r"C:\Program Files (x86)\Common Files\Siemens\PLCSIMADV\API")

# códigos de la API que describen un problema de esa variable, no del enlace (normalizados)
_SIGNAL_CODES = frozenset(
    {
        "doesnotexist",
        "typemismatch",
        "wrongargument",
        "indexoutofrange",
        "notsupported",
        "signalnamedoesnotexist",
        "signaltypemismatch",
    }
)
# estados en los que la instancia no tiene memoria accesible
_DOWN_STATES = frozenset({"off", "shuttingdown", "invalidoperatingstate"})


class PlcSimError(Exception):
    """Error devuelto por la API de PLCSIM Advanced (``ERuntimeErrorCode``)."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


def _norm(code: str) -> str:
    """``SREC_DOES_NOT_EXIST`` / ``DoesNotExist`` → ``doesnotexist``."""
    return re.sub(r"[^a-z0-9]", "", code.lower().removeprefix("srec_"))


class PlcSimInstance(Protocol):
    """Lo que el adaptador necesita de una instancia registrada de PLCSIM Advanced."""

    def operating_state(self) -> str: ...

    def update_tag_list(self) -> None: ...

    def read(self, tag: str) -> Value: ...

    def write(self, tag: str, plc_type: str, value: Value) -> None: ...

    def close(self) -> None: ...


Connector = Callable[[str], PlcSimInstance]  # nombre de la instancia → interfaz


class PlcSimTags(ReconnectingAdapter):
    def __init__(
        self,
        instance: str,
        *,
        api_dll: str | None = None,
        reconnect_s: float = 2.0,
        connector: Connector | None = None,
        clock: Clock | None = None,
    ) -> None:
        if not instance:
            raise ValueError("instance no puede estar vacío")
        if clock is None:
            super().__init__(reconnect_s=reconnect_s)
        else:
            super().__init__(reconnect_s=reconnect_s, clock=clock)
        self.instance = instance
        self.api_dll = api_dll
        self._connector = connector
        self._inst: PlcSimInstance | None = None
        self.operating_state: str | None = None

    # ------------------------------------------------------------------ conexión
    def _open(self) -> None:
        connector = self._connector or _dotnet_connector(self.api_dll)
        inst = connector(self.instance)
        try:
            state = inst.operating_state()
            if _norm(state) in _DOWN_STATES:
                raise PlcSimError("InstanceNotRunning", f"la instancia está en {state}")
            inst.update_tag_list()
        except Exception:
            inst.close()
            raise
        self._inst, self.operating_state = inst, state

    def _close(self) -> None:
        inst, self._inst, self.operating_state = self._inst, None, None
        if inst is not None:
            inst.close()

    def _is_open(self) -> bool:
        return self._inst is not None

    # ------------------------------------------------------------------ acceso
    def read(self, node_id: str) -> Value:
        with self._lock:
            self._ensure()
            assert self._inst is not None
            try:
                value = self._inst.read(node_id)
            except Exception as exc:  # noqa: BLE001
                raise self._translate(exc, node_id) from exc
            if isinstance(value, bool | int | float):
                return value
            raise PlcMemoryError(f"{node_id}: tipo no soportado ({type(value).__name__})")

    def write(self, node_id: str, plc_type: str, value: Value) -> None:
        self._require_writes()
        with self._lock:
            self._ensure()
            assert self._inst is not None
            try:
                self._inst.write(node_id, plc_type, value)
            except Exception as exc:  # noqa: BLE001
                raise self._translate(exc, node_id) from exc

    def _translate(self, exc: Exception, tag: str) -> PlcMemoryError:
        if isinstance(exc, PlcMemoryError):
            return exc
        if isinstance(exc, PlcSimError) and _norm(exc.code) in _SIGNAL_CODES:
            return PlcMemoryError(f"{tag}: {exc}")
        return self._comm_failure(exc)


# ---------------------------------------------------------------------- enlace .NET (Windows)
def find_api_dll(root: Path = DEFAULT_API_ROOT) -> Path | None:
    """DLL de la versión de API más reciente instalada (``API/<versión>/``)."""

    def version(p: Path) -> tuple[int, ...]:
        return tuple(int(x) for x in re.findall(r"\d+", p.parent.name))

    try:
        found = [p for p in root.glob(f"*/{DLL_NAME}") if p.is_file()]
    except OSError:
        return None
    return max(found, key=version) if found else None


def check_api_dll(api_dll: str | None) -> None:
    """Rechaza rutas de DLL peligrosas: se cargan dentro del proceso y ejecutarían su código.

    Solo se admite una ruta local y absoluta al fichero de Siemens (``DLL_NAME``); nunca una
    ruta de red (``\\\\servidor\\recurso``), que además enviaría el hash NTLM del usuario.
    """
    if api_dll is None:
        return
    text = api_dll.strip()
    if text.startswith(("\\\\", "//")) or text.lower().startswith(("\\\\?\\unc", "\\\\.\\")):
        raise ValueError("api_dll no puede ser una ruta de red")
    if not PureWindowsPath(text).is_absolute():
        raise ValueError("api_dll debe ser una ruta absoluta (p. ej. C:\\...\\API\\<versión>\\...)")
    if PureWindowsPath(text).name.lower() != DLL_NAME.lower():
        raise ValueError(f"api_dll debe apuntar a {DLL_NAME}")


_api: dict[str, Any] = {}  # tipos .NET cargados (la DLL se carga una vez por proceso)


def _load_api(api_dll: str | None) -> dict[str, Any]:
    if _api:
        return _api
    if sys.platform != "win32":
        raise AdapterUnavailable("PLCSIM Advanced solo está disponible en Windows")
    try:
        import pythonnet  # type: ignore[import-not-found]
    except ImportError as exc:
        raise AdapterUnavailable(
            "Falta pythonnet: instala el extra con pip install 'industrial-twin-backend[plcsim]'"
        ) from exc
    try:
        check_api_dll(api_dll)
    except ValueError as exc:
        raise AdapterUnavailable(str(exc)) from exc
    path = Path(api_dll) if api_dll else find_api_dll()
    if path is None or not path.is_file():
        raise AdapterUnavailable(
            f"No se encuentra {DLL_NAME}: instala PLCSIM Advanced o indica la ruta (api_dll)"
        )
    if pythonnet.get_runtime_info() is None:
        pythonnet.load("netfx")  # la API de PLCSIM Advanced es .NET Framework
    import clr  # type: ignore[import-not-found]

    clr.AddReference(str(path))
    from Siemens.Simatic.Simulation.Runtime import (  # type: ignore[import-not-found]
        SimulationRuntimeException,
        SimulationRuntimeManager,
    )

    _api.update(manager=SimulationRuntimeManager, error=SimulationRuntimeException, path=path)
    return _api


def _dotnet_connector(api_dll: str | None) -> Connector:
    api = _load_api(api_dll)

    def connect(name: str) -> PlcSimInstance:
        try:
            return _DotNetInstance(api["manager"].CreateInterface(name), api["error"])
        except api["error"] as exc:
            raise PlcSimError(str(exc.RuntimeErrorCode), str(exc.Message)) from exc

    return connect


# tipo del mapping → sufijo de los métodos Read*/Write* de IInstance
_WRITE_KIND = {
    "BOOL": "Bool",
    "BYTE": "UInt8",
    "WORD": "UInt16",
    "DWORD": "UInt32",
    "INT": "Int16",
    "UINT": "UInt16",
    "DINT": "Int32",
    "UDINT": "UInt32",
    "REAL": "Float",
}
_NUMERIC_KINDS = frozenset(
    {"Bool", "Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64"}
    | {"Float", "Double"}
)


class _DotNetInstance:
    """``IInstance`` de la API .NET. Sin pruebas automáticas: exige PLCSIM Advanced instalado."""

    def __init__(self, inst: Any, error_type: Any) -> None:
        self._inst, self._error = inst, error_type
        self._kinds: dict[str, str] = {}  # tipo real de cada variable (p. ej. LREAL → Double)

    def _call(self, fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return fn(*args)
        except self._error as exc:
            raise PlcSimError(str(exc.RuntimeErrorCode), str(exc.Message)) from exc

    def operating_state(self) -> str:
        return str(self._call(lambda: self._inst.OperatingState))

    def update_tag_list(self) -> None:
        self._call(self._inst.UpdateTagList)
        self._kinds.clear()

    def read(self, tag: str) -> Value:
        data = self._call(self._inst.Read, tag)
        kind = str(data.Type)
        if kind not in _NUMERIC_KINDS:
            raise PlcSimError("TypeMismatch", f"tipo {kind} no soportado")
        self._kinds[tag] = kind
        value: Value = getattr(data, kind)
        return value

    def write(self, tag: str, plc_type: str, value: Value) -> None:
        if tag not in self._kinds:
            self.read(tag)  # se escribe con el tipo real de la variable (como en OPC UA)
        kind = self._kinds.get(tag) or _WRITE_KIND[plc_type]
        cast: Value = (
            bool(value)
            if kind == "Bool"
            else (float(value) if kind in ("Float", "Double") else int(round(value)))
        )
        self._call(getattr(self._inst, f"Write{kind}"), tag, cast)

    def close(self) -> None:
        dispose = getattr(self._inst, "Dispose", None)
        if dispose is not None:
            dispose()
