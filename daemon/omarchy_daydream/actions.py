"""Turn gesture events into virtual input events (uinput) and detached commands."""
import logging
import shutil
import subprocess
from typing import Callable, Protocol

from .gestures import Fire, Move, Press, Release, Scroll
from .keys import KEYS, parse_combo

log = logging.getLogger("omarchy_daydream")

HI_RES_PER_NOTCH = 120
DEVICE_NAME = "Daydream Controller (omarchy-daydream)"


class Sink(Protocol):
    def rel(self, code: str, value: int) -> None: ...  # x,y,wheel,hwheel,wheel_hi,hwheel_hi
    def key(self, code: int, down: bool) -> None: ...
    def syn(self) -> None: ...


class RecordingSink:
    def __init__(self):
        self.log = []

    def rel(self, code, value):
        self.log.append(("rel", code, value))

    def key(self, code, down):
        self.log.append(("key", code, down))

    def syn(self):
        self.log.append(("syn",))


class UinputSink:
    def __init__(self):
        from evdev import UInput, ecodes as e
        self._e = e
        self._rel = {
            "x": e.REL_X, "y": e.REL_Y,
            "wheel": e.REL_WHEEL, "hwheel": e.REL_HWHEEL,
            "wheel_hi": e.REL_WHEEL_HI_RES, "hwheel_hi": e.REL_HWHEEL_HI_RES,
        }
        caps = {
            e.EV_REL: sorted(self._rel.values()),
            e.EV_KEY: sorted({e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE} | set(KEYS.values())),
        }
        self._ui = UInput(caps, name=DEVICE_NAME)

    def rel(self, code, value):
        self._ui.write(self._e.EV_REL, self._rel[code], value)

    def key(self, code, down):
        self._ui.write(self._e.EV_KEY, code, 1 if down else 0)

    def syn(self):
        self._ui.syn()

    def close(self):
        self._ui.close()


def spawn_detached(cmd: str) -> None:
    """Run `cmd` via sh -c without waiting. Under systemd it gets its own transient scope,
    so restarting or stopping the daemon's unit (cgroup kill) doesn't take it down."""
    argv = ["sh", "-c", cmd]
    systemd_run = shutil.which("systemd-run")
    if systemd_run:
        argv = [systemd_run, "--user", "--scope", "--collect", "--quiet", "--", *argv]
    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
        )
    except OSError as exc:
        log.error("failed to spawn command %r: %s", cmd, exc)


_BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}  # BTN_LEFT/RIGHT/MIDDLE


def _nearest_notch(total: int) -> int:
    """Nearest whole notch, symmetric about 0 (halves round away from zero)."""
    n = (abs(total) + HI_RES_PER_NOTCH // 2) // HI_RES_PER_NOTCH
    return n if total >= 0 else -n


_AIR = {"air-toggle": "toggle", "air-recenter": "recenter"}


class Executor:
    def __init__(self, sink: Sink, run_command: Callable[[str], None] = spawn_detached,
                 on_air: Callable[[str], None] | None = None):
        self.sink = sink
        self.run_command = run_command
        self.on_air = on_air
        self._acc = {"v": 0, "h": 0}

    def handle(self, events) -> None:
        for ev in events:
            try:
                self._handle_one(ev)
            except Exception:  # never let bad input kill the daemon
                log.exception("error executing %r", ev)

    def _handle_one(self, ev) -> None:
        if isinstance(ev, Move):
            self.sink.rel("x", ev.dx)
            self.sink.rel("y", ev.dy)
            self.sink.syn()
        elif isinstance(ev, Scroll):
            self._scroll_axis("v", ev.v, "wheel_hi", "wheel")
            self._scroll_axis("h", ev.h, "hwheel_hi", "hwheel")
            self.sink.syn()
        elif isinstance(ev, (Press, Release, Fire)) and ev.action.get("type") in _AIR:
            # air actions are mode changes: once on Press/Fire, nothing on Release
            if not isinstance(ev, Release) and self.on_air is not None:
                self.on_air(_AIR[ev.action["type"]])
        elif isinstance(ev, Press):
            self._edges(ev.action, True, spawn=True)
        elif isinstance(ev, Release):
            self._edges(ev.action, False, spawn=False)
        elif isinstance(ev, Fire):
            self._fire(ev.action)

    def _scroll_axis(self, axis, value, hi_code, lo_code) -> None:
        if not value:
            return
        self.sink.rel(hi_code, value)
        prev = self._acc[axis]
        total = prev + value
        self._acc[axis] = total
        notches = _nearest_notch(total) - _nearest_notch(prev)
        if notches:
            self.sink.rel(lo_code, notches)

    def _codes(self, action):
        """Ordered key codes for a mouse/key action, or None if not one."""
        kind = action.get("type")
        if kind == "mouse":
            code = _BUTTONS.get(action.get("button"))
            if code is None:
                log.warning("unknown mouse button in action %r", action)
                return None
            return [code]
        if kind == "key":
            try:
                return parse_combo(action.get("keys"))
            except ValueError as exc:
                log.warning("bad key combo in action %r: %s", action, exc)
                return None
        return None

    def _edges(self, action, down, spawn) -> None:
        kind = action.get("type")
        if kind == "command":
            if spawn:
                self.run_command(action["command"])
            return
        if kind == "none":
            return
        codes = self._codes(action)
        if codes is None:
            if kind not in ("mouse", "key"):
                log.warning("unknown action type %r", kind)
            return
        for c in (codes if down else reversed(codes)):
            self.sink.key(c, down)
        self.sink.syn()

    def _fire(self, action) -> None:
        kind = action.get("type")
        if kind == "command":
            self.run_command(action["command"])
            return
        if kind == "none":
            return
        codes = self._codes(action)
        if codes is None:
            if kind not in ("mouse", "key"):
                log.warning("unknown action type %r", kind)
            return
        for c in codes:
            self.sink.key(c, True)
        self.sink.syn()
        for c in reversed(codes):
            self.sink.key(c, False)
        self.sink.syn()
