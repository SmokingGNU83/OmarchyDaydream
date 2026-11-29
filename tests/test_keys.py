import pytest

from omarchy_daydream import keys
from omarchy_daydream.keys import KEYS, parse_combo


def test_parse_combo_basic():
    assert parse_combo("ctrl+w") == [KEYS["ctrl"], KEYS["w"]]


def test_parse_combo_three():
    assert parse_combo("ctrl+shift+t") == [KEYS["ctrl"], KEYS["shift"], KEYS["t"]]


def test_parse_combo_unknown():
    with pytest.raises(ValueError):
        parse_combo("ctrl+banana")


@pytest.mark.parametrize("bad", ["", "ctrl+", "+w", "ctrl++w"])
def test_parse_combo_empty(bad):
    with pytest.raises(ValueError):
        parse_combo(bad)


def test_required_names_present():
    names = (["ctrl", "shift", "alt", "super", "up", "down", "left", "right",
              "esc", "space", "enter", "tab", "backspace", "playpause", "next",
              "previous", "stop", "volumeup", "volumedown", "mute"]
             + [chr(c) for c in range(ord("a"), ord("z") + 1)]
             + list("0123456789") + [f"f{i}" for i in range(1, 25)])
    for n in names:
        assert n in KEYS


def test_fallback_matches_evdev():
    pytest.importorskip("evdev")
    assert keys._FALLBACK == keys._from_evdev()
