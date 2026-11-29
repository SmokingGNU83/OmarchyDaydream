"""Pure gesture state machine: decoded packets + time in, input events out."""
import copy
import math
from dataclasses import dataclass
from typing import Union

from .protocol import Packet

SKIP_PACKETS = 2        # packets ignored after touch-down
DEAD_ZONE = 0.004       # normalised units; per-axis, both must be below to drop
BASE_GAIN = 900         # pixels per normalised unit at speed 1
ACCEL_REF = 0.03        # |d| at which the accel curve gains `accel`
ACCEL_CAP = 3
SCROLL_GAIN = 2400      # hi-res units per normalised unit at speed 1
VOL_FIRST = 0.40        # seconds from press to first repeat
VOL_PERIOD = 0.08
_EPS = 1e-9

_NONE = {"type": "none"}
_BUTTON_NAMES = ("click", "home", "app", "vol_down", "vol_up")


@dataclass(frozen=True)
class Move:
    dx: int
    dy: int


@dataclass(frozen=True)
class Scroll:
    v: int  # hi-res units, positive = up
    h: int  # positive = right


@dataclass(frozen=True)
class Press:
    action: dict


@dataclass(frozen=True)
class Release:
    action: dict


@dataclass(frozen=True)
class Fire:
    action: dict


Event = Union[Move, Scroll, Press, Release, Fire]


def _is_none(action: dict) -> bool:
    return action.get("type") == "none"


@dataclass
class _Held:
    """An App/Home press: its layer and long action are decided at press."""
    t0: float
    air: bool
    long: dict
    fired: bool = False   # hold (long none) or long (long mapped) already fired


class Gestures:
    def __init__(self, cfg: dict):
        self._cfg = copy.deepcopy(cfg)
        self._air = False
        self._arm()
        self._clear()

    def _arm(self) -> None:
        # A button only counts once it has been seen released: one still held when packets
        # start (Home held for pairing) or across a reset must not fire.
        self._prev = {n: False for n in _BUTTON_NAMES}
        self._armed = {n: False for n in _BUTTON_NAMES}

    def _clear(self) -> None:
        self._anchor: tuple[float, float] | None = None
        self._zone: str | None = None
        self._skip = 0
        self._reanchor = False
        self._rem = [0.0, 0.0]
        self._hold: dict[str, _Held] = {}
        self._rep: dict[str, tuple[float, int, dict]] = {}  # name -> (press t, repeats, action)
        self._click_action: dict | None = None             # mouse action pressed by click

    def update_config(self, cfg: dict) -> None:
        self._cfg = copy.deepcopy(cfg)

    @property
    def air(self) -> bool:
        return self._air

    def set_air(self, on: bool) -> None:
        # The mode itself is owned by the caller (the air mouse); reset() leaves it alone.
        on = bool(on)
        if self._air and not on and self._zone == "p":
            self._reanchor = True   # finger is down: pick up from its next position, no jump
        self._air = on

    def _act(self, name: str, slot: str, air: bool) -> dict:
        """Effective action: the air_buttons override in air mode unless it is inherit."""
        if air:
            act = self._cfg.get("air_buttons", {}).get(name, {}).get(slot)
            if act is not None and act.get("type") != "inherit":
                return act
        return self._cfg["buttons"][name][slot]

    def reset(self) -> list[Event]:
        out: list[Event] = []
        if self._click_action is not None:
            out.append(Release(self._click_action))
        self._arm()
        self._clear()
        return out

    def tick(self, now: float) -> list[Event]:
        out: list[Event] = []
        hold_s = self._cfg["hold_ms"] / 1000
        long_s = self._cfg["long_ms"] / 1000
        for name, h in self._hold.items():
            if h.fired:
                continue
            if _is_none(h.long):   # v0.1: hold fires while held
                if now + _EPS >= h.t0 + hold_s:
                    h.fired = True
                    act = self._act(name, "hold", h.air)
                    if not _is_none(act):
                        out.append(Fire(act))
            elif now + _EPS >= h.t0 + long_s:   # long mapped: hold waits for the release
                h.fired = True
                out.append(Fire(h.long))
        for name, (t0, n, act) in list(self._rep.items()):
            while now + _EPS >= t0 + VOL_FIRST + n * VOL_PERIOD:
                n += 1
                out.append(Fire(act))
            self._rep[name] = (t0, n, act)
        return out

    def feed(self, p: Packet, now: float) -> list[Event]:
        out = self.tick(now)
        out += self._buttons(p, now)
        out += self._touch(p.touch)
        return out

    # -- buttons ---------------------------------------------------------
    def _buttons(self, p: Packet, now: float) -> list[Event]:
        out: list[Event] = []
        btns = self._cfg["buttons"]
        air = self._air
        for name in _BUTTON_NAMES:
            down, was = getattr(p, name), self._prev[name]
            self._prev[name] = down
            if not self._armed[name]:
                self._armed[name] = not down
                continue
            if down == was:
                continue
            if name == "click":
                if down:
                    act = self._act("click", "press", air)
                    if act.get("type") == "mouse":   # a real button: down now, up on release
                        self._click_action = act
                        out.append(Press(act))
                    elif not _is_none(act):          # key/command: fired once on press
                        out.append(Fire(act))
                elif self._click_action is not None:
                    out.append(Release(self._click_action))
                    self._click_action = None
            elif name in ("home", "app"):
                if down:
                    self._hold[name] = _Held(now, air, self._act(name, "long", air))
                else:
                    h = self._hold.pop(name, None)
                    if h is None or h.fired:
                        continue
                    held = now + _EPS >= h.t0 + self._cfg["hold_ms"] / 1000
                    # long none: a hold would already have fired from tick()
                    act = self._act(name, "hold" if held else "tap", h.air)
                    if not _is_none(act):
                        out.append(Fire(act))
            else:
                if down:
                    act = self._act(name, "tap", air)
                    if not _is_none(act):
                        out.append(Fire(act))
                        if btns[name]["repeat"]:   # repeat is never overridden by air_buttons
                            self._rep[name] = (now, 0, act)
                else:
                    self._rep.pop(name, None)
        return out

    # -- touch -----------------------------------------------------------
    def _touch(self, touch) -> list[Event]:
        if touch is None:
            self._anchor = self._zone = None
            self._reanchor = False
            self._rem = [0.0, 0.0]
            return []
        x, y = touch
        if self._anchor is None:
            edge = self._cfg["scroll"]["edge"]
            if edge > 0 and x >= 1 - edge:
                self._zone = "v"
            elif edge > 0 and y >= 1 - edge:
                self._zone = "h"
            else:
                self._zone = "p"
            self._anchor = (x, y)
            self._skip = SKIP_PACKETS
            self._rem = [0.0, 0.0]
            return []
        if self._reanchor or (self._air and self._zone == "p"):
            # aiming: the pad does not point, but follow the finger so leaving air mode
            # mid-touch resumes from where it is, not from where it landed
            # (the touch-down skip is spent by packets seen while aiming; a re-anchor has none)
            self._skip = 0 if self._reanchor else max(0, self._skip - 1)
            self._reanchor = False
            self._anchor = (x, y)
            self._rem = [0.0, 0.0]
            return []
        dx, dy = x - self._anchor[0], y - self._anchor[1]
        if self._skip > 0:
            self._anchor = (x, y)
            self._skip -= 1
            return []
        if self._zone == "p" and abs(dx) < DEAD_ZONE and abs(dy) < DEAD_ZONE:
            # keep the anchor: slow motion adds up until it clears the dead zone,
            # while jitter that comes back to the anchor never does
            return []
        self._anchor = (x, y)
        if self._zone == "p":
            pc = self._cfg["pointer"]
            mag = math.hypot(dx, dy)
            gain = BASE_GAIN * pc["speed"] * (1 + pc["accel"] * min(mag / ACCEL_REF, ACCEL_CAP))
            ox, oy = self._carry(dx * gain, dy * gain)
            return [Move(ox, oy)] if ox or oy else []
        sc = self._cfg["scroll"]
        k = SCROLL_GAIN * sc["speed"] * (1 if sc["natural"] else -1)
        if self._zone == "v":
            ov, oh = self._carry(dy * k, 0.0)
            return [Scroll(ov, 0)] if ov else []
        # horizontal: drag right = scroll right (positive), flipped when natural
        hk = SCROLL_GAIN * sc["speed"] * (-1 if sc["natural"] else 1)
        oh, _ = self._carry(dx * hk, 0.0)
        return [Scroll(0, oh)] if oh else []

    def _carry(self, fx: float, fy: float) -> tuple[int, int]:
        tx, ty = fx + self._rem[0], fy + self._rem[1]
        ox, oy = round(tx), round(ty)
        self._rem = [tx - ox, ty - oy]
        return ox, oy
