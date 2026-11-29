"""Key-name -> evdev code table. Uses evdev.ecodes when importable, otherwise a bundled table."""

_FALLBACK = {
    "ctrl": 29, "shift": 42, "alt": 56, "super": 125, "up": 103, "down": 108,
    "left": 105, "right": 106, "esc": 1, "space": 57, "enter": 28, "tab": 15,
    "backspace": 14, "playpause": 164, "next": 163, "previous": 165,
    "stop": 166, "volumeup": 115, "volumedown": 114, "mute": 113, "a": 30,
    "b": 48, "c": 46, "d": 32, "e": 18, "f": 33, "g": 34, "h": 35, "i": 23,
    "j": 36, "k": 37, "l": 38, "m": 50, "n": 49, "o": 24, "p": 25, "q": 16,
    "r": 19, "s": 31, "t": 20, "u": 22, "v": 47, "w": 17, "x": 45, "y": 21,
    "z": 44, "0": 11, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8,
    "8": 9, "9": 10, "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63,
    "f6": 64, "f7": 65, "f8": 66, "f9": 67, "f10": 68, "f11": 87, "f12": 88,
    "f13": 183, "f14": 184, "f15": 185, "f16": 186, "f17": 187, "f18": 188,
    "f19": 189, "f20": 190, "f21": 191, "f22": 192, "f23": 193, "f24": 194,
}

# Names whose evdev constant is not simply KEY_<NAME>.
_ECODE_NAMES = {
    "ctrl": "KEY_LEFTCTRL", "shift": "KEY_LEFTSHIFT", "alt": "KEY_LEFTALT",
    "super": "KEY_LEFTMETA", "next": "KEY_NEXTSONG", "previous": "KEY_PREVIOUSSONG",
    "stop": "KEY_STOPCD",
}


def _from_evdev() -> dict:
    from evdev import ecodes
    return {n: getattr(ecodes, _ECODE_NAMES.get(n, "KEY_" + n.upper())) for n in _FALLBACK}


def _build() -> dict:
    try:
        return _from_evdev()
    except ImportError:
        return dict(_FALLBACK)


KEYS: dict = _build()


def parse_combo(s: str) -> list:
    """'ctrl+shift+t' -> [KEY_LEFTCTRL, KEY_LEFTSHIFT, KEY_T]. ValueError on unknown/empty."""
    if not isinstance(s, str) or not s.strip():
        raise ValueError("empty key combo")
    out = []
    for part in s.split("+"):
        name = part.strip()
        if not name:
            raise ValueError(f"empty key name in combo {s!r}")
        if name not in KEYS:
            raise ValueError(f"unknown key name {name!r}")
        out.append(KEYS[name])
    return out
