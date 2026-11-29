"""Pure pointing maths: controller orientation -> point on a monitor.

Validated on hardware (variant x+, y+, no axis swap); the signs must not change.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

STILL_RAD_S = 0.2
STILL_WINDOW_S = 1.0

Matrix = list[list[float]]


def rotmat(ori: tuple[float, float, float]) -> Matrix:
    """Axis-angle vector (radians) -> 3x3 rotation matrix (Rodrigues)."""
    ang = math.sqrt(ori[0] ** 2 + ori[1] ** 2 + ori[2] ** 2)
    if ang < 1e-9:
        return [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    x, y, z = (c / ang for c in ori)
    c, s, C = math.cos(ang), math.sin(ang), 1 - math.cos(ang)
    return [[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
            [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
            [z * x * C - y * s, z * y * C + x * s, c + z * z * C]]


def _transpose(a: Matrix) -> Matrix:
    return [[a[j][i] for j in range(3)] for i in range(3)]


def _mul(a: Matrix, b: Matrix) -> Matrix:
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def aim(R0: Matrix, ori: tuple[float, float, float]) -> tuple[float, float]:
    """(yaw_deg, pitch_deg) of the controller's forward axis in the R0 frame."""
    R = _mul(_transpose(R0), rotmat(ori))
    fx, fy, fz = -R[0][2], -R[1][2], -R[2][2]
    yaw = math.degrees(math.atan2(fx, -fz))
    pitch = math.degrees(math.atan2(fy, math.hypot(fx, fz)))
    return yaw, pitch


@dataclass(frozen=True)
class Monitor:
    x: float
    y: float
    w: float
    h: float


def to_screen(yaw: float, pitch: float, mon: Monitor, range_deg: float) -> tuple[float, float]:
    """Map yaw/pitch to a clamped point; same degrees-per-pixel on both axes."""
    x = mon.x + mon.w / 2 + (yaw / range_deg) * (mon.w / 2)
    y = mon.y + mon.h / 2 - (pitch / range_deg) * (mon.w / 2)
    x = min(max(x, mon.x), mon.x + mon.w - 1)
    y = min(max(y, mon.y), mon.y + mon.h - 1)
    return x, y


class Smoother:
    """Exponential moving average: s += alpha * (t - s)."""

    def __init__(self, alpha: float, start: tuple[float, float]):
        self.alpha = alpha
        self.x, self.y = start

    def step(self, target: tuple[float, float]) -> tuple[float, float]:
        self.x += self.alpha * (target[0] - self.x)
        self.y += self.alpha * (target[1] - self.y)
        return self.x, self.y


class Stillness:
    """Tracks the start of the current unbroken stretch of |gyro| < threshold."""

    def __init__(self, threshold_rad_s: float = STILL_RAD_S, window_s: float = STILL_WINDOW_S):
        self.threshold = threshold_rad_s
        self.window_s = window_s
        self._since: float | None = None

    def feed(self, gyro: tuple[float, float, float], now: float) -> None:
        if math.sqrt(gyro[0] ** 2 + gyro[1] ** 2 + gyro[2] ** 2) < self.threshold:
            if self._since is None:
                self._since = now
        else:
            self._since = None

    def reset(self) -> None:
        """Break the current stretch (other activity counts as motion)."""
        self._since = None

    def still_since(self) -> float | None:
        return self._since
