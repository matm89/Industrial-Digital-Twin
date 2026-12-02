"""Adaptador OPC UA real (asyncua, API síncrona) por NodeId. Implementa ``NodeAccess``.

Lee y escribe variables tipadas de un servidor OPC UA: el servidor de un S7-1500, el de OpenPLC
o la pasarela del laboratorio. La librería es opcional: ``pip install ".[opcua]"``.

- Las lecturas exigen calidad buena; un nodo con estado malo falla esa señal, no el transporte.
- Al escribir se usa el tipo real del nodo (se consulta una vez y se recuerda), de modo que un
  servidor con ``Double`` donde el mapping dice ``REAL`` no rechaza la escritura.
- Credenciales: usuario/contraseña opcionales que recibe quien construye el adaptador (desde
  variables de entorno); nunca viven en el código ni en el mapping.
"""

from typing import Any

from app.plc.adapter_base import AdapterUnavailable, Clock, ReconnectingAdapter
from app.plc.memory import PlcMemoryError

# estados OPC UA que significan «se perdió el enlace», no «este nodo está mal»
_LINK_STATUS = (
    "BadConnectionClosed",
    "BadSessionClosed",
    "BadSessionIdInvalid",
    "BadSecureChannelClosed",
    "BadSecureChannelIdInvalid",
    "BadServerNotConnected",
    "BadNoCommunication",
    "BadCommunicationError",
    "BadTimeout",
    "BadServerHalted",
    "BadTcpServerTooBusy",
    "BadTcpEndpointUrlInvalid",
)


def _import_asyncua() -> tuple[Any, Any]:
    try:
        from asyncua import ua
        from asyncua.sync import Client
    except ImportError as exc:
        raise AdapterUnavailable(
            "Falta asyncua: instala el extra con pip install 'industrial-twin-backend[opcua]'"
        ) from exc
    return ua, Client


def _variant_for(ua: Any, plc_type: str) -> Any:
    vt = ua.VariantType
    return {
        "BOOL": vt.Boolean,
        "BYTE": vt.Byte,
        "WORD": vt.UInt16,
        "DWORD": vt.UInt32,
        "INT": vt.Int16,
        "UINT": vt.UInt16,
        "DINT": vt.Int32,
        "UDINT": vt.UInt32,
        "REAL": vt.Float,
    }[plc_type]


class OpcUaNodes(ReconnectingAdapter):
    def __init__(
        self,
        url: str,
        *,
        username: str | None = None,
        password: str | None = None,
        timeout_s: float = 2.0,
        reconnect_s: float = 2.0,
        client_factory: Any = None,
        clock: Clock | None = None,
    ) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s debe ser > 0")
        if clock is None:
            super().__init__(reconnect_s=reconnect_s)
        else:
            super().__init__(reconnect_s=reconnect_s, clock=clock)
        self.url = url
        self.timeout_s = timeout_s
        self._username, self._password = username, password
        self._factory = client_factory
        self._client: Any = None
        self._up = False
        self._types: dict[str, Any] = {}
        self._ns: dict[str, int] = {}

    # ------------------------------------------------------------------ conexión
    def _open(self) -> None:
        _, Client = _import_asyncua()
        if self._factory is not None:
            client = self._factory()
        else:
            # la espera del envoltorio síncrono (120 s por defecto) se acota al timeout
            client = Client(
                self.url, timeout=self.timeout_s, sync_wrapper_timeout=self.timeout_s + 1.0
            )
            if self._username is not None:
                client.set_user(self._username)
                client.set_password(self._password or "")
        self._client = client  # se guarda antes de conectar: si falla, _close libera su hilo
        client.connect()
        self._up = True

    def _close(self) -> None:
        client, self._client, self._up = self._client, None, False
        self._types.clear()
        self._ns.clear()
        if client is not None:
            client.disconnect()

    def _is_open(self) -> bool:
        return self._up and self._client is not None

    # ------------------------------------------------------------------ acceso
    def read(self, node_id: str) -> bool | int | float:
        with self._lock:
            self._ensure()
            resolved = self._resolve(node_id)  # error de la señal, no del enlace
            try:
                dv = self._client.get_node(resolved).read_data_value()
            except Exception as exc:  # noqa: BLE001
                raise self._translate(exc, node_id) from exc
            status = dv.StatusCode
            if status is not None and status.is_bad():
                raise PlcMemoryError(f"nodo {node_id}: {status.name}")
            value = dv.Value.Value if dv.Value is not None else None
            if isinstance(value, bool | int | float):
                return value
            raise PlcMemoryError(f"nodo {node_id}: tipo no soportado ({type(value).__name__})")

    def write(self, node_id: str, plc_type: str, value: bool | int | float) -> None:
        self._require_writes()
        with self._lock:
            self._ensure()
            ua, _ = _import_asyncua()
            try:
                node = self._client.get_node(self._resolve(node_id))
                vtype = self._node_type(node, node_id, plc_type, ua)
                data = ua.DataValue(ua.Variant(self._cast(vtype, value, ua), vtype))
                node.write_value(data)
            except PlcMemoryError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise self._translate(exc, node_id) from exc

    def _resolve(self, node_id: str) -> str:
        """``nsu=<uri>;<resto>`` → ``ns=<índice>;<resto>``.

        El índice de un espacio de nombres lo asigna el servidor y puede cambiar entre arranques;
        la URI es estable. asyncua no resuelve ``nsu=`` en ``get_node``, así que se traduce aquí
        (el índice se recuerda por conexión). URI desconocida: error de ese nodo, no del enlace.
        """
        if not node_id.startswith("nsu="):
            return node_id
        uri, sep, rest = node_id[4:].partition(";")
        if not uri or not sep or not rest:
            raise PlcMemoryError(f"nodo {node_id}: formato nsu= inválido (nsu=<uri>;<id>)")
        if uri not in self._ns:
            try:
                self._ns[uri] = int(self._client.get_namespace_index(uri))
            except ValueError as exc:
                raise PlcMemoryError(
                    f"nodo {node_id}: el servidor no tiene el espacio de nombres {uri!r}"
                ) from exc
            except Exception as exc:  # noqa: BLE001
                raise self._translate(exc, node_id) from exc
        return f"ns={self._ns[uri]};{rest}"

    def _node_type(self, node: Any, node_id: str, plc_type: str, ua: Any) -> Any:
        if node_id not in self._types:
            vt = ua.VariantType
            numeric = {
                vt.Boolean, vt.SByte, vt.Byte, vt.Int16, vt.UInt16, vt.Int32, vt.UInt32,
                vt.Int64, vt.UInt64, vt.Float, vt.Double,
            }  # fmt: skip
            current = node.read_data_value().Value
            actual = current.VariantType if current is not None else None
            self._types[node_id] = actual if actual in numeric else _variant_for(ua, plc_type)
        return self._types[node_id]

    @staticmethod
    def _cast(vtype: Any, value: bool | int | float, ua: Any) -> bool | int | float:
        if vtype == ua.VariantType.Boolean:
            return bool(value)
        if vtype in (ua.VariantType.Float, ua.VariantType.Double):
            return float(value)
        return int(round(value))

    def _translate(self, exc: Exception, node_id: str) -> PlcMemoryError:
        """Estado malo del nodo → de esa señal; enlace caído o timeout → de todo el transporte."""
        ua, _ = _import_asyncua()
        if isinstance(exc, ua.UaStatusCodeError):
            links = {getattr(ua.StatusCodes, n, None) for n in _LINK_STATUS} - {None}
            if getattr(exc, "code", None) not in links:
                return PlcMemoryError(f"nodo {node_id}: {exc}")
        return self._comm_failure(exc)
