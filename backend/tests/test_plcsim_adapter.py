"""Adaptador PLCSIM Advanced con una instancia falsa (la API real solo existe en Windows)."""

import sys
from pathlib import Path

import pytest

from app.plc.adapter_base import AdapterUnavailable
from app.plc.memory import PlcCommError, PlcMemoryError
from app.plc.plcsim_adapter import (
    DLL_NAME,
    PlcSimError,
    PlcSimTags,
    _load_api,
    find_api_dll,
)

LEVEL = "DB_TwinToPLC.Tank01.Level"
OPEN = "DB_PLCToTwin.Valve01.Open"


class FakeInstance:
    """Instancia registrada en un Runtime Manager falso."""

    def __init__(self, state: str = "Run", tags: dict[str, bool | int | float] | None = None):
        self.state = state
        self.tags = dict(tags if tags is not None else {LEVEL: 0.0, OPEN: True})
        self.tag_list_loaded = False
        self.closed = False
        self.writes: list[tuple[str, str, bool | int | float]] = []
        self.fail: Exception | None = None

    def operating_state(self) -> str:
        return self.state

    def update_tag_list(self) -> None:
        self.tag_list_loaded = True

    def read(self, tag: str) -> bool | int | float:
        if self.fail is not None:
            raise self.fail
        if tag not in self.tags:
            raise PlcSimError("DoesNotExist", tag)
        return self.tags[tag]

    def write(self, tag: str, plc_type: str, value: bool | int | float) -> None:
        if self.fail is not None:
            raise self.fail
        if tag not in self.tags:
            raise PlcSimError("SREC_DOES_NOT_EXIST", tag)
        self.writes.append((tag, plc_type, value))
        self.tags[tag] = value

    def close(self) -> None:
        self.closed = True


class Runtime:
    """Runtime Manager falso: instancias registradas por nombre."""

    def __init__(self, **instances: FakeInstance) -> None:
        self.instances = instances
        self.calls = 0

    def __call__(self, name: str) -> FakeInstance:
        self.calls += 1
        if name not in self.instances:
            raise PlcSimError("DoesNotExist", f"instancia {name}")
        return self.instances[name]


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def make(inst: FakeInstance | None = None, **kw: object) -> tuple[PlcSimTags, FakeInstance]:
    inst = inst or FakeInstance()
    return PlcSimTags("Twin", connector=Runtime(Twin=inst), **kw), inst  # type: ignore[arg-type]


def test_connects_loads_the_tag_list_and_reads_by_symbol() -> None:
    tags, inst = make()
    assert not tags.connected
    assert tags.read(OPEN) is True
    assert tags.connected and inst.tag_list_loaded and tags.operating_state == "Run"


def test_unknown_tag_fails_the_signal_not_the_link() -> None:
    tags, _ = make()
    with pytest.raises(PlcMemoryError) as err:
        tags.read("DB_X.Nope")
    assert not isinstance(err.value, PlcCommError)
    assert tags.connected


def test_unknown_instance_is_a_link_failure_with_backoff() -> None:
    clock = Clock()
    runtime = Runtime()
    tags = PlcSimTags("Twin", connector=runtime, reconnect_s=2.0, clock=clock)
    with pytest.raises(PlcCommError, match="instancia Twin"):
        tags.read(LEVEL)
    with pytest.raises(PlcCommError, match="reintento"):
        tags.read(LEVEL)
    assert runtime.calls == 1
    clock.t = 2.5
    with pytest.raises(PlcCommError):
        tags.read(LEVEL)
    assert runtime.calls == 2


@pytest.mark.parametrize("state", ["Off", "ShuttingDown", "InvalidOperatingState"])
def test_instance_without_memory_is_not_connected(state: str) -> None:
    tags, inst = make(FakeInstance(state=state))
    with pytest.raises(PlcCommError, match="InstanceNotRunning"):
        tags.connect()
    assert inst.closed and not tags.connected


def test_stopped_instance_is_readable() -> None:
    tags, _ = make(FakeInstance(state="Stop"))
    assert tags.read(LEVEL) == 0.0


def test_runtime_error_on_read_drops_the_link() -> None:
    tags, inst = make()
    tags.connect()
    inst.fail = PlcSimError("ConnectionError", "pipe cerrada")
    with pytest.raises(PlcCommError, match="ConnectionError"):
        tags.read(LEVEL)
    assert inst.closed and not tags.connected


def test_unexpected_exception_is_a_link_failure() -> None:
    tags, inst = make()
    tags.connect()
    inst.fail = RuntimeError("COM")
    with pytest.raises(PlcCommError):
        tags.read(LEVEL)


def test_writes_are_vetoed_by_default() -> None:
    tags, inst = make()
    with pytest.raises(PlcMemoryError, match="no autorizada"):
        tags.write(LEVEL, "REAL", 1.5)
    assert inst.writes == []


def test_write_when_allowed_and_type_errors_stay_on_the_signal() -> None:
    tags, inst = make()
    tags.allow_writes = True
    tags.write(LEVEL, "REAL", 1.5)
    assert inst.writes == [(LEVEL, "REAL", 1.5)]
    inst.fail = PlcSimError("TypeMismatch", "Bool")
    with pytest.raises(PlcMemoryError) as err:
        tags.write(LEVEL, "REAL", 2.0)
    assert not isinstance(err.value, PlcCommError) and tags.connected


def test_non_numeric_value_fails_the_signal() -> None:
    tags, _ = make(FakeInstance(tags={LEVEL: "texto"}))  # type: ignore[dict-item]
    with pytest.raises(PlcMemoryError, match="tipo no soportado"):
        tags.read(LEVEL)


def test_close_releases_the_instance() -> None:
    tags, inst = make()
    tags.connect()
    tags.close()
    assert inst.closed and not tags.connected


def test_find_api_dll_picks_the_newest_version(tmp_path: Path) -> None:
    assert find_api_dll(tmp_path) is None
    for version in ("5.0", "7.0", "10.0"):
        (tmp_path / version).mkdir()
        (tmp_path / version / DLL_NAME).write_bytes(b"")
    found = find_api_dll(tmp_path)
    assert found is not None and found.parent.name == "10.0"


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows depende de la instalación")
def test_real_api_is_windows_only() -> None:
    with pytest.raises(AdapterUnavailable, match="Windows"):
        _load_api(None)
