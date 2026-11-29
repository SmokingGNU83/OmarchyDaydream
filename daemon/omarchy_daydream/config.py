"""Config defaults, merge, validation, atomic load/save and dotted-path set."""

import copy
import json
import os
import re
import tempfile
from pathlib import Path

from .keys import parse_combo

BUTTONS = ("click", "app", "home", "vol_up", "vol_down")

DEFAULTS = {
    "enabled": True,
    "address": None,
    "pointer": {"speed": 1.0, "accel": 0.5},
    "scroll": {"speed": 1.0, "edge": 0.2, "natural": False},
    "hold_ms": 450,
    "long_ms": 1500,
    "air": {"range": 25, "smoothing": 0.5, "idle_off_s": 60},
    "notify": {"connection": True, "low_battery": True},
    "buttons": {
        "click": {"press": {"type": "mouse", "button": "left"}},
        "app": {"tap": {"type": "mouse", "button": "right"},
                "hold": {"type": "key", "keys": "f"},
                "long": {"type": "air-toggle"}},
        "home": {"tap": {"type": "key", "keys": "playpause"},
                 "hold": {"type": "key", "keys": "alt+left"},
                 "long": {"type": "none"}},
        "vol_up": {"tap": {"type": "key", "keys": "volumeup"}, "repeat": True},
        "vol_down": {"tap": {"type": "key", "keys": "volumedown"}, "repeat": True},
    },
    "air_buttons": {
        "click": {"press": {"type": "inherit"}},
        "app": {"tap": {"type": "inherit"}, "hold": {"type": "inherit"},
                "long": {"type": "inherit"}},
        "home": {"tap": {"type": "air-recenter"}, "hold": {"type": "inherit"},
                 "long": {"type": "inherit"}},
        "vol_up": {"tap": {"type": "inherit"}},
        "vol_down": {"tap": {"type": "inherit"}},
    },
}

_SLOTS = {
    "click": ("press",),
    "app": ("tap", "hold", "long"),
    "home": ("tap", "hold", "long"),
    "vol_up": ("tap", "repeat"),
    "vol_down": ("tap", "repeat"),
}
AIR_ACTIONS = ("air-toggle", "air-recenter")
_MOUSE_BUTTONS = ("left", "right", "middle")
_ADDR_RE = re.compile(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}")


class ConfigError(ValueError):
    pass


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "omarchy-daydream" / "config.json"


def _merge(default, user):
    if isinstance(default, dict) and isinstance(user, dict):
        out = {k: copy.deepcopy(v) for k, v in default.items()}
        for k, v in user.items():
            out[k] = _merge(default[k], v) if k in default else copy.deepcopy(v)
        return out
    return copy.deepcopy(user)


def merge_defaults(user: dict) -> dict:
    """Deep-merge user over DEFAULTS.

    Action objects in ``buttons`` and ``air_buttons`` (``<button>.tap/hold/long/press``)
    replace wholesale. A config without ``long_ms`` (v0.1) gets one derived from its
    ``hold_ms``, so a long ``hold_ms`` still validates after the upgrade.
    """
    if not isinstance(user, dict):
        raise ConfigError("config: top level must be an object")
    out = copy.deepcopy(DEFAULTS)
    for k, v in user.items():
        if k not in DEFAULTS or not isinstance(DEFAULTS[k], dict) or not isinstance(v, dict):
            out[k] = copy.deepcopy(v)
        elif k in ("buttons", "air_buttons"):
            btns = out[k]
            for name, slots in v.items():
                if name in btns and isinstance(slots, dict):
                    for slot, val in slots.items():
                        btns[name][slot] = copy.deepcopy(val)
                else:
                    btns[name] = copy.deepcopy(slots)
        else:
            out[k] = _merge(DEFAULTS[k], v)
    if "long_ms" not in user and _is_num(out["hold_ms"]):
        out["long_ms"] = min(4000, max(DEFAULTS["long_ms"], out["hold_ms"] + 500))
    return out


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_keys(obj, allowed, path):
    if not isinstance(obj, dict):
        raise ConfigError(f"{path}: must be an object")
    for k in obj:
        if k not in allowed:
            raise ConfigError(f"{path}.{k}: unknown key" if path else f"{k}: unknown key")


def _check_range(obj, key, lo, hi, path):
    v = obj.get(key)
    if not _is_num(v) or not lo <= v <= hi:
        raise ConfigError(f"{path}.{key}: must be a number between {lo} and {hi}")


def _check_bool(obj, key, path):
    if not isinstance(obj.get(key), bool):
        raise ConfigError(f"{path}.{key}: must be true or false")


def _check_action(a, path, allow_inherit=False):
    if not isinstance(a, dict):
        raise ConfigError(f"{path}: must be an action object")
    t = a.get("type")
    if t == "mouse":
        _check_keys(a, ("type", "button"), path)
        if a.get("button") not in _MOUSE_BUTTONS:
            raise ConfigError(f"{path}.button: must be one of {', '.join(_MOUSE_BUTTONS)}")
    elif t == "key":
        _check_keys(a, ("type", "keys"), path)
        try:
            parse_combo(a.get("keys"))
        except ValueError as e:
            raise ConfigError(f"{path}.keys: {e}") from None
    elif t == "command":
        _check_keys(a, ("type", "command"), path)
        c = a.get("command")
        if not isinstance(c, str) or not c.strip() or len(c) > 1000:
            raise ConfigError(f"{path}.command: must be a non-empty string of at most 1000 characters")
    elif t == "none" or t in AIR_ACTIONS or (allow_inherit and t == "inherit"):
        _check_keys(a, ("type",), path)
    else:
        types = "mouse, key, command, air-toggle, air-recenter, none"
        if allow_inherit:
            types += ", inherit"
        raise ConfigError(f"{path}.type: must be one of {types}")


def validate(cfg: dict) -> None:
    _check_keys(cfg, DEFAULTS.keys(), "")
    for k in DEFAULTS:
        if k not in cfg:
            raise ConfigError(f"{k}: missing")
    _check_bool(cfg, "enabled", "")
    addr = cfg["address"]
    if addr is not None and not (isinstance(addr, str) and _ADDR_RE.fullmatch(addr)):
        raise ConfigError("address: must be null or XX:XX:XX:XX:XX:XX")
    for sec, rules in (("pointer", {"speed": (0.1, 5), "accel": (0, 2)}),
                       ("scroll", {"speed": (0.1, 5), "edge": (0, 0.45)})):
        _check_keys(cfg[sec], DEFAULTS[sec].keys(), sec)
        for key, (lo, hi) in rules.items():
            _check_range(cfg[sec], key, lo, hi, sec)
    _check_bool(cfg["scroll"], "natural", "scroll")
    hm = cfg["hold_ms"]
    if not _is_num(hm) or not 150 <= hm <= 2000:
        raise ConfigError("hold_ms: must be a number between 150 and 2000")
    lm = cfg["long_ms"]
    if not _is_num(lm):
        raise ConfigError("long_ms: must be a number between 800 and 4000")
    if lm <= hm:
        raise ConfigError("long_ms: must be greater than hold_ms")
    if not 800 <= lm <= 4000:
        raise ConfigError("long_ms: must be a number between 800 and 4000")
    _check_keys(cfg["air"], DEFAULTS["air"].keys(), "air")
    for key, (lo, hi) in {"range": (8, 60), "smoothing": (0.05, 1.0),
                          "idle_off_s": (0, 600)}.items():
        _check_range(cfg["air"], key, lo, hi, "air")
    _check_keys(cfg["notify"], DEFAULTS["notify"].keys(), "notify")
    for key in DEFAULTS["notify"]:
        _check_bool(cfg["notify"], key, "notify")
    btns = cfg["buttons"]
    _check_keys(btns, BUTTONS, "buttons")
    for name in BUTTONS:
        if name not in btns:
            raise ConfigError(f"buttons.{name}: missing")
        _check_keys(btns[name], _SLOTS[name], f"buttons.{name}")
        for slot in _SLOTS[name]:
            p = f"buttons.{name}.{slot}"
            if slot not in btns[name]:
                raise ConfigError(f"{p}: missing")
            if slot == "repeat":
                _check_bool(btns[name], "repeat", f"buttons.{name}")
            else:
                _check_action(btns[name][slot], p)
    abtns = cfg["air_buttons"]
    _check_keys(abtns, BUTTONS, "air_buttons")
    for name in BUTTONS:
        if name not in abtns:
            raise ConfigError(f"air_buttons.{name}: missing")
        slots = tuple(s for s in _SLOTS[name] if s != "repeat")
        _check_keys(abtns[name], slots, f"air_buttons.{name}")
        for slot in slots:
            p = f"air_buttons.{name}.{slot}"
            if slot not in abtns[name]:
                raise ConfigError(f"{p}: missing")
            _check_action(abtns[name][slot], p, allow_inherit=True)


def load(path: Path | None = None) -> dict:
    path = Path(path) if path else config_path()
    if not path.exists():
        cfg = copy.deepcopy(DEFAULTS)
        save(cfg, path)
        return cfg
    try:
        user = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path}: {e}") from None
    cfg = merge_defaults(user)
    validate(cfg)
    return cfg


def save(cfg: dict, path: Path | None = None) -> None:
    validate(cfg)
    path = Path(path) if path else config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_path(cfg: dict, dotted: str, value) -> dict:
    parts = dotted.split(".") if isinstance(dotted, str) else []
    if not parts or not all(parts):
        raise ConfigError(f"{dotted!r}: invalid path")
    new = copy.deepcopy(cfg)
    node = new
    for i, p in enumerate(parts[:-1]):
        if not isinstance(node, dict) or p not in node or not isinstance(node[p], dict):
            raise ConfigError(f"{'.'.join(parts[:i + 1])}: no such config section")
        node = node[p]
    leaf = parts[-1]
    if leaf not in node and not (len(parts) == 3 and parts[0] in ("buttons", "air_buttons")):
        raise ConfigError(f"{dotted}: unknown config key")
    node[leaf] = copy.deepcopy(value)
    validate(new)
    return new
