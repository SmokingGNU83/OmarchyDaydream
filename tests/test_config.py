import copy
import json

import pytest

from omarchy_daydream import config
from omarchy_daydream.config import DEFAULTS, ConfigError, load, merge_defaults, save, set_path, validate


def test_defaults_validate():
    validate(DEFAULTS)
    assert DEFAULTS["buttons"]["app"]["hold"] == {"type": "key", "keys": "f"}


def test_partial_config_merges_defaults():
    assert merge_defaults({"pointer": {"speed": 2}})["pointer"] == {"speed": 2, "accel": 0.5}


def test_merge_does_not_mutate():
    before = copy.deepcopy(DEFAULTS)
    user = {"buttons": {"home": {"tap": {"type": "command", "command": "x"}}}}
    user_before = copy.deepcopy(user)
    out = merge_defaults(user)
    assert DEFAULTS == before
    assert user == user_before
    out["pointer"]["speed"] = 9
    assert DEFAULTS == before


def test_action_replaced_wholesale():
    out = merge_defaults({"buttons": {"app": {"tap": {"type": "command", "command": "x"}}}})
    assert out["buttons"]["app"]["tap"] == {"type": "command", "command": "x"}
    assert out["buttons"]["app"]["hold"] == DEFAULTS["buttons"]["app"]["hold"]
    validate(out)


def test_load_creates_defaults(tmp_path):
    p = tmp_path / "sub" / "config.json"
    assert load(p) == DEFAULTS
    assert json.loads(p.read_text()) == DEFAULTS


def test_load_partial(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"hold_ms": 600}')
    cfg = load(p)
    assert cfg["hold_ms"] == 600 and cfg["pointer"] == DEFAULTS["pointer"]


def test_invalid_keeps_last_good(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"hold_ms": "x"}')
    with pytest.raises(ConfigError, match="hold_ms"):
        load(p)


def test_malformed_json(tmp_path):
    p = tmp_path / "c.json"
    p.write_text("{nope")
    with pytest.raises(ConfigError):
        load(p)


def test_unknown_keys_rejected():
    with pytest.raises(ConfigError, match="pointr"):
        validate(merge_defaults({"pointr": {}}))
    with pytest.raises(ConfigError, match="spd"):
        validate(merge_defaults({"pointer": {"spd": 1}}))


def test_set_rejects_unknown_key_name(tmp_path):
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "buttons.home.tap", {"type": "key", "keys": "hyper+q"})
    p = tmp_path / "c.json"
    save(DEFAULTS, p)
    before = p.read_text()
    with pytest.raises(ConfigError):
        save(set_path(DEFAULTS, "buttons.home.tap", {"type": "key", "keys": "hyper+q"}), p)
    assert p.read_text() == before


def test_set_rejects_hold_on_click():
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "buttons.click.hold", {"type": "none"})


def test_set_scalar():
    assert set_path(DEFAULTS, "scroll.edge", 0)["scroll"]["edge"] == 0


def test_set_does_not_mutate():
    before = copy.deepcopy(DEFAULTS)
    set_path(DEFAULTS, "hold_ms", 500)
    assert DEFAULTS == before


def test_set_bad_path():
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "pointer.nope", 1)
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "nope.x", 1)
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "", 1)


@pytest.mark.parametrize("path,value", [
    ("pointer.speed", 0.05), ("pointer.speed", 6), ("pointer.accel", 3),
    ("scroll.speed", 0), ("scroll.edge", 0.5), ("hold_ms", 100), ("hold_ms", 2001),
    ("hold_ms", True), ("enabled", "yes"), ("scroll.natural", 1),
    ("notify.connection", None), ("address", "nope"), ("address", 5),
    ("address", "AA:BB:CC:DD:EE:FF\n"),
    ("buttons.vol_up.repeat", "x"),
    ("buttons.app.tap", {"type": "mouse", "button": "x"}),
    ("buttons.app.tap", {"type": "command", "command": ""}),
    ("buttons.app.tap", {"type": "command", "command": "x" * 1001}),
    ("buttons.app.tap", {"type": "bogus"}),
    ("buttons.app.tap", {"type": "key", "keys": ""}),
    ("buttons.app.tap", "none"),
])
def test_invalid_values(path, value):
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, path, value)


@pytest.mark.parametrize("path,value", [
    ("pointer.speed", 0.1), ("pointer.speed", 5), ("scroll.edge", 0.45),
    ("hold_ms", 150), ("address", None), ("address", "AA:BB:CC:DD:EE:FF"),
    ("buttons.app.tap", {"type": "none"}),
    ("buttons.app.tap", {"type": "command", "command": "omarchy menu"}),
    ("buttons.click.press", {"type": "mouse", "button": "middle"}),
    ("buttons.vol_up.repeat", False),
])
def test_valid_values(path, value):
    assert set_path(DEFAULTS, path, value)


def test_save_atomic(tmp_path):
    p = tmp_path / "c.json"
    save(DEFAULTS, p)
    save(set_path(DEFAULTS, "hold_ms", 500), p)
    assert [f.name for f in tmp_path.iterdir()] == ["c.json"]
    assert json.loads(p.read_text())["hold_ms"] == 500
    assert p.read_text().startswith("{\n  ")


def test_config_path(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.config_path() == tmp_path / "omarchy-daydream" / "config.json"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config.config_path() == tmp_path / ".config" / "omarchy-daydream" / "config.json"


def test_defaults_have_air():
    assert DEFAULTS["buttons"]["app"]["long"] == {"type": "air-toggle"}
    assert DEFAULTS["air_buttons"]["home"]["tap"] == {"type": "air-recenter"}
    assert DEFAULTS["air_buttons"]["app"]["tap"] == {"type": "inherit"}
    assert "repeat" not in DEFAULTS["air_buttons"]["vol_up"]


def test_v01_config_upgrades():
    user = {"hold_ms": 450, "buttons": {"home": {"tap": {"type": "key", "keys": "space"}}}}
    cfg = merge_defaults(user)
    validate(cfg)
    assert cfg["buttons"]["home"]["tap"] == {"type": "key", "keys": "space"}
    assert cfg["air"]["range"] == 25
    assert cfg["buttons"]["app"]["long"] == {"type": "air-toggle"}


def test_inherit_only_in_air_buttons():
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "buttons.app.tap", {"type": "inherit"})
    set_path(DEFAULTS, "air_buttons.app.tap", {"type": "inherit"})


def test_air_actions_valid_anywhere():
    set_path(DEFAULTS, "buttons.click.press", {"type": "air-recenter"})
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "buttons.click.press", {"type": "air-toggle", "x": 1})


def test_long_ms_must_exceed_hold_ms():
    with pytest.raises(ConfigError, match="long_ms: must be greater than hold_ms"):
        set_path(DEFAULTS, "long_ms", 400)
    cfg = copy.deepcopy(DEFAULTS)
    cfg["hold_ms"] = 1600
    cfg["long_ms"] = 1500
    with pytest.raises(ConfigError, match="long_ms: must be greater than hold_ms"):
        validate(cfg)


def test_air_ranges():
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "air.range", 7)
    set_path(DEFAULTS, "air.range", 60)
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "air.smoothing", 0)
    set_path(DEFAULTS, "air.idle_off_s", 0)
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "air.idle_off_s", 601)


def test_set_air_buttons_leaf():
    set_path(DEFAULTS, "air_buttons.home.hold", {"type": "none"})
    with pytest.raises(ConfigError):
        set_path(DEFAULTS, "air_buttons.vol_up.repeat", True)


# -- v0.1 upgrade: long_ms derived from hold_ms when absent ---------------------

def test_merge_derives_long_ms_from_large_hold_ms():
    cfg = merge_defaults({"hold_ms": 1600})
    assert cfg["long_ms"] == 2100
    validate(cfg)


def test_merge_derives_long_ms_floor_and_cap():
    assert merge_defaults({"hold_ms": 450})["long_ms"] == 1500
    assert merge_defaults({})["long_ms"] == 1500
    assert merge_defaults({"hold_ms": 2000})["long_ms"] == 2500
    assert merge_defaults({"hold_ms": 3900})["long_ms"] == 4000  # invalid hold_ms, still capped


def test_merge_keeps_explicit_long_ms():
    assert merge_defaults({"hold_ms": 1600, "long_ms": 1000})["long_ms"] == 1000
    assert merge_defaults({"hold_ms": 450, "long_ms": 3000})["long_ms"] == 3000


def test_merge_invalid_hold_ms_left_for_validation():
    cfg = merge_defaults({"hold_ms": "slow"})
    assert cfg["long_ms"] == 1500
    with pytest.raises(ConfigError, match="hold_ms: must be a number"):
        validate(cfg)


def test_v01_config_with_long_hold_loads(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"hold_ms": 1800}))
    cfg = load(p)
    assert cfg["hold_ms"] == 1800 and cfg["long_ms"] == 2300
