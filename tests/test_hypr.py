import asyncio
import json
import time

import pytest

from omarchy_daydream import hypr
from omarchy_daydream.hypr import Hypr, HyprUnavailable
from omarchy_daydream.pointing import Monitor

LUA = "dispatch hl.dsp.cursor.move({{ x = {x}, y = {y} }})"
LEGACY = "dispatch movecursor {x} {y}"
LUA_ERROR = ("error: [string \"dispatch\"]:1: syntax error near 'movecursor'\n"
             "stack traceback:\n\t[C]: in ?")

MONITORS = [
    {"id": 0, "name": "DP-1", "x": 0, "y": -1080, "width": 1920, "height": 1080, "scale": 1},
    {"id": 1, "name": "DP-2", "x": 0, "y": 0, "width": 6880, "height": 2880, "scale": 2},
]


def answer_ok(req):
    if req == "j/cursorpos":
        return '\n{\n    "x": 1230,\n    "y": 787\n}\n'
    if req == "j/monitors":
        return json.dumps(MONITORS, indent=4)
    if req.startswith("dispatch hl.dsp.cursor.move("):
        return "ok"
    return LUA_ERROR


def answer_legacy_only(req):
    if req.startswith("dispatch movecursor "):
        return "ok"
    if req.startswith("dispatch "):
        return LUA_ERROR
    return answer_ok(req)


def test_cancel_moves_drops_queued_placement(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path), delay=0.05) as fake:
            h = Hypr(fake.path)
            h.move(1, 1)
            await asyncio.sleep(0.01)  # first send in flight
            h.move(2, 2)               # queued behind it
            h.cancel_moves()
            await settle(h)
            assert fake.moves() == [LUA.format(x=1, y=1)]
            h.move(3, 3)               # later moves still work
            await settle(h)
            assert fake.moves()[-1] == LUA.format(x=3, y=3)
            await h.close()
    asyncio.run(main())


def test_cancel_moves_without_loop_is_safe():
    h = Hypr("/nonexistent")
    h.cancel_moves()


def answer_nothing_works(req):
    if req.startswith("dispatch "):
        return LUA_ERROR
    return answer_ok(req)


class FakeHypr:
    """A fake Hyprland .socket.sock: one request per connection, scripted replies."""

    def __init__(self, path, answer=answer_ok, delay=0.0):
        self.path = str(path)
        self.answer = answer
        self.delay = delay
        self.requests = []
        self.server = None

    async def __aenter__(self):
        self.server = await asyncio.start_unix_server(self._handle, self.path)
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()

    async def _handle(self, reader, writer):
        req = (await reader.read(65536)).decode()
        self.requests.append(req)
        if self.delay:
            await asyncio.sleep(self.delay)
        writer.write(self.answer(req).encode())
        await writer.drain()
        writer.close()

    def moves(self):
        return [r for r in self.requests if r.startswith("dispatch ")]


def sock(tmp_path):
    return str(tmp_path / "h.sock")


async def settle(h, limit=2.0):
    """Wait until the background sender has nothing left to do."""
    end = time.monotonic() + limit
    while h._task is not None and not h._task.done():
        assert time.monotonic() < end, "sender never finished"
        await asyncio.sleep(0.005)


def test_cursor_pos_parses(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path)) as fake:
            h = Hypr(fake.path)
            assert await h.cursor_pos() == (1230.0, 787.0)
            assert fake.requests == ["j/cursorpos"]
    asyncio.run(main())


def test_monitor_at_logical_size(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path)) as fake:
            h = Hypr(fake.path)
            assert await h.monitor_at(100, 100) == Monitor(0, 0, 3440, 1440)
            assert await h.monitor_at(500, -500) == Monitor(0, -1080, 1920, 1080)
            # Outside every monitor -> the first one.
            assert await h.monitor_at(99999, 99999) == Monitor(0, -1080, 1920, 1080)
    asyncio.run(main())


def test_move_uses_lua_form(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path)) as fake:
            h = Hypr(fake.path)
            h.move(1000, 500)
            await settle(h)
            assert fake.moves() == [LUA.format(x=1000, y=500)]
            await h.close()
    asyncio.run(main())


def test_move_sends_integers(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path)) as fake:
            h = Hypr(fake.path)
            h.move(1000.7, 499.2)
            await settle(h)
            assert fake.moves() == [LUA.format(x=1001, y=499)]
            await h.close()
    asyncio.run(main())


def test_move_falls_back_to_legacy(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path), answer_legacy_only) as fake:
            h = Hypr(fake.path)
            h.move(10, 20)
            await settle(h)
            assert fake.moves() == [LUA.format(x=10, y=20), LEGACY.format(x=10, y=20)]
            h.move(30, 40)
            await settle(h)
            assert fake.moves()[2:] == [LEGACY.format(x=30, y=40)]
            assert h.available
            await h.close()
    asyncio.run(main())


def test_check_learns_form_at_cursor(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path), answer_legacy_only) as fake:
            h = Hypr(fake.path)
            await h.check()
            assert fake.requests == ["j/cursorpos", LUA.format(x=1230, y=787),
                                     LEGACY.format(x=1230, y=787)]
            h.move(1, 2)
            await settle(h)
            assert fake.moves()[-1] == LEGACY.format(x=1, y=2)
            await h.close()
    asyncio.run(main())


def test_check_fails_when_no_form_works(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path), answer_nothing_works) as fake:
            h = Hypr(fake.path)
            with pytest.raises(HyprUnavailable):
                await h.check()
            assert not h.available
            h.move(1, 2)  # must not raise
            await settle(h)
            await h.close()
    asyncio.run(main())


def test_moves_coalesce(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path), delay=0.05) as fake:
            h = Hypr(fake.path)
            for i in range(10):
                h.move(i, i)
            await asyncio.sleep(0.01)  # first send now in flight
            for i in range(10, 20):
                h.move(i, i)
            await settle(h)
            assert 1 <= len(fake.moves()) <= 3
            assert fake.moves()[-1] == LUA.format(x=19, y=19)
            await h.close()
    asyncio.run(main())


def test_no_socket_reports_unavailable(tmp_path, monkeypatch):
    async def main():
        h = Hypr(str(tmp_path / "missing.sock"))
        with pytest.raises(HyprUnavailable):
            await h.check()
        h.move(1, 2)  # must not raise
        await settle(h)
        await h.close()

        monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
        h2 = Hypr()
        with pytest.raises(HyprUnavailable):
            await h2.check()
        with pytest.raises(HyprUnavailable):
            await h2.cursor_pos()
        h2.move(1, 2)
        await settle(h2)
        await h2.close()
    asyncio.run(main())


def test_socket_path_from_env_at_call_time(tmp_path, monkeypatch):
    run = tmp_path / "run"
    (run / "hypr" / "sig").mkdir(parents=True)
    path = run / "hypr" / "sig" / ".socket.sock"

    async def main():
        monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
        h = Hypr()  # created before the env exists
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
        monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "sig")
        async with FakeHypr(path):
            assert await h.cursor_pos() == (1230.0, 787.0)
    asyncio.run(main())


def test_move_never_blocks(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path), delay=0.6) as fake:
            h = Hypr(fake.path, timeout=0.2)
            worst = 0.0
            for i in range(50):
                t0 = time.perf_counter()
                h.move(i, i)
                worst = max(worst, time.perf_counter() - t0)
                t1 = time.perf_counter()
                await asyncio.sleep(0.002)
                # The loop keeps running while the server stalls.
                assert time.perf_counter() - t1 < 0.1
            assert worst < 0.005
            await h.close()
            assert h._task is None or h._task.done()
    asyncio.run(main())


def test_request_times_out(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path), delay=0.6) as fake:
            h = Hypr(fake.path, timeout=0.1)
            t0 = time.monotonic()
            with pytest.raises(HyprUnavailable):
                await h.cursor_pos()
            assert time.monotonic() - t0 < 0.5
    asyncio.run(main())


def test_move_without_loop_is_dropped(caplog):
    h = Hypr("/nonexistent/h.sock")
    h.move(1, 2)  # no running loop: logged and dropped, never raises
    h.move(3, 4)
    assert sum("no running event loop" in r.getMessage() for r in caplog.records) <= 1


def test_default_timeout():
    assert hypr.HYPR_TIMEOUT_S == 0.5
    assert Hypr().timeout == 0.5


def test_cached_form_rejected_relearns_then_unavailable(tmp_path, caplog):
    async def main():
        async with FakeHypr(sock(tmp_path)) as fake:
            h = Hypr(fake.path)
            h.move(1, 1)
            await settle(h)
            assert h._form == "lua"
            fake.answer = answer_nothing_works
            caplog.clear()
            h.move(2, 2)
            await settle(h)
            # cached Lua rejected, then a re-learn with both forms
            assert fake.moves()[1:] == [LUA.format(x=2, y=2), LUA.format(x=2, y=2),
                                        LEGACY.format(x=2, y=2)]
            assert h.available is False
            assert sum("rejected" in r.getMessage() for r in caplog.records) == 1
            n = len(fake.requests)
            h.move(3, 3)  # dropped until check()
            await settle(h)
            assert len(fake.requests) == n
            await h.close()
    asyncio.run(main())


def test_cached_form_rejected_other_form_cached(tmp_path):
    async def main():
        async with FakeHypr(sock(tmp_path)) as fake:
            h = Hypr(fake.path)
            h.move(1, 1)
            await settle(h)
            fake.answer = answer_legacy_only
            h.move(2, 2)
            await settle(h)
            assert h.available and h._form == "legacy"
            h.move(3, 3)
            await settle(h)
            assert fake.moves()[-1] == LEGACY.format(x=3, y=3)
            assert fake.moves()[1:] == [LUA.format(x=2, y=2), LUA.format(x=2, y=2),
                                        LEGACY.format(x=2, y=2), LEGACY.format(x=3, y=3)]
            await h.close()
    asyncio.run(main())


def test_monitor_at_rotated_swaps_size(tmp_path):
    rotated = [
        {"id": 0, "name": "DP-1", "x": 0, "y": 0, "width": 2560, "height": 1440,
         "scale": 2, "transform": 1},
        {"id": 1, "name": "DP-2", "x": 720, "y": 0, "width": 1920, "height": 1080,
         "scale": 1, "transform": 2},
        {"id": 2, "name": "DP-3", "x": 2640, "y": 0, "width": 1920, "height": 1080,
         "scale": 1, "transform": 7},
    ]

    def answer(req):
        if req == "j/monitors":
            return json.dumps(rotated)
        return answer_ok(req)

    async def main():
        async with FakeHypr(sock(tmp_path), answer) as fake:
            h = Hypr(fake.path)
            assert await h.monitor_at(10, 1200) == Monitor(0, 0, 720, 1280)
            assert await h.monitor_at(800, 10) == Monitor(720, 0, 1920, 1080)
            assert await h.monitor_at(2700, 1500) == Monitor(2640, 0, 1080, 1920)
    asyncio.run(main())
