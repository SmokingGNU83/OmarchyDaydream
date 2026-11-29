import asyncio
import math

import pytest

from omarchy_daydream import air
from omarchy_daydream.air import AirMouse
from omarchy_daydream.hypr import HyprUnavailable
from omarchy_daydream.pointing import Monitor

TOP = Monitor(0, -1080, 1920, 1080)
STILL = (0.0, 0.0, 0.0)
MOVING = (0.0, 1.0, 0.0)


class FakeHypr:
    """Records moves; scripted cursor position and monitor. Never real Hyprland."""

    def __init__(self, pos=(100, -100), mon=TOP, fail=False):
        self.pos = pos
        self.mon = mon
        self.fail = fail
        self.available = True
        self.moves = []
        self.checks = 0
        self.gate = None  # an asyncio.Event to hold check() open
        self.apply_moves = True  # False: Hyprland hasn't applied moves yet
        self.pos_hold = None  # an asyncio.Event: next cursor_pos replies once set
        self.cancels = 0

    async def check(self):
        self.checks += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise HyprUnavailable("no hyprland")
        self.available = True

    async def cursor_pos(self):
        if self.fail:
            raise HyprUnavailable("no hyprland")
        if self.pos_hold is not None:
            hold, self.pos_hold = self.pos_hold, None
            await hold.wait()
        return self.pos

    async def monitor_at(self, x, y):
        if self.fail:
            raise HyprUnavailable("no hyprland")
        return self.mon

    def move(self, x, y):
        if self.available:
            self.moves.append((x, y))
            if self.apply_moves:
                self.pos = (x, y)

    def cancel_moves(self):
        self.cancels += 1

    async def close(self):
        pass


def make(cfg=None, **kw):
    h = FakeHypr(**kw)
    changes = []
    a = AirMouse(h, lambda active, reason: changes.append((active, reason)))
    a.update_config({"range": 25, "smoothing": 0.5, "idle_off_s": 60, **(cfg or {})})
    return a, h, changes


def yawed(deg):
    return (0.0, math.radians(-deg), 0.0)  # positive yaw = right (pointing tests)


def run(coro):
    return asyncio.run(coro)


def test_enter_recentres_on_cursor_monitor():
    async def main():
        a, h, changes = make()
        assert await a.enter((0, 0, 0)) is True
        assert h.checks == 1
        assert h.moves == [(960, -540)]
        assert a.active is True
        assert changes == [(True, None)]
    run(main())


def test_aim_moves_cursor():
    async def main():
        a, h, _ = make({"smoothing": 1.0})
        await a.enter((0, 0, 0))
        a.on_packet(yawed(12.5), MOVING, 1.0)
        x, y = h.moves[-1]
        assert x == pytest.approx(1440, abs=1)
        assert y == pytest.approx(-540, abs=1)
    run(main())


def test_smoothing_approaches_target():
    async def main():
        a, h, _ = make({"smoothing": 0.5})
        await a.enter((0, 0, 0))
        a.on_packet(yawed(12.5), MOVING, 1.0)
        assert h.moves[-1][0] == pytest.approx(1200, abs=1)  # halfway 960 -> 1440
    run(main())


def test_still_controller_sends_no_moves():
    async def main():
        a, h, _ = make()
        ori = (0.1, -0.2, 0.05)
        await a.enter(ori)
        for i in range(60):
            a.on_packet(ori, STILL, 1.0 + i / 60)
        assert len(h.moves) == 1
    run(main())


def test_deadband_suppresses_tiny_moves():
    async def main():
        a, h, _ = make({"smoothing": 1.0})
        await a.enter((0, 0, 0))
        # 1 px on a 1920-wide monitor at range 25 is 25/960 deg
        a.on_packet(yawed(25 / 960), MOVING, 1.0)
        assert len(h.moves) == 1
        a.on_packet(yawed(3 * 25 / 960), MOVING, 1.1)
        assert len(h.moves) == 2
    run(main())


def test_idle_turns_air_off():
    async def main():
        a, h, changes = make({"idle_off_s": 60})
        await a.enter((0, 0, 0))
        t = 0.0
        while t <= 61:
            a.on_packet((0, 0, 0), STILL, t)
            t += 0.5
        assert a.active is False
        assert changes[-1] == (False, "idle")
        assert changes.count((False, "idle")) == 1
    run(main())


def test_idle_reset_by_motion():
    async def main():
        a, h, changes = make({"idle_off_s": 60})
        await a.enter((0, 0, 0))
        for t in range(0, 50):
            a.on_packet((0, 0, 0), STILL, float(t))
        a.on_packet((0, 0, 0), MOVING, 50.0)
        for t in range(51, 100):
            a.on_packet((0, 0, 0), STILL, float(t))
        assert a.active is True
    run(main())


def test_idle_zero_never_turns_off():
    async def main():
        a, h, changes = make({"idle_off_s": 0})
        await a.enter((0, 0, 0))
        for t in range(0, 1000, 5):
            a.on_packet((0, 0, 0), STILL, float(t))
        assert a.active is True
        assert changes == [(True, None)]
    run(main())


def test_external_cursor_move_yields():
    async def main():
        a, h, changes = make({"smoothing": 1.0})
        await a.enter((0, 0, 0))
        h.pos = (0, 0)
        await a.poll_cursor()
        assert a.active is False
        assert changes[-1] == (False, "cursor moved")
        n = len(h.moves)
        a.on_packet(yawed(12.5), MOVING, 2.0)
        assert len(h.moves) == n
    run(main())


def test_poll_within_yield_px_stays_on():
    async def main():
        a, h, changes = make()
        await a.enter((0, 0, 0))
        h.pos = (960 + air.YIELD_PX, -540)
        await a.poll_cursor()
        assert a.active is True
    run(main())


def test_poll_hypr_error_exits_error():
    async def main():
        a, h, changes = make()
        await a.enter((0, 0, 0))
        h.fail = True
        await a.poll_cursor()
        await a.poll_cursor()
        assert a.active is True          # two slow polls are tolerated
        await a.poll_cursor()
        assert a.active is False
        assert changes[-1] == (False, "error")
    run(main())


def test_poll_failure_count_resets_on_success():
    async def main():
        a, h, changes = make()
        await a.enter((0, 0, 0))
        for _ in range(5):
            h.fail = True
            await a.poll_cursor()
            await a.poll_cursor()
            h.fail = False
            await a.poll_cursor()
        assert a.active is True
        assert changes == [(True, None)]
    run(main())


def test_poll_failure_count_resets_on_reenter():
    async def main():
        a, h, changes = make()
        await a.enter((0, 0, 0))
        h.fail = True
        await a.poll_cursor()
        await a.poll_cursor()
        a.exit()
        h.fail = False
        await a.enter((0, 0, 0))
        h.fail = True
        await a.poll_cursor()
        assert a.active is True
    run(main())


def test_poll_inactive_does_nothing():
    async def main():
        a, h, changes = make()
        h.pos = (0, 0)
        await a.poll_cursor()
        assert changes == []
    run(main())


def test_packet_when_hypr_unavailable_exits_error():
    async def main():
        a, h, changes = make()
        await a.enter((0, 0, 0))
        h.available = False
        a.on_packet(yawed(12.5), MOVING, 1.0)
        assert a.active is False
        assert changes[-1] == (False, "error")
    run(main())


def test_enter_without_hyprland_fails():
    async def main():
        a, h, changes = make(fail=True)
        assert await a.enter((0, 0, 0)) is False
        assert a.active is False
        assert changes == [(False, "error")]
        assert h.moves == []
    run(main())


def test_exit_is_idempotent():
    async def main():
        a, h, changes = make()
        a.exit("disconnected")
        assert changes == []
        await a.enter((0, 0, 0))
        a.exit()
        a.exit("disconnected")
        assert changes == [(True, None), (False, None)]
    run(main())


def test_packets_ignored_when_inactive():
    a, h, changes = make()
    a.on_packet(yawed(12.5), MOVING, 1.0)
    assert h.moves == [] and changes == []


def test_recenter_when_inactive_enters():
    async def main():
        a, h, changes = make()
        assert await a.recenter((0, 0, 0)) is True
        assert a.active is True
        assert h.checks == 1
        assert h.moves == [(960, -540)]
        assert changes == [(True, None)]
    run(main())


def test_recenter_when_active_takes_new_reference():
    async def main():
        a, h, changes = make({"smoothing": 1.0})
        await a.enter((0, 0, 0))
        a.on_packet(yawed(12.5), MOVING, 1.0)
        h.mon = Monitor(1920, 0, 2560, 1440)
        assert await a.recenter(yawed(12.5)) is True
        assert h.moves[-1] == (1920 + 1280, 720)
        assert changes == [(True, None)]  # no second "on"
        n = len(h.moves)
        a.on_packet(yawed(12.5), STILL, 2.0)  # same as new reference: no move
        assert len(h.moves) == n
        a.on_packet(yawed(25), MOVING, 2.1)  # 12.5 deg right of new centre
        assert h.moves[-1][0] == pytest.approx(1920 + 1280 + 640, abs=1)
    run(main())


def test_recenter_resets_stillness():
    async def main():
        a, h, changes = make({"idle_off_s": 60})
        await a.enter((0, 0, 0))
        for t in range(0, 50):
            a.on_packet((0, 0, 0), STILL, float(t))
        await a.recenter((0, 0, 0))
        for t in range(50, 100):
            a.on_packet((0, 0, 0), STILL, float(t))
        assert a.active is True
    run(main())


def test_reentrant_enter_returns_false():
    async def main():
        a, h, changes = make()
        h.gate = asyncio.Event()
        first = asyncio.create_task(a.enter((0, 0, 0)))
        await asyncio.sleep(0)
        assert await a.enter((0, 0, 0)) is False
        assert await a.recenter((0, 0, 0)) is False
        assert h.checks == 1
        h.gate.set()
        assert await first is True
        assert changes == [(True, None)]
    run(main())


def test_exit_during_enter_cancels_it():
    async def main():
        a, h, changes = make()
        h.gate = asyncio.Event()
        first = asyncio.create_task(a.enter((0, 0, 0)))
        await asyncio.sleep(0)
        a.exit("disconnected")
        h.gate.set()
        assert await first is False
        assert a.active is False
        assert h.moves == []
        assert changes == []
    run(main())


def test_poll_tolerates_move_in_flight():
    """The cursor query races the coalesced move: a cursor still at the
    previously placed point is ours, not another input."""
    async def main():
        a, h, changes = make({"smoothing": 1.0})
        await a.enter((0, 0, 0))
        a.on_packet(yawed(5), MOVING, 1.0)
        before = h.moves[-1]
        a.on_packet(yawed(10), MOVING, 1.02)
        h.pos = before  # Hyprland hasn't applied the newest move yet
        await a.poll_cursor()
        assert a.active is True
    run(main())


def test_poll_right_after_enter_tolerates_pending_centre_move():
    async def main():
        a, h, changes = make(pos=(100, -100))
        h.apply_moves = False  # the centre move is still queued
        await a.enter((0, 0, 0))
        await a.poll_cursor()
        assert a.active is True
        assert changes == [(True, None)]
    run(main())


def test_poll_right_after_recenter_tolerates_pending_centre_move():
    async def main():
        a, h, changes = make({"smoothing": 1.0})
        await a.enter((0, 0, 0))
        a.on_packet(yawed(12.5), MOVING, 1.0)
        await a.poll_cursor()
        h.apply_moves = False
        h.mon = Monitor(1920, 0, 2560, 1440)
        await a.recenter(yawed(12.5))
        await a.poll_cursor()  # cursor still at the old last placed point
        assert a.active is True
        assert changes == [(True, None)]
    run(main())


def test_poll_started_before_recenter_is_discarded():
    async def main():
        a, h, changes = make()
        await a.enter((0, 0, 0))
        hold = asyncio.Event()
        h.pos_hold = hold
        poll = asyncio.create_task(a.poll_cursor())
        await asyncio.sleep(0)
        h.mon = Monitor(1920, 0, 2560, 1440)
        assert await a.recenter((0, 0, 0)) is True
        h.pos = (0, 0)  # a reply from before the recentre can't be judged
        hold.set()
        await poll
        assert a.active is True
    run(main())


def test_exit_cancels_queued_moves():
    async def main():
        a, h, changes = make()
        await a.enter((0, 0, 0))
        a.exit("cursor moved")
        assert h.cancels == 1
        a.exit("cursor moved")  # inactive: nothing
        assert h.cancels == 1
    run(main())


# -- touch / buttons count as activity --------------------------------------

def test_touch_keeps_air_on_while_gyro_still():
    async def main():
        a, h, changes = make({"idle_off_s": 60})
        await a.enter((0, 0, 0))
        t = 0.0
        while t <= 61:
            a.on_packet((0, 0, 0), STILL, t, active_input=True)
            t += 0.5
        assert a.active is True
        # Thumb lifted: idle-off after another idle_off_s of stillness.
        start = t
        while t < start + 59:
            a.on_packet((0, 0, 0), STILL, t)
            t += 0.5
        assert a.active is True
        while t <= start + 61:
            a.on_packet((0, 0, 0), STILL, t)
            t += 0.5
        assert a.active is False
        assert changes[-1] == (False, "idle")
    run(main())


def test_busy_property_tracks_pending_enter():
    async def main():
        a, h, changes = make()
        assert a.busy is False
        h.gate = asyncio.Event()
        t = asyncio.create_task(a.enter((0, 0, 0)))
        await asyncio.sleep(0)
        assert a.busy is True
        h.gate.set()
        await t
        assert a.busy is False
    run(main())
