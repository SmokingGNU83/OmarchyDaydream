"""Decoder for the Daydream controller's 20-byte BLE notification packets."""
import math
from dataclasses import dataclass

PACKET_LEN = 20
_TOTAL_BITS = PACKET_LEN * 8

_ORI_SCALE = 2 * math.pi / 4095
_ACC_SCALE = 8 * 9.8 / 4095
_GYRO_SCALE = 2048 / 180 * math.pi / 4095


@dataclass(frozen=True)
class Packet:
    seq: int
    time: int
    ori: tuple[float, float, float]
    acc: tuple[float, float, float]
    gyro: tuple[float, float, float]
    touch: tuple[float, float] | None  # normalised 0..1; None when not touched
    click: bool
    home: bool
    app: bool
    vol_down: bool
    vol_up: bool


def _bits(v: int, start: int, n: int) -> int:
    """Unsigned n-bit field at `start` (bit 0 = MSB of byte 0)."""
    return (v >> (_TOTAL_BITS - start - n)) & ((1 << n) - 1)


def _signed13(v: int, start: int) -> int:
    raw = _bits(v, start, 13)
    return raw - (1 << 13) if raw & (1 << 12) else raw


def _vec(v: int, start: int, scale: float) -> tuple[float, float, float]:
    return tuple(_signed13(v, start + 13 * i) * scale for i in range(3))


def parse(data: bytes) -> Packet:
    if len(data) != PACKET_LEN:
        raise ValueError(f"expected {PACKET_LEN} bytes, got {len(data)}")
    v = int.from_bytes(data, "big")
    tx, ty = _bits(v, 131, 8), _bits(v, 139, 8)
    buttons = data[18]
    return Packet(
        seq=_bits(v, 9, 5),
        time=_bits(v, 0, 9),
        ori=_vec(v, 14, _ORI_SCALE),
        acc=_vec(v, 53, _ACC_SCALE),
        gyro=_vec(v, 92, _GYRO_SCALE),
        touch=None if tx == 0 and ty == 0 else (tx / 255, ty / 255),
        click=bool(buttons & 0x01),
        home=bool(buttons & 0x02),
        app=bool(buttons & 0x04),
        vol_down=bool(buttons & 0x08),
        vol_up=bool(buttons & 0x10),
    )
