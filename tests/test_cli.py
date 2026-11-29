import json

from omarchy_daydream import cli, config, control, status


def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))


def test_cli_config_set_roundtrip(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    assert cli.main(["config", "set", "pointer.speed", "2.5"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True}
    assert cli.main(["config", "get", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["pointer"]["speed"] == 2.5


def test_cli_config_set_invalid(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    config.load()
    before = config.config_path().read_text()
    assert cli.main(["config", "set", "pointer.speed", "99"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["error"]
    assert config.config_path().read_text() == before


def test_cli_config_set_raw_string(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    assert cli.main(["config", "set", "address", "AA:BB:CC:DD:EE:FF"]) == 0
    capsys.readouterr()
    assert config.load()["address"] == "AA:BB:CC:DD:EE:FF"


def test_cli_config_get_broken_config(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    p = config.config_path()
    p.parent.mkdir(parents=True)
    p.write_text("{nope")
    assert cli.main(["config", "get", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_cli_status_json_stopped(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    assert cli.main(["status", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["state"] == "stopped" and d["battery"] is None


def test_cli_status_human(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    monkeypatch.setattr(status, "_systemctl_state", lambda: "active")
    status.write_status("connected", battery=72, address="AA:BB:CC:DD:EE:FF", error=None)
    monkeypatch.setattr(cli, "read_status", lambda: status.read_status(service_state=lambda: "active"))
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and "connected" in out and "72%" in out


def test_cli_pair_and_forget(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    config.save({**config.load(), "address": "AA:BB:CC:DD:EE:FF"})
    assert cli.main(["pair"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True}
    assert control.take()["cmd"] == "pair"
    assert cli.main(["forget"]) == 0
    capsys.readouterr()
    assert config.load()["address"] is None
    assert control.take()["cmd"] == "forget"


def test_cli_enable_disable(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    assert cli.main(["disable"]) == 0
    assert config.load()["enabled"] is False
    assert cli.main(["enable"]) == 0
    assert config.load()["enabled"] is True
    capsys.readouterr()


def test_cli_restart_passthrough(monkeypatch):
    calls = []

    class R:
        returncode = 3
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, **k: calls.append(cmd) or R())
    assert cli.main(["restart"]) == 3
    assert calls == [["systemctl", "--user", "restart", "omarchy-daydream"]]


def test_cli_doctor(monkeypatch, capsys):
    monkeypatch.setattr(cli, "doctor_checks", lambda: [
        ("ok thing", True, ""), ("bad thing", False, "do X")])
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "✓ ok thing" in out and "✗ bad thing" in out and "do X" in out
    monkeypatch.setattr(cli, "doctor_checks", lambda: [("ok", True, "")])
    assert cli.main(["doctor"]) == 0


def test_doctor_missing_binary_is_failure(monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError
    monkeypatch.setattr(cli.subprocess, "run", boom)
    res = cli.doctor_checks()
    assert any(not ok and hint for _, ok, hint in res)


def test_cli_forget_request_failure(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)

    def boom(cmd):
        raise OSError("disk full")
    monkeypatch.setattr(cli.control, "request", boom)
    assert cli.main(["forget"]) == 1
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    d = json.loads(lines[0])
    assert d["ok"] is False and "disk full" in d["error"]


def test_cli_forget_single_line(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    assert cli.main(["forget"]) == 0
    assert capsys.readouterr().out == '{"ok": true}\n'


def test_cli_status_json_strict(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "read_status", lambda: {"updated": float("nan")})
    import pytest
    with pytest.raises(ValueError):
        cli.main(["status", "--json"])


def test_cli_air_commands(monkeypatch, tmp_path, capsys):
    import pytest
    _env(monkeypatch, tmp_path)
    for arg, cmd in (("on", "air-on"), ("off", "air-off"), ("toggle", "air-toggle"),
                     ("recenter", "air-recenter")):
        assert cli.main(["air", arg]) == 0
        assert json.loads(capsys.readouterr().out) == {"ok": True}
        assert control.take()["cmd"] == cmd
    with pytest.raises(SystemExit) as e:
        cli.main(["air", "sideways"])
    assert e.value.code == 2
    assert control.take() is None


def test_cli_air_request_failure(monkeypatch, tmp_path, capsys):
    _env(monkeypatch, tmp_path)

    def boom(cmd):
        raise OSError("read-only")

    monkeypatch.setattr(control, "request", boom)
    assert cli.main(["air", "on"]) == 1
    assert json.loads(capsys.readouterr().out) == {"ok": False, "error": "read-only"}
