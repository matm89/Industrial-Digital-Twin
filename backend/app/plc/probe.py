"""Sondeo de solo lectura de un PLC: comprueba el enlace antes de usar el gemelo.

Uso (los valores de host, rack, slot, DB y offsets los fija el usuario; nada se inventa aquí)::

    python -m app.plc.probe s7 --host 192.0.2.10 --rack 0 --slot 1 --read M:0:INT --read DB1:4:REAL
    python -m app.plc.probe s7 --host 192.0.2.10 --read M:10.3:BOOL
    python -m app.plc.probe opcua --url opc.tcp://192.0.2.10:4840 --node "nsu=urn:x;s=Var"
    python -m app.plc.probe plcsim --instance Twin --tag DB_TwinToPLC.Tank01.Level

Formato de ``--read``: ``<M|DB<n>>:<offset>[.<bit>]:<TIPO>``. Nunca escribe: los adaptadores se
crean con ``allow_writes=False`` y esta herramienta no llama a ``write``. Código de salida 0 si
todas las lecturas fueron bien, 1 si alguna falló, 2 si los argumentos o las librerías fallan.
Sin credenciales en la línea de órdenes: la contraseña OPC UA se lee de la variable de entorno
cuyo nombre se da en ``--password-env``.
"""

import argparse
import functools
import os
import re
import struct
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.mapping.codec import decode, get_bit
from app.mapping.models import PLC_TYPES
from app.plc.adapter_base import AdapterUnavailable
from app.plc.memory import PlcMemory, PlcMemoryError

_SPEC = re.compile(
    r"^(?P<area>M|DB(?P<db>\d+)):(?P<off>\d+)(?:\.(?P<bit>[0-7]))?:(?P<type>[A-Z]+)$"
)


@dataclass(frozen=True)
class S7Read:
    area: str
    db: int | None
    offset: int
    bit: int | None
    plc_type: str

    @property
    def label(self) -> str:
        where = "M" if self.area == "M" else f"DB{self.db}"
        pos = f"{self.offset}" + (f".{self.bit}" if self.bit is not None else "")
        return f"{where}:{pos}:{self.plc_type}"


def parse_read(spec: str) -> S7Read:
    m = _SPEC.match(spec.strip())
    if m is None:
        raise ValueError(f"lectura inválida {spec!r}: usa M:0:INT, DB1:4:REAL o M:10.3:BOOL")
    plc_type = m["type"]
    if plc_type not in PLC_TYPES:
        raise ValueError(f"tipo desconocido {plc_type!r} (válidos: {', '.join(PLC_TYPES)})")
    bit = int(m["bit"]) if m["bit"] is not None else None
    if plc_type == "BOOL" and bit is None:
        raise ValueError("BOOL exige bit: M:10.3:BOOL")
    if plc_type != "BOOL" and bit is not None:
        raise ValueError("solo BOOL lleva bit")
    is_db = m["area"] != "M"
    db = int(m["db"]) if is_db else None
    if db is not None and not 1 <= db <= 65_535:
        raise ValueError("número de DB fuera de rango (1-65535)")
    return S7Read("DB" if is_db else "M", db, int(m["off"]), bit, plc_type)


def read_s7(plc: PlcMemory, item: S7Read) -> bool | float:
    size = 1 if item.plc_type == "BOOL" else PLC_TYPES[item.plc_type][0]
    data = plc.read(item.area, item.db, item.offset, size)
    if item.plc_type == "BOOL":
        return get_bit(data[0], item.bit or 0)
    return decode(item.plc_type, data)


def _report(label: str, fn: Callable[[], object]) -> bool:
    try:
        print(f"OK    {label} = {fn()}")
        return True
    except (PlcMemoryError, ValueError, struct.error) as exc:
        print(f"FALLO {label}: {exc}")
        return False


def run_s7(args: argparse.Namespace) -> int:
    from app.plc.s7_adapter import S7Memory

    items = [parse_read(s) for s in args.read]
    plc = S7Memory(
        args.host, rack=args.rack, slot=args.slot, port=args.port, timeout_s=args.timeout
    )
    try:
        plc.connect()
    except PlcMemoryError as exc:
        print(
            f"FALLO conexión S7 {args.host}:{args.port} (rack {args.rack}, slot {args.slot}): {exc}"
        )
        return 1
    try:
        print(f"Conectado a S7 {args.host}:{args.port} (rack {args.rack}, slot {args.slot})")
        results = [_report(i.label, functools.partial(read_s7, plc, i)) for i in items]
    finally:
        plc.close()
    return 0 if all(results) else 1


def run_opcua(args: argparse.Namespace) -> int:
    from app.plc.opcua_adapter import OpcUaNodes

    password = None
    if args.password_env:
        password = os.environ.get(args.password_env)
        if password is None:
            print(f"La variable de entorno {args.password_env} no está definida")
            return 2
    nodes = OpcUaNodes(args.url, username=args.username, password=password, timeout_s=args.timeout)
    try:
        nodes.connect()
    except PlcMemoryError as exc:
        print(f"FALLO conexión OPC UA {args.url}: {exc}")
        return 1
    try:
        print(f"Conectado a OPC UA {args.url}")
        results = [_report(n, functools.partial(nodes.read, n)) for n in args.node]
    finally:
        nodes.close()
    return 0 if all(results) else 1


def run_plcsim(args: argparse.Namespace) -> int:
    from app.plc.plcsim_adapter import PlcSimTags

    tags = PlcSimTags(args.instance, api_dll=args.api_dll)
    try:
        tags.connect()
    except PlcMemoryError as exc:
        print(f"FALLO conexión PLCSIM Advanced {args.instance!r}: {exc}")
        return 1
    try:
        print(f"Conectado a PLCSIM Advanced {args.instance!r} ({tags.operating_state})")
        results = [_report(t, functools.partial(tags.read, t)) for t in args.tag]
    finally:
        tags.close()
    return 0 if all(results) else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.plc.probe", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="transport", required=True)
    s7 = sub.add_parser("s7", help="S7comm (marcas y DB)")
    s7.add_argument("--host", required=True)
    s7.add_argument("--rack", type=int, default=0)
    s7.add_argument("--slot", type=int, default=1)
    s7.add_argument("--port", type=int, default=102)
    s7.add_argument("--timeout", type=float, default=2.0)
    s7.add_argument("--read", action="append", default=[], metavar="ÁREA:OFFSET:TIPO")
    s7.set_defaults(func=run_s7)
    ua = sub.add_parser("opcua", help="OPC UA por NodeId")
    ua.add_argument("--url", required=True)
    ua.add_argument("--node", action="append", default=[], metavar="NODEID")
    ua.add_argument("--username")
    ua.add_argument("--password-env", metavar="VARIABLE")
    ua.add_argument("--timeout", type=float, default=2.0)
    ua.set_defaults(func=run_opcua)
    sim = sub.add_parser("plcsim", help="S7-PLCSIM Advanced por nombre simbólico (Windows)")
    sim.add_argument("--instance", required=True, help="Nombre de la instancia registrada")
    sim.add_argument("--tag", action="append", default=[], metavar="DB.MIEMBRO")
    sim.add_argument("--api-dll", help="Ruta de la DLL de la API (por defecto, la instalada)")
    sim.set_defaults(func=run_plcsim)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    wanted = {"s7": "read", "opcua": "node", "plcsim": "tag"}[args.transport]
    if not getattr(args, wanted):
        print("Indica al menos una lectura (--read / --node / --tag)")
        return 2
    try:
        return int(args.func(args))
    except AdapterUnavailable as exc:
        print(exc)
        return 2
    except ValueError as exc:
        print(exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
