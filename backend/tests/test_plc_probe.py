"""Sondeo de solo lectura: formato de lecturas y salida contra servidores locales."""

import pytest

from app.plc.probe import main, parse_read

pytest.importorskip("snap7")
from tests.test_s7_adapter import FakeServer  # noqa: E402


def test_parse_read_formats() -> None:
    r = parse_read("DB12:4:REAL")
    assert (r.area, r.db, r.offset, r.bit, r.plc_type) == ("DB", 12, 4, None, "REAL")
    r = parse_read("M:10.3:BOOL")
    assert (r.area, r.db, r.offset, r.bit) == ("M", None, 10, 3)
    assert parse_read("M:0:INT").label == "M:0:INT"


@pytest.mark.parametrize(
    "bad", ["", "M:0", "X:0:INT", "M:0:FOO", "M:1:BOOL", "M:1.2:INT", "DB0:0:INT", "M:0.8:BOOL"]
)
def test_parse_read_rejects(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_read(bad)


def test_probe_s7_reads_and_never_writes(capsys: pytest.CaptureFixture[str]) -> None:
    srv = FakeServer()
    srv.mk[0:2] = (1234).to_bytes(2, "big")
    srv.mk[10] = 0b0000_1000
    srv.start()
    try:
        before = bytes(srv.mk)
        code = main(
            ["s7", "--host", "127.0.0.1", "--port", str(srv.port), "--timeout", "1",
             "--read", "M:0:INT", "--read", "M:10.3:BOOL", "--read", "M:10.2:BOOL"]
        )  # fmt: skip
        out = capsys.readouterr().out
        assert code == 0
        assert "M:0:INT = 1234.0" in out
        assert "M:10.3:BOOL = True" in out and "M:10.2:BOOL = False" in out
        assert bytes(srv.mk) == before
    finally:
        srv.stop()


def test_probe_s7_partial_failure_and_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    srv = FakeServer()
    srv.start()
    try:
        base = ["s7", "--host", "127.0.0.1", "--port", str(srv.port), "--timeout", "1"]
        assert main([*base, "--read", "M:0:INT", "--read", "DB99:0:INT"]) == 1
        out = capsys.readouterr().out
        assert "OK    M:0:INT" in out and "FALLO DB99:0:INT" in out
        assert main([*base]) == 2  # sin lecturas
        assert main([*base, "--read", "M:0:FOO"]) == 2
    finally:
        srv.stop()


def test_probe_connection_refused_is_exit_1(capsys: pytest.CaptureFixture[str]) -> None:
    from tests.test_s7_adapter import free_port

    code = main(["s7", "--host", "127.0.0.1", "--port", str(free_port()), "--timeout", "0.5",
                 "--read", "M:0:INT"])  # fmt: skip
    assert code == 1
    assert "FALLO conexión S7" in capsys.readouterr().out


def test_probe_opcua_missing_password_env(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ITWIN_NOPE", raising=False)
    code = main(["opcua", "--url", "opc.tcp://127.0.0.1:1", "--node", "ns=2;s=x",
                 "--username", "u", "--password-env", "ITWIN_NOPE"])  # fmt: skip
    assert code == 2
