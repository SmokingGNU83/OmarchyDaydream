import json
import os
import time

from omarchy_daydream import control, status
from omarchy_daydream import __version__


def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))


def _assert_stopped(d):
    assert d == {"version": __version__, "state": "stopped", "battery": None,
                 "address": None, "error": None, "updated": None, "air": False}


def test_status_missing_file(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    _assert_stopped(status.read_status(service_state=lambda: "active"))


def test_status_garbage_file(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    p = status.status_path()
    p.parent.mkdir(parents=True)
    for junk in ("not json{", "[1,2]", '{"state": 5}', ""):
        p.write_text(junk)
        _assert_stopped(status.read_status(service_state=lambda: "active"))


def test_status_stale_file(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    status.write_status("connected", battery=50, address="AA:BB:CC:DD:EE:FF", error=None)
    now = time.time() + 11
    _assert_stopped(status.read_status(now=now, service_state=lambda: "active"))


def test_status_fresh(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    status.write_status("connected", battery=72, address="AA:BB:CC:DD:EE:FF", error=None)
    d = status.read_status(service_state=lambda: "active")
    assert d["state"] == "connected" and d["battery"] == 72
    assert d["address"] == "AA:BB:CC:DD:EE:FF" and d["error"] is None
    assert d["version"] == __version__ and isinstance(d["updated"], float)
    assert set(d) == {"version", "state", "battery", "address", "error", "updated", "air"}


def test_status_fresh_but_service_inactive(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    status.write_status("connected", battery=72, address=None, error=None)
    _assert_stopped(status.read_status(service_state=lambda: "inactive"))


def test_status_service_check_raising_is_stopped(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    status.write_status("connected", battery=72, address=None, error=None)

    def boom():
        raise RuntimeError("x")
    _assert_stopped(status.read_status(service_state=boom))


def test_systemctl_state_exception(monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError
    monkeypatch.setattr(status.subprocess, "run", boom)
    assert status._systemctl_state() == "unknown"


def test_systemctl_state_reads_is_active(monkeypatch):
    class R:
        stdout = "activating\n"
    seen = []
    monkeypatch.setattr(status.subprocess, "run", lambda argv, **k: seen.append(argv) or R())
    assert status._systemctl_state() == "activating"
    assert seen == [["systemctl", "--user", "is-active", "omarchy-daydream"]]


UINPUT_MSG = "Cannot open /dev/uinput"


def test_dead_daemon_error_stays_visible(monkeypatch, tmp_path):
    # the daemon wrote its fatal error and exited; systemd is restarting it or gave up
    _env(monkeypatch, tmp_path)
    status.write_status("error", battery=None, address=None, error=UINPUT_MSG)
    later = time.time() + 600  # long past the stale window: the daemon is not writing
    for unit in ("activating", "failed"):
        d = status.read_status(now=later, service_state=lambda: unit)
        assert d["state"] == "stopped" and d["error"] == UINPUT_MSG
        assert d["battery"] is None and d["address"] is None


def test_inactive_service_hides_old_error(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    status.write_status("error", battery=None, address=None, error=UINPUT_MSG)
    _assert_stopped(status.read_status(service_state=lambda: "inactive"))


def test_failed_service_with_non_error_status_is_plain_stopped(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    status.write_status("connected", battery=50, address=None, error=None)
    _assert_stopped(status.read_status(service_state=lambda: "failed"))


def test_control_take_once(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    assert control.take() is None
    control.request("pair")
    assert oct(control.control_path().parent.stat().st_mode & 0o777) == "0o700"
    c = control.take()
    assert c["cmd"] == "pair"
    assert control.take() is None


def test_control_stale_ignored(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    control.request("forget")
    p = control.control_path()
    d = json.loads(p.read_text())
    d["ts"] = time.time() - 31
    p.write_text(json.dumps(d))
    assert control.take() is None
    assert not p.exists()


def test_control_bad_command(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    import pytest
    with pytest.raises(ValueError):
        control.request("explode")


def _write_raw(updated, state="connected"):
    p = status.status_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('{"version":"0.1.0","state":%s,"battery":1,"address":null,'
                 '"error":null,"updated":%s}' % (json.dumps(state), updated))


def test_status_nan_updated_stopped(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    for v in ("NaN", "Infinity", "-Infinity"):
        _write_raw(v)
        _assert_stopped(status.read_status(service_state=lambda: "active"))


def test_status_future_updated_stopped(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    _write_raw(time.time() + 60)
    _assert_stopped(status.read_status(service_state=lambda: "active"))


def test_status_unknown_state_stopped(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    _write_raw(time.time(), state="banana")
    _assert_stopped(status.read_status(service_state=lambda: "active"))


def test_version_matches_manifest():
    from pathlib import Path
    manifest = json.loads((Path(__file__).parent.parent / "manifest.json").read_text())
    assert __version__ == manifest["version"]


def test_status_has_air(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    status.write_status("connected", battery=72, address=None, error=None, air=True)
    assert json.loads(status.status_path().read_text())["air"] is True
    assert status.read_status(service_state=lambda: "active")["air"] is True
    status.write_status("connected", battery=72, address=None, error=None)
    assert status.read_status(service_state=lambda: "active")["air"] is False
    assert status._stopped()["air"] is False
    raw = json.loads(status.status_path().read_text())
    for junk in ("yes", 1, None, [True]):
        raw["air"] = junk
        status.status_path().write_text(json.dumps(raw))
        d = status.read_status(service_state=lambda: "active")
        assert d["state"] == "connected" and d["air"] is False
    del raw["air"]
    status.status_path().write_text(json.dumps(raw))
    assert status.read_status(service_state=lambda: "active")["air"] is False


def test_control_accepts_air_commands(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    for cmd in ("air-on", "air-off", "air-toggle", "air-recenter"):
        control.request(cmd)
        assert control.take()["cmd"] == cmd
