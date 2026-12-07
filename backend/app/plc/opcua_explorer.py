"""Explorador OPC UA: navega el servidor y comprueba los NodeId del mapping. Solo lectura.

Usa su propia sesión con el servidor de la configuración OPC UA (independiente del enlace del
gemelo), así funciona antes de conectar y aunque el mapping aún tenga errores. La sesión se
reutiliza mientras no cambie la configuración y se cierra con ``close``. Nunca escribe: el
adaptador se crea con ``allow_writes=False`` y aquí solo se llama a ``browse``/``inspect``.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypeVar

from app.mapping.models import MappingSet
from app.mapping.nodeid import compatible_plc_types, nodeid_problem
from app.plc.config import OpcUaSettings, PlcConfig
from app.plc.memory import PlcCommError, PlcMemoryError
from app.plc.opcua_adapter import BrowseItem, NodeInfo, OpcUaNodes, Scalar
from app.store import PlcConfigStore

T = TypeVar("T")
CheckStatus = Literal["ok", "invalid_format", "not_found", "not_variable", "type_mismatch"]


class ExplorerError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass(frozen=True)
class NodeCheck:
    """Resultado de comprobar el NodeId de una señal del mapping contra el servidor."""

    signal_id: str
    node_id: str
    plc_type: str
    enabled: bool
    status: CheckStatus
    message: str
    node_class: str | None = None
    data_type: str | None = None
    value: Scalar = None
    compatible_plc_types: tuple[str, ...] = ()


def _verdict(
    node_id: str, plc_type: str, info: NodeInfo, compatible: tuple[str, ...]
) -> tuple[CheckStatus, str]:
    problem = nodeid_problem(node_id)
    if problem is not None:
        return "invalid_format", problem
    if not info.exists:
        return "not_found", f"El servidor no tiene el nodo {node_id} ({info.error})"
    if info.node_class != "Variable":
        return "not_variable", f"{node_id} es un {info.node_class}, no una variable"
    if plc_type not in compatible:
        fits = ", ".join(compatible) or "ningún tipo del mapping"
        return "type_mismatch", f"El nodo es {info.data_type}: encaja con {fits}, no con {plc_type}"
    return "ok", "Correcto"


class OpcUaExplorer:
    def __init__(
        self,
        configs: PlcConfigStore,
        factory: Callable[[OpcUaSettings, PlcConfig], OpcUaNodes],
    ) -> None:
        self._configs, self._factory = configs, factory
        self._lock = threading.Lock()
        self._session: OpcUaNodes | None = None
        self._key: str | None = None

    def close(self) -> None:
        with self._lock:
            session, self._session, self._key = self._session, None, None
        if session is not None:
            session.close()

    def browse(self, node_id: str | None = None) -> list[BrowseItem]:
        return self._run(lambda nodes: nodes.browse(node_id))

    def check(self, mapping: MappingSet) -> list[NodeCheck]:
        items = [m for m in mapping.mappings if m.transport == "opcua" and m.node_id]
        if not items:
            return []
        infos = self._run(lambda nodes: nodes.inspect([m.node_id or "" for m in items]))
        out: list[NodeCheck] = []
        for m, info in zip(items, infos, strict=True):
            node_id = m.node_id or ""
            compatible = compatible_plc_types(info.data_type)
            status, message = _verdict(node_id, m.plc_type, info, compatible)
            out.append(
                NodeCheck(
                    signal_id=m.signal_id,
                    node_id=node_id,
                    plc_type=m.plc_type,
                    enabled=m.enabled,
                    status=status,
                    message=message,
                    node_class=info.node_class,
                    data_type=info.data_type,
                    value=info.value,
                    compatible_plc_types=compatible,
                )  # fmt: skip
            )
        return out

    # ------------------------------------------------------------------ sesión
    def _nodes(self) -> OpcUaNodes:
        cfg = self._configs.get()
        if cfg.opcua is None:
            raise ExplorerError(
                422,
                "opcua_not_configured",
                "Configura primero la conexión OPC UA en la pantalla Conexión PLC",
            )
        key = f"{cfg.opcua.model_dump_json()}|{cfg.timeout_s}"
        old: OpcUaNodes | None = None
        with self._lock:
            if self._session is None or self._key != key:
                old, self._session = self._session, self._factory(cfg.opcua, cfg)
                self._key = key
            session = self._session
        if old is not None:
            old.close()
        return session

    def _run(self, op: Callable[[OpcUaNodes], T]) -> T:
        nodes = self._nodes()
        for attempt in range(2):  # si la sesión guardada se cayó, se reabre una vez
            try:
                if not nodes.connected:
                    nodes.connect()
                return op(nodes)
            except PlcCommError as exc:
                if attempt == 1:
                    raise ExplorerError(
                        502, "opcua_unreachable", f"No se pudo hablar con el servidor: {exc}"
                    ) from exc
            except PlcMemoryError as exc:
                raise ExplorerError(422, "opcua_node_error", str(exc)) from exc
        raise AssertionError("inalcanzable")
