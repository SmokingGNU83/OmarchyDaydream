import math

import pytest

from omarchy_daydream.protocol import parse

# (start bit, width) of each field in the 160-bit big-endian bitstream
FIELDS = {
    "time": (0, 9), "seq": (9, 5),
    "oriX": (14, 13), "oriY": (27, 13), "oriZ": (40, 13),
    "accX": (53, 13), "accY": (66, 13), "accZ": (79, 13),
    "gyroX": (92, 13), "gyroY": (105, 13), "gyroZ": (118, 13),
    "touchX": (131, 8), "touchY": (139, 8),
}
BUTTONS = {"click": 0x01, "home": 0x02, "app": 0x04, "vol_down": 0x08, "vol_up": 0x10}


def pack(buttons=0, **fields) -> bytes:
    v = 0
    for name, val in fields.items():
        start, n = FIELDS[name]
        v |= (val & ((1 << n) - 1)) << (160 - start - n)
    v |= buttons << (160 - 8 * 19)  # byte 18
    return v.to_bytes(20, "big")


def test_rejects_wrong_length():
    with pytest.raises(ValueError):
        parse(b"\x00" * 19)


def test_touch_zero_is_none():
    assert parse(pack(touchX=0, touchY=0)).touch is None


def test_touch_normalised():
    assert parse(pack(touchX=255, touchY=128)).touch == (1.0, pytest.approx(128 / 255))


@pytest.mark.parametrize("name", list(BUTTONS))
def test_each_button_bit(name):
    p = parse(pack(buttons=BUTTONS[name]))
    flags = {n: getattr(p, n) for n in BUTTONS}
    assert flags == {n: n == name for n in BUTTONS}


def test_signed_orientation():
    assert parse(pack(oriX=0x1FFF)).ori[0] == pytest.approx(-1 * 2 * math.pi / 4095)


def test_seq_and_time():
    p = parse(pack(seq=31, time=511))
    assert (p.seq, p.time) == (31, 511)
