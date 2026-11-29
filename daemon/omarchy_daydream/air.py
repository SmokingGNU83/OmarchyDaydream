"""Air mouse: aim the controller, the cursor follows.

``AirMouse`` owns the runtime air-mode state. Entering (or recentring) takes
the current orientation as "centre", targets the monitor under the cursor and
moves the cursor to its centre. Each packet then maps orientation to a point on
that monitor, smooths it and places it via Hyprland, but only when it moved at
least ``MOVE_DEADBAND_PX``. Air mode yields when something else moves the
cursor, and turns itself off after ``idle_off_s`` of stillness (no gyro motion,
no touch, no button down). Up to ``POLL_FAILS_TOLERATED`` consecutive failed
cursor polls are tolerated; the next one turns air mode off.

The per-packet path does no I/O beyond ``hypr.move`` (non-blocking, coalesced).
"""
from __future__ import annotations

import logging
import math
import time
from collections import deque
from typing import Callable

from .hypr import HyprUnavailable
from .pointing import Monitor, Smoother, Stillness, aim, rotmat, to_screen

log = logging.getLogger("omarchy_daydream")

MOVE_DEADBAND_PX = 2
YIELD_PX = 8
CURSOR_POLL_S = 0.5
POLL_FAILS_TOLERATED = 2

_DEFAULT_CFG = {"range": 25, "smoothing": 0.5, "idle_off_s": 60}


class AirMouse:
    def __init__(self, hypr, on_change: Callable[[bool, str | None], None],
                 clock: Callable[[], float] = time.monotonic):
        self.hypr = hypr
        self.on_change = on_change
        self.clock = clock
        self.active = False
        self.range = float(_DEFAULT_CFG["range"])
        self.smoothing = float(_DEFAULT_CFG["smoothing"])
        self.idle_off_s = float(_DEFAULT_CFG["idle_off_s"])
        self._R0 = rotmat((0.0, 0.0, 0.0))
        self._mon: Monitor | None = None
        self._smoother: Smoother | None = None
        self._stillness = Stillness()
        self._last: tuple[int, int] | None = None   # last placed point
        self._recent: deque[tuple[int, int]] = deque(maxlen=64)  # placements a cursor query may still see
        self._busy = False                          # enter/recenter awaiting
        self._gen = 0                               # bumped by exit(); aborts a pending centre
        self._centres = 0                           # bumped by each completed enter/recenter
        self._poll_fails = 0                        # consecutive failed cursor polls

    @property
    def busy(self) -> bool:
        """An enter/recenter is awaiting Hyprland."""
        return self._busy

    def update_config(self, air_cfg: dict) -> None:
        self.range = float(air_cfg.get("range", _DEFAULT_CFG["range"]))
        self.smoothing = float(air_cfg.get("smoothing", _DEFAULT_CFG["smoothing"]))
        self.idle_off_s = float(air_cfg.get("idle_off_s", _DEFAULT_CFG["idle_off_s"]))
        if self._smoother is not None:
            self._smoother.alpha = self.smoothing

    # -- mode changes ----------------------------------------------------------

    async def enter(self, ori) -> bool:
        """Turn air mode on (recentred). If already on, recentre."""
        if self.active:
            return await self.recenter(ori)
        return await self._centre(ori, entering=True)

    async def recenter(self, ori) -> bool:
        """New reference + monitor under the cursor; turns air mode on if off."""
        if not self.active:
            return await self._centre(ori, entering=True)
        return await self._centre(ori, entering=False)

    async def _centre(self, ori, entering: bool) -> bool:
        if self._busy:
            return False
        self._busy = True
        gen = self._gen
        try:
            if entering:
                await self.hypr.check()
            cx, cy = await self.hypr.cursor_pos()
            mon = await self.hypr.monitor_at(cx, cy)
        except HyprUnavailable as e:
            log.warning("air mouse: hyprland unavailable: %s", e)
            if gen == self._gen:
                if entering:
                    self.on_change(False, "error")
                else:
                    self.exit("error")
            return False
        finally:
            self._busy = False
        if gen != self._gen:  # exit() while we were waiting
            return False
        centre = (round(mon.x + mon.w / 2), round(mon.y + mon.h / 2))
        self._R0 = rotmat(ori)
        self._mon = mon
        self._smoother = Smoother(self.smoothing, centre)
        self._stillness = Stillness()
        self._last = centre
        # The centre move is coalesced and async too: until it lands, the
        # cursor is still where it was. Both are ours; the next poll trims.
        self._recent.append((round(cx), round(cy)))
        self._recent.append(centre)
        self._centres += 1
        self._poll_fails = 0
        self.hypr.move(*centre)
        if entering:
            self.active = True
            self.on_change(True, None)
        return True

    def exit(self, reason: str | None = None) -> None:
        """Turn air mode off; the cursor stays where it is. No-op when off."""
        self._gen += 1  # also cancels an enter/recenter in progress
        if not self.active:
            return
        self.active = False
        # A placement still queued must not land after the user took over.
        # (One already in flight can't be recalled.)
        self.hypr.cancel_moves()
        self.on_change(False, reason)

    # -- per packet ------------------------------------------------------------

    def on_packet(self, ori, gyro, now: float, active_input: bool = False) -> None:
        """``active_input``: a touch or a button is down in this packet (counts as use)."""
        if not self.active:
            return
        if not self.hypr.available:
            self.exit("error")
            return
        if active_input:
            self._stillness.reset()
        else:
            self._stillness.feed(gyro, now)
        if not self._busy:
            yaw, pitch = aim(self._R0, ori)
            sx, sy = self._smoother.step(to_screen(yaw, pitch, self._mon, self.range))
            lx, ly = self._last
            if math.hypot(sx - lx, sy - ly) >= MOVE_DEADBAND_PX:
                self._last = (round(sx), round(sy))
                self._recent.append(self._last)
                self.hypr.move(*self._last)
        since = self._stillness.still_since()
        if self.idle_off_s > 0 and since is not None and now - since >= self.idle_off_s:
            self.exit("idle")

    # -- yield to other input --------------------------------------------------

    async def poll_cursor(self) -> None:
        """Turn off if something else moved the cursor (call every CURSOR_POLL_S)."""
        if not self.active or self._busy:
            return
        gen, centres = self._gen, self._centres
        # The query races the coalesced move: the cursor may still be at the
        # point placed before the newest one, or at any point placed while we
        # await the reply. All of those are ours.
        self._trim_recent()
        try:
            x, y = await self.hypr.cursor_pos()
        except HyprUnavailable as e:
            if gen != self._gen:
                return
            self._poll_fails += 1
            log.warning("air mouse: cursor poll failed (%d in a row): %s", self._poll_fails, e)
            if self._poll_fails > POLL_FAILS_TOLERATED:
                self.exit("error")
            return
        self._poll_fails = 0
        if gen != self._gen or centres != self._centres or not self.active or self._busy:
            return  # the reply predates an exit or a recentre: can't judge it
        if all(math.hypot(x - px, y - py) > YIELD_PX for px, py in self._recent):
            self.exit("cursor moved")
        self._trim_recent()

    def _trim_recent(self) -> None:
        while len(self._recent) > 2:
            self._recent.popleft()
