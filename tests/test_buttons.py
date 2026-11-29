import json
import logging

from omarchy_daydream import buttons, status
from omarchy_daydream.protocol import parse
from test_daemon import make_packet


def pk(b=0):
    return parse(make_packet(buttons=b))


def read():
    return json.loads(buttons.buttons_path().read_text())


def count_writes(monkeypatch):
    calls = []
    real = status.atomic_write_json
    monkeypatch.setattr(status, "atomic_write_json", lambda p, o: (calls.append(o), real(p, o)))
    return calls


def test_writes_on_change_only(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    calls = count_writes(monkeypatch)
    pub = buttons.ButtonsPublisher()
    for _ in range(3):
        pub.update(pk(0x01))
    assert len(calls) == 1
    assert read() == {"click": True, "app": False, "home": False,
                      "vol_up": False, "vol_down": False, "seq": 1}


def test_seq_increments(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    pub = buttons.ButtonsPublisher()
    pub.update(pk(0x01))
    pub.update(pk(0x03))
    assert read()["seq"] == 2 and read()["home"] is True
    pub.update(pk(0x00))
    assert read()["seq"] == 3


def test_clear_writes_all_false_once(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    calls = count_writes(monkeypatch)
    pub = buttons.ButtonsPublisher()
    pub.update(pk(0x04))
    pub.clear()
    pub.clear()
    assert len(calls) == 2
    d = read()
    assert not any(d[k] for k in ("click", "app", "home", "vol_up", "vol_down"))


def test_write_error_never_raises(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    fail = {"on": True}
    real = status.atomic_write_json

    def flaky(p, o):
        if fail["on"]:
            raise OSError("disk full")
        real(p, o)

    monkeypatch.setattr(status, "atomic_write_json", flaky)
    pub = buttons.ButtonsPublisher()
    with caplog.at_level(logging.WARNING, logger="omarchy_daydream"):
        pub.update(pk(0x01))
        pub.update(pk(0x02))
        pub.clear()
    assert len([r for r in caplog.records if "buttons" in r.getMessage()]) == 1
    fail["on"] = False
    pub.update(pk(0x01))  # recovers and retries
    assert read()["click"] is True
