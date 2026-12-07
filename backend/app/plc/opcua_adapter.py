"""Adaptador OPC UA real (asyncua, API síncrona) por NodeId. Implementa ``NodeAccess``.

Lee y escribe variables tipadas de un servidor OPC UA: el servidor de un S7-1500, el de OpenPLC
o la pasarela del laboratorio. La librería es opcional: ``pip install ".[opcua]"``.

- Las lecturas exigen calidad buena; un nodo con estado malo falla esa señal, no el transporte.
- Al escribir se usa el tipo real del nodo (se consulta una vez y se recuerda), de modo que un
  servidor con ``Double`` donde el mapping dice ``REAL`` no rechaza la escritura.
- Credenciales: usuario/contraseña opcionales que recibe quien construye el adaptador (desde el
  almacén de credenciales); nunca viven en el código ni en el mapping.
- Seguridad: con ``OpcUaSecurity`` se conecta al endpoint de la política y el modo elegidos con el
  certificado de cliente de la app, y solo si el certificado que presenta el servidor está
  confiado. Sin ella, canal sin cifrar (política None).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.mapping.nodeid import nodeid_problem
from app.plc.adapter_base import AdapterUnavailable, Clock, ReconnectingAdapter
from app.plc.memory import PlcMemoryError
from app.plc.pki import (
    CertificateInfo,
    ClientIdentity,
    certificate_info,
    first_der_certificate,
    thumbprint,
)

# política (nombre en la app) → URI OPC UA y nombre de la clase de asyncua
POLICY_URIS = {
    "None": "http://opcfoundation.org/UA/SecurityPolicy#None",
    "Basic128Rsa15": "http://opcfoundation.org/UA/SecurityPolicy#Basic128Rsa15",
    "Basic256": "http://opcfoundation.org/UA/SecurityPolicy#Basic256",
    "Basic256Sha256": "http://opcfoundation.org/UA/SecurityPolicy#Basic256Sha256",
    "Aes128Sha256RsaOaep": "http://opcfoundation.org/UA/SecurityPolicy#Aes128_Sha256_RsaOaep",
    "Aes256Sha256RsaPss": "http://opcfoundation.org/UA/SecurityPolicy#Aes256_Sha256_RsaPss",
}
POLICY_BY_URI = {uri: name for name, uri in POLICY_URIS.items()}
DEPRECATED_POLICIES = frozenset({"Basic128Rsa15", "Basic256"})  # SHA-1: obsoletas en OPC UA 1.04
MODES = {1: "None", 2: "Sign", 3: "SignAndEncrypt"}
TOKEN_TYPES = {0: "Anonymous", 1: "UserName", 2: "Certificate", 3: "IssuedToken"}


class OpcUaSecurityError(Exception):
    """El servidor no ofrece la seguridad elegida o su certificado no está confiado."""


@dataclass(frozen=True)
class OpcUaSecurity:
    """Seguridad del canal: política, modo, identidad del cliente y qué servidores se aceptan."""

    policy: str  # nombre de POLICY_URIS, distinto de "None"
    mode: str  # "Sign" o "SignAndEncrypt"
    identity: ClientIdentity = field(repr=False)
    is_trusted: Callable[[bytes], bool] = field(repr=False)


@dataclass(frozen=True)
class EndpointInfo:
    """Un endpoint que anuncia el servidor (lo que se elige en «Conexión PLC»)."""

    endpoint_url: str
    security_policy: str | None  # nombre de la app; None si asyncua no la soporta
    security_policy_uri: str
    security_mode: str
    security_level: int
    supported: bool
    deprecated: bool
    user_tokens: list[str]
    server_certificate: CertificateInfo | None
    trusted: bool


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


# DataType estándar (espacio de nombres 0) por identificador numérico
_STD_TYPES = {
    1: "Boolean", 2: "SByte", 3: "Byte", 4: "Int16", 5: "UInt16", 6: "Int32", 7: "UInt32",
    8: "Int64", 9: "UInt64", 10: "Float", 11: "Double", 12: "String", 13: "DateTime",
    15: "ByteString", 26: "Number", 27: "Integer", 28: "UInteger",
}  # fmt: skip
MAX_CHILDREN = 2000  # tope de hijos por nodo al navegar

Scalar = bool | int | float | str | None


@dataclass(frozen=True)
class BrowseItem:
    """Un hijo de un nodo, tal como se muestra en el explorador OPC UA."""

    node_id: str  # ns=<índice>;... (lo que asyncua entiende sin traducir)
    stable_id: str  # nsu=<uri>;... (no cambia si el servidor renumera sus espacios)
    browse_name: str
    display_name: str
    node_class: str  # Object, Variable, Method…
    data_type: str | None = None
    value: Scalar = None
    has_children: bool = False


@dataclass(frozen=True)
class NodeInfo:
    """Lo que el servidor dice de un NodeId del mapping (para comprobarlo)."""

    node_id: str
    exists: bool
    node_class: str | None = None
    data_type: str | None = None
    value: Scalar = None
    error: str | None = None


def _scalar(value: Any) -> Scalar:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return value[:200]
    return None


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
        security: OpcUaSecurity | None = None,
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
        self.security = security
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
        if self.security is not None:
            self._apply_security(client, self.security)
        client.connect()
        self._up = True

    @staticmethod
    def _apply_security(client: Any, sec: OpcUaSecurity) -> None:
        """Elige el endpoint de la política/modo pedidos y comprueba el certificado del servidor."""
        ua, _ = _import_asyncua()
        from asyncua.crypto import security_policies

        uri = POLICY_URIS[sec.policy]
        mode = getattr(ua.MessageSecurityMode, sec.mode)
        endpoints = client.connect_and_get_server_endpoints()
        chosen = next(
            (e for e in endpoints if e.SecurityPolicyUri == uri and e.SecurityMode == mode), None
        )
        if chosen is None:
            offered = sorted(
                {
                    f"{POLICY_BY_URI.get(e.SecurityPolicyUri, e.SecurityPolicyUri)}/"
                    f"{MODES.get(int(e.SecurityMode), e.SecurityMode)}"
                    for e in endpoints
                }
            )
            raise OpcUaSecurityError(
                f"el servidor no ofrece {sec.policy}/{sec.mode} (ofrece: {', '.join(offered)})"
            )
        if not chosen.ServerCertificate:
            raise OpcUaSecurityError("el servidor no presenta certificado en ese endpoint")
        server_der = first_der_certificate(bytes(chosen.ServerCertificate))
        if not sec.is_trusted(server_der):
            info = certificate_info(server_der)
            raise OpcUaSecurityError(
                "el certificado del servidor no está confiado (huella SHA-256 "
                f"{info.thumbprint_sha256[:16]}…): confíalo en Conexión PLC → Seguridad OPC UA"
            )
        client.application_uri = sec.identity.application_uri
        policy_cls = getattr(security_policies, f"SecurityPolicy{sec.policy}")
        client.set_security(
            policy_cls,
            certificate=sec.identity.certificate_der,
            private_key=sec.identity.private_key_der,
            server_certificate=server_der,
            mode=mode,
        )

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

    # ------------------------------------------------------------------ explorar (solo lectura)
    def browse(self, node_id: str | None = None) -> list[BrowseItem]:
        """Hijos de ``node_id`` (por defecto, la carpeta Objects) con tipo y valor actual."""
        with self._lock:
            self._ensure()
            ua, _ = _import_asyncua()
            start = "i=85" if node_id is None else self._resolve(node_id)  # 85 = Objects
            try:
                parent = self._client.get_node(start)
                refs = list(parent.get_children_descriptions())
                if not refs:  # sin hijos o nodo inexistente (el servidor no lo distingue aquí)
                    status = self._client.read_attributes([parent], ua.AttributeIds.NodeClass)
                    if status[0].StatusCode.is_bad():
                        raise PlcMemoryError(f"nodo {node_id}: {status[0].StatusCode.name}")
                refs = refs[:MAX_CHILDREN]
                ns_array = list(self._client.get_namespace_array())
                ids = [
                    ua.NodeId(r.NodeId.Identifier, r.NodeId.NamespaceIndex, r.NodeId.NodeIdType)
                    for r in refs
                ]
                variables = [i for i, r in enumerate(refs) if r.NodeClass == ua.NodeClass.Variable]
                types, values = self._types_and_values([ids[i] for i in variables], ua)
            except PlcMemoryError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise self._translate(exc, node_id or "Objects") from exc
            by_index = {i: n for n, i in enumerate(variables)}
            items: list[BrowseItem] = []
            for i, (ref, nid) in enumerate(zip(refs, ids, strict=True)):
                n = by_index.get(i)
                dtype = types[n] if n is not None else None
                ncls = ua.NodeClass(ref.NodeClass).name
                items.append(
                    BrowseItem(
                        node_id=nid.to_string(),
                        stable_id=self._stable(nid, ns_array),
                        browse_name=ref.BrowseName.Name or "",
                        display_name=ref.DisplayName.Text or ref.BrowseName.Name or "",
                        node_class=ncls,
                        data_type=dtype,
                        value=values[n] if n is not None else None,
                        # una variable escalar no se despliega; un struct de un DB, sí
                        has_children=ncls in ("Object", "View")
                        or (ncls == "Variable" and dtype not in _STD_TYPES.values()),
                    )
                )
            return items

    def inspect(self, node_ids: list[str]) -> list[NodeInfo]:
        """Clase, tipo y valor de cada NodeId; un NodeId malo o inexistente no corta el resto."""
        with self._lock:
            self._ensure()
            ua, _ = _import_asyncua()
            out: dict[int, NodeInfo] = {}
            pending: list[tuple[int, str, str]] = []
            for k, nid in enumerate(node_ids):
                try:
                    pending.append((k, nid, self._resolve(nid)))
                except PlcMemoryError as exc:
                    out[k] = NodeInfo(nid, exists=False, error=str(exc))
            if pending:
                try:
                    nodes = [self._client.get_node(r) for _, _, r in pending]
                    classes = self._client.read_attributes(nodes, ua.AttributeIds.NodeClass)
                    found = [n for n, dv in enumerate(classes) if not dv.StatusCode.is_bad()]
                    types, values = self._types_and_values([pending[n][2] for n in found], ua)
                except Exception as exc:  # noqa: BLE001
                    raise self._translate(exc, pending[0][1]) from exc
                pos = {n: j for j, n in enumerate(found)}
                for n, (k, nid, _) in enumerate(pending):
                    j = pos.get(n)
                    if j is None:
                        out[k] = NodeInfo(nid, exists=False, error=f"{classes[n].StatusCode.name}")
                        continue
                    out[k] = NodeInfo(
                        nid,
                        exists=True,
                        node_class=ua.NodeClass(classes[n].Value.Value).name,
                        data_type=types[j],
                        value=values[j],
                    )
            return [out[k] for k in range(len(node_ids))]

    def _types_and_values(self, ids: list[Any], ua: Any) -> tuple[list[str | None], list[Scalar]]:
        """DataType (por nombre) y valor actual de varias variables, en pocas peticiones."""
        if not ids:
            return [], []
        nodes = [self._client.get_node(i) for i in ids]
        dts = self._client.read_attributes(nodes, ua.AttributeIds.DataType)
        vals = self._client.read_attributes(nodes, ua.AttributeIds.Value)
        names: list[str | None] = []
        unknown: dict[int, Any] = {}
        for n, dv in enumerate(dts):
            dt = dv.Value.Value if dv.Value is not None and not dv.StatusCode.is_bad() else None
            if dt is None:
                names.append(None)
            elif dt.NamespaceIndex == 0 and dt.Identifier in _STD_TYPES:
                names.append(_STD_TYPES[dt.Identifier])
            else:
                names.append(None)
                unknown[n] = dt
        if unknown:  # tipos propios (structs, UDT): su BrowseName
            dt_nodes = [self._client.get_node(dt) for dt in unknown.values()]
            bns = self._client.read_attributes(dt_nodes, ua.AttributeIds.BrowseName)
            for n, dv in zip(unknown, bns, strict=True):
                qn = dv.Value.Value if dv.Value is not None else None
                names[n] = getattr(qn, "Name", None) or unknown[n].to_string()
        values = [
            None if dv.StatusCode.is_bad() or dv.Value is None else _scalar(dv.Value.Value)
            for dv in vals
        ]
        return names, values

    @staticmethod
    def _stable(nid: Any, ns_array: list[str]) -> str:
        text: str = nid.to_string()
        idx = nid.NamespaceIndex
        if idx == 0 or idx >= len(ns_array):
            return text
        return f"nsu={ns_array[idx]};" + text.split(";", 1)[1]

    def _resolve(self, node_id: str) -> str:
        """``nsu=<uri>;<resto>`` → ``ns=<índice>;<resto>``.

        El índice de un espacio de nombres lo asigna el servidor y puede cambiar entre arranques;
        la URI es estable. asyncua no resuelve ``nsu=`` en ``get_node``, así que se traduce aquí
        (el índice se recuerda por conexión). URI desconocida: error de ese nodo, no del enlace.
        Un NodeId mal escrito también es error de esa señal: el enlace sigue sano.
        """
        problem = nodeid_problem(node_id)
        if problem is not None:
            raise PlcMemoryError(f"nodo {problem}")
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
        if isinstance(exc, ua.UaStringParsingError):  # NodeId que la librería no entiende
            return PlcMemoryError(f"nodo {node_id}: NodeId inválido ({exc})")
        if isinstance(exc, ua.UaStatusCodeError):
            links = {getattr(ua.StatusCodes, n, None) for n in _LINK_STATUS} - {None}
            if getattr(exc, "code", None) not in links:
                return PlcMemoryError(f"nodo {node_id}: {exc}")
        return self._comm_failure(exc)


def _fetch_endpoints(url: str, timeout_s: float, client_factory: Any) -> list[Any]:
    """GetEndpoints por un canal sin cifrar y sin sesión (así lo pide OPC UA para descubrir)."""
    _, Client = _import_asyncua()
    if client_factory is not None:
        return list(client_factory().connect_and_get_server_endpoints())
    client = Client(url, timeout=timeout_s, sync_wrapper_timeout=timeout_s + 1.0)
    try:
        return list(client.connect_and_get_server_endpoints())
    finally:
        client._stop_own_tloop()  # el envoltorio síncrono deja un hilo con su bucle


def list_endpoints(
    url: str,
    *,
    timeout_s: float = 2.0,
    is_trusted: Callable[[bytes], bool] = lambda _der: False,
    client_factory: Any = None,
) -> list[EndpointInfo]:
    """Endpoints que anuncia el servidor, sin repetir política/modo, del más seguro al menos."""
    out: list[EndpointInfo] = []
    seen: set[tuple[str, int]] = set()
    for e in _fetch_endpoints(url, timeout_s, client_factory):
        key = (e.SecurityPolicyUri, int(e.SecurityMode))
        if key in seen:  # el mismo endpoint anunciado por varias URLs/interfaces
            continue
        seen.add(key)
        name = POLICY_BY_URI.get(e.SecurityPolicyUri)
        cert_info: CertificateInfo | None = None
        trusted = False
        if e.ServerCertificate:
            der = first_der_certificate(bytes(e.ServerCertificate))
            cert_info = certificate_info(der)
            trusted = is_trusted(der)
        tokens = {
            TOKEN_TYPES.get(int(t.TokenType), str(t.TokenType)) for t in e.UserIdentityTokens or []
        }
        out.append(
            EndpointInfo(
                endpoint_url=e.EndpointUrl or url,
                security_policy=name,
                security_policy_uri=e.SecurityPolicyUri,
                security_mode=MODES.get(int(e.SecurityMode), str(e.SecurityMode)),
                security_level=int(e.SecurityLevel or 0),
                supported=name is not None,
                deprecated=name in DEPRECATED_POLICIES,
                user_tokens=sorted(tokens),
                server_certificate=cert_info,
                trusted=trusted,
            )
        )
    out.sort(key=lambda x: (-x.security_level, x.security_policy_uri, x.security_mode))
    return out


def server_certificate(
    url: str, thumb: str, *, timeout_s: float = 2.0, client_factory: Any = None
) -> bytes:
    """El certificado DER que presenta ``url`` con la huella ``thumb`` (para confiarlo)."""
    for e in _fetch_endpoints(url, timeout_s, client_factory):
        if e.ServerCertificate:
            der = first_der_certificate(bytes(e.ServerCertificate))
            if thumbprint(der) == thumb:
                return der
    raise OpcUaSecurityError("el servidor no presenta un certificado con esa huella")
