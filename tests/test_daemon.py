import asyncio
import json
import os
from pathlib import Path

import pytest

from omarchy_daydream import __main__ as entry
from omarchy_daydream import ble, config, control, daemon, status
from omarchy_daydream.actions import RecordingSink

FIXTURE = Path(__file__).parent / "fixtures" / "sample.jsonl"
ADDR = "AA:BB:CC:DD:EE:FF"
ADDR2 = "11:22:33:44:55:66"
BTN_LEFT = 0x110
APP = 0x04


class FakeHypr:
    """Stand-in for hypr.Hypr: never talks to the real Hyprland."""
    instances = []

    def __init__(self, fail=False):
        from omarchy_daydream.pointing import Monitor
        self.fail = fail
        self.available = True
        self.pos = (960, 540)
        self.mon = Monitor(0, 0, 1920, 1080)
        self.moves = []
        self.closed = False
        FakeHypr.instances.append(self)

    def _maybe_fail(self):
        if self.fail:
            from omarchy_daydream.hypr import HyprUnavailable
            raise HyprUnavailable("no hyprland")

    gate = None  # an asyncio.Event: check() waits for it when set

    async def check(self):
        if self.gate is not None:
            await self.gate.wait()
        self._maybe_fail()

    async def cursor_pos(self):
        self._maybe_fail()
        return self.pos

    async def monitor_at(self, x, y):
        self._maybe_fail()
        return self.mon

    def move(self, x, y):
        self.moves.append((x, y))
        self.pos = (x, y)

    def cancel_moves(self):
        pass

    async def close(self):
        self.closed = True


def make_packet(touch=None, buttons=0, seq=0, t=0) -> bytes:
    """20-byte packet using the protocol bit layout (bit 0 = MSB of byte 0)."""
    v = 0

    def put(val, start, n):
        nonlocal v
        v |= (val & ((1 << n) - 1)) << (160 - start - n)

    put(t, 0, 9)
    put(seq, 9, 5)
    if touch is not None:
        put(round(touch[0] * 255), 131, 8)
        put(round(touch[1] * 255), 139, 8)
    data = bytearray(v.to_bytes(20, "big"))
    data[18] = buttons
    return bytes(data)


class FakeLink:
    """Scripted stand-in for ControllerLink. `script` items: ("state", s), ("packet", bytes),
    ("battery", n), ("sleep", s), ("error", message). After the script, waits for stop."""
    instances = []
    script = []
    found = None

    def __init__(self, on_packet, on_state, on_battery):
        self.on_packet, self.on_state, self.on_battery = on_packet, on_state, on_battery
        self.runs = []
        self.finds = 0
        self.stopped = False
        FakeLink.instances.append(self)

    async def pair(self, timeout=15.0):
        """`found`: an address, or a PairError to raise (None: nothing advertising)."""
        self.finds += 1
        await asyncio.sleep(0.01)
        if FakeLink.found is None:
            raise ble.PairError(ble.PAIR_NONE)
        if isinstance(FakeLink.found, Exception):
            raise FakeLink.found
        return FakeLink.found

    async def run(self, address, stop):
        self.runs.append(address)
        try:
            for kind, arg in FakeLink.script:
                if kind == "state":
                    self.on_state(arg, None)
                elif kind == "error":
                    self.on_state("error", arg)
                elif kind == "packet":
                    self.on_packet(arg)
                elif kind == "battery":
                    self.on_battery(arg)
                elif kind == "sleep":
                    await asyncio.sleep(arg)
            await stop.wait()
        finally:
            self.stopped = True


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    for name, val in (("TICK_S", 0.005), ("CONFIG_POLL_S", 0.02),
                      ("CONTROL_POLL_S", 0.02), ("HEARTBEAT_S", 0.05)):
        monkeypatch.setattr(daemon, name, val)
    FakeLink.instances = []
    FakeLink.script = [("state", "connecting"), ("state", "connected")]
    FakeLink.found = None
    FakeHypr.instances = []
    return tmp_path


def write_cfg(**over):
    cfg = config.merge_defaults(over)
    config.save(cfg)
    st = config.config_path().stat()  # force a visible mtime change for the poller
    os.utime(config.config_path(), ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))


def read_status():
    try:
        return json.loads(status.status_path().read_text())
    except (OSError, ValueError):
        return None


async def until(cond, timeout=2.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.005)


def run_daemon(scenario, notes=None, hypr_factory=None, clock=None):
    sink = RecordingSink()
    notifier = (lambda t, b: notes.append((t, b))) if notes is not None else (lambda t, b: None)
    kw = {"clock": clock} if clock is not None else {}
    d = daemon.Daemon(sink, link_factory=FakeLink, notifier=notifier,
                      hypr_factory=hypr_factory or FakeHypr, **kw)

    async def main():
        task = asyncio.create_task(d.run())
        try:
            await scenario(d, sink)
        finally:
            d.stop()
            await asyncio.wait_for(task, 2)

    asyncio.run(main())
    return d, sink


def state_is(s):
    return lambda: (read_status() or {}).get("state") == s


def test_disconnect_releases_click(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connecting"), ("state", "connected"),
                       ("packet", make_packet()), ("packet", make_packet(buttons=0x01)), ("sleep", 0.05),
                       ("state", "searching")]
    notes = []

    async def scenario(d, sink):
        await until(lambda: ("key", BTN_LEFT, False) in sink.log)
        await until(state_is("searching"))

    _, sink = run_daemon(scenario, notes)
    keys = [e for e in sink.log if e[0] == "key"]
    assert keys == [("key", BTN_LEFT, True), ("key", BTN_LEFT, False)]
    assert ("Daydream controller connected", "") in notes
    assert ("Daydream controller disconnected", "") in notes


def test_shutdown_releases_click_and_stops_link(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet()), ("packet", make_packet(buttons=0x01))]

    async def scenario(d, sink):
        await until(lambda: ("key", BTN_LEFT, True) in sink.log)

    _, sink = run_daemon(scenario)
    assert sink.log[-2:] == [("key", BTN_LEFT, False), ("syn",)]
    assert FakeLink.instances[0].stopped


def test_connected_status_and_heartbeat(env):
    write_cfg(address=ADDR)

    async def scenario(d, sink):
        await until(state_is("connected"))
        first = read_status()["updated"]
        await until(lambda: read_status()["updated"] > first)
        assert read_status()["address"] == ADDR

    run_daemon(scenario)


def test_disabled_runs_no_link(env):
    write_cfg(enabled=False, address=ADDR)

    async def scenario(d, sink):
        await until(state_is("disabled"))
        control.request("pair")
        await asyncio.sleep(0.1)

    run_daemon(scenario)
    assert all(not fl.runs and not fl.finds for fl in FakeLink.instances)


def test_disable_stops_link_and_releases(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet()), ("packet", make_packet(buttons=0x01))]

    async def scenario(d, sink):
        await until(lambda: ("key", BTN_LEFT, True) in sink.log)
        write_cfg(enabled=False, address=ADDR)
        await until(state_is("disabled"))
        assert ("key", BTN_LEFT, False) in sink.log
        await until(lambda: FakeLink.instances[0].stopped)

    run_daemon(scenario)


def test_address_change_restarts_link(env):
    write_cfg(address=ADDR)

    async def scenario(d, sink):
        await until(state_is("connected"))
        write_cfg(address=ADDR2)
        await until(lambda: len(FakeLink.instances) == 2 and FakeLink.instances[1].runs == [ADDR2])
        assert FakeLink.instances[0].stopped
        await until(lambda: (read_status() or {}).get("address") == ADDR2)

    run_daemon(scenario)


def test_bad_config_reports_error_keeps_last_good(env):
    write_cfg(address=ADDR)

    async def scenario(d, sink):
        await until(state_is("connected"))
        p = config.config_path()
        p.write_text("{broken")
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 20_000_000))
        await until(state_is("error"))
        assert "config.json" in read_status()["error"]
        assert not FakeLink.instances[0].stopped  # link keeps running on last good config
        assert d.cfg["address"] == ADDR
        write_cfg(address=ADDR)
        await until(state_is("connected"))
        assert read_status()["error"] is None

    run_daemon(scenario)


def test_bad_config_at_start_is_error_without_link(env):
    p = config.config_path()
    p.parent.mkdir(parents=True)
    p.write_text('{"pointer": {"speed": 99}}')

    async def scenario(d, sink):
        await until(state_is("error"))
        assert "pointer.speed" in read_status()["error"]

    run_daemon(scenario)
    assert all(not fl.runs for fl in FakeLink.instances)


def test_no_address_is_searching_without_scan(env):
    write_cfg()

    async def scenario(d, sink):
        await until(state_is("searching"))
        await asyncio.sleep(0.1)
        assert read_status()["error"] is None

    run_daemon(scenario)
    assert all(not fl.runs and not fl.finds for fl in FakeLink.instances)


def test_pair_request_saves_address(env):
    write_cfg()
    FakeLink.found = ADDR

    async def scenario(d, sink):
        await until(state_is("searching"))
        control.request("pair")
        await until(lambda: any(fl.runs == [ADDR] for fl in FakeLink.instances))
        await until(state_is("connected"))

    run_daemon(scenario)
    assert config.load()["address"] == ADDR
    assert sum(fl.finds for fl in FakeLink.instances) == 1


def test_pair_failure_flashes_error_then_recovers(env):
    write_cfg()
    FakeLink.found = None

    async def scenario(d, sink):
        await until(state_is("searching"))
        control.request("pair")
        await until(state_is("error"))
        assert "No Daydream controller found" in read_status()["error"]
        await until(state_is("searching"))
        assert read_status()["error"] is None

    run_daemon(scenario)
    assert config.load()["address"] is None


def test_pair_refusal_reason_is_shown_and_nothing_saved(env):
    write_cfg()
    FakeLink.found = ble.PairError(ble.PAIR_MANY.format(n=2))

    async def scenario(d, sink):
        await until(state_is("searching"))
        control.request("pair")
        await until(state_is("error"))
        assert "2 Daydream controllers are advertising" in read_status()["error"]

    run_daemon(scenario)
    assert config.load()["address"] is None
    assert all(not fl.runs for fl in FakeLink.instances)


def test_link_refusing_an_unbonded_controller_shows_why(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "searching"), ("error", ble.NOT_BONDED)]

    async def scenario(d, sink):
        await until(state_is("error"))
        assert read_status()["error"] == ble.NOT_BONDED
        assert read_status()["battery"] is None

    run_daemon(scenario)


def test_forget_stops_link(env):
    write_cfg(address=ADDR)

    async def scenario(d, sink):
        await until(state_is("connected"))
        write_cfg()  # CLI nulls the address, then sends forget
        control.request("forget")
        await until(lambda: FakeLink.instances[0].stopped)
        await until(lambda: state_is("searching")() and read_status()["address"] is None)

    run_daemon(scenario)


def test_low_battery_notifies_once(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("battery", 20), ("battery", 14),
                       ("battery", 13)]
    notes = []

    async def scenario(d, sink):
        await until(lambda: (read_status() or {}).get("battery") == 13)

    run_daemon(scenario, notes)
    low = [n for n in notes if "battery" in n[0].lower()]
    assert len(low) == 1


def test_low_battery_rearms_and_respects_config(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("battery", 14), ("battery", 15),
                       ("battery", 10)]
    notes = []

    async def scenario(d, sink):
        await until(lambda: (read_status() or {}).get("battery") == 10)

    run_daemon(scenario, notes)
    assert len([n for n in notes if "battery" in n[0].lower()]) == 2

    write_cfg(address=ADDR, notify={"connection": False, "low_battery": False})
    notes2 = []
    run_daemon(scenario, notes2)
    assert notes2 == []


def test_bad_packet_is_dropped(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", b"\x00" * 5),
                       ("packet", make_packet()), ("packet", make_packet(buttons=0x01))]

    async def scenario(d, sink):
        await until(lambda: ("key", BTN_LEFT, True) in sink.log)

    run_daemon(scenario)


def test_replay_fixture():
    log = entry.replay(FIXTURE)
    xs = [e[2] for e in log if e[:2] == ("rel", "x")]
    assert xs and all(v > 0 for v in xs)


def test_replay_cli_prints_log(capsys):
    assert entry.main(["--replay", str(FIXTURE)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert any(l.startswith("('rel', 'x',") for l in lines)


def test_pair_refused_while_config_invalid(env):
    write_cfg()
    FakeLink.found = ADDR

    async def scenario(d, sink):
        await until(state_is("searching"))
        p = config.config_path()
        p.write_text("{broken")
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 20_000_000))
        await until(state_is("error"))
        control.request("pair")
        await until(lambda: "Fix config.json before pairing" in (read_status()["error"] or ""))
        await until(lambda: "Fix config.json" not in (read_status()["error"] or ""))
        assert read_status()["state"] == "error" and "config.json" in read_status()["error"]

    run_daemon(scenario)
    assert config.config_path().read_text() == "{broken"
    assert all(not fl.finds and not fl.runs for fl in FakeLink.instances)


def test_button_held_at_connect_does_not_fire(env):
    write_cfg(address=ADDR)
    # click (bit 0) held from before the link came up, then released
    FakeLink.script = [("state", "connected"), ("packet", make_packet(buttons=0x01)),
                       ("sleep", 0.05), ("packet", make_packet()), ("battery", 50)]

    async def scenario(d, sink):
        await until(lambda: (read_status() or {}).get("battery") == 50)

    _, sink = run_daemon(scenario)
    assert [e for e in sink.log if e[0] == "key"] == []


def test_slow_notifier_does_not_block_packets(env):
    import threading
    import time as _time

    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet()),
                       ("packet", make_packet(buttons=0x01))]
    finished = threading.Event()

    def slow_notifier(title, body):
        _time.sleep(0.5)
        finished.set()

    sink = RecordingSink()
    d = daemon.Daemon(sink, link_factory=FakeLink, notifier=slow_notifier)

    async def main():
        task = asyncio.create_task(d.run())
        try:
            await until(lambda: ("key", BTN_LEFT, True) in sink.log)
            assert not finished.is_set()  # the packet was handled while the notifier ran
        finally:
            d.stop()
            await asyncio.wait_for(task, 2)

    asyncio.run(main())


def test_notify_send_does_not_wait(monkeypatch):
    calls = []

    class FakePopen:
        def __init__(self, argv, **kw):
            calls.append((argv, kw))

    monkeypatch.setattr(daemon.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(daemon.subprocess, "run",
                        lambda *a, **k: pytest.fail("notify_send must not block"))
    daemon.notify_send("t", "b")
    assert calls[0][0] == ["notify-send", "-a", "Daydream", "t", "b"]
    assert calls[0][1]["start_new_session"] is True

    def boom(*a, **k):
        raise OSError("no notify-send")

    monkeypatch.setattr(daemon.subprocess, "Popen", boom)
    daemon.notify_send("t", "b")  # swallowed


def test_uinput_failure_writes_error_and_exits_nonzero(env, monkeypatch):
    from omarchy_daydream import actions

    def no_uinput():
        raise PermissionError(13, "Permission denied", "/dev/uinput")

    monkeypatch.setattr(actions, "UinputSink", no_uinput)
    assert entry.main([]) == 1
    st = read_status()
    assert st["state"] == "error"
    assert st["error"] == ("Cannot open /dev/uinput — log out and back in, "
                           "or run omarchy-daydream doctor")


def test_pair_failure_message_stays_up_long_enough_to_read(env):
    # The bar polls every 2 s; a message that lives one heartbeat can be missed entirely.
    d = daemon.Daemon(RecordingSink())
    d._publish = lambda force=False: None
    d._set_flash(daemon.PAIR_FAILED)
    for _ in range(daemon.FLASH_BEATS):
        d._heartbeat()
        assert d._flash == daemon.PAIR_FAILED
    d._heartbeat()
    assert d._flash is None
    assert daemon.FLASH_BEATS * 2.0 >= 8   # >= 8 s at the real 2 s heartbeat


# -- air mouse -----------------------------------------------------------------

def air_is(v):
    return lambda: (read_status() or {}).get("air") is v


def feed(*packets):
    for p in packets:
        FakeLink.instances[-1].on_packet(p)


def test_app_long_hold_toggles_air(env):
    write_cfg(address=ADDR)
    now = [0.0]
    notes = []

    async def scenario(d, sink):
        await until(state_is("connected"))
        assert read_status()["air"] is False
        feed(make_packet(), make_packet(buttons=APP))
        now[0] = 1.0
        await asyncio.sleep(0.05)
        assert read_status()["air"] is False   # not long yet
        now[0] = 1.5
        await until(air_is(True))
        assert FakeHypr.instances[0].moves[0] == (960, 540)  # centred on the monitor
        feed(make_packet())                       # release: nothing more fires
        await asyncio.sleep(0.05)
        assert read_status()["air"] is True
        now[0] = 2.0
        feed(make_packet(buttons=APP))
        now[0] = 3.6
        await until(air_is(False))

    d, sink = run_daemon(scenario, notes, clock=lambda: now[0])
    assert ("Air mouse on", "") in notes and ("Air mouse off", "") in notes
    assert FakeHypr.instances[0].closed


def test_air_on_without_hyprland_flashes_error(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet())]
    notes = []

    async def scenario(d, sink):
        await until(state_is("connected"))
        await until(lambda: d._last_ori is not None)
        control.request("air-on")
        await until(lambda: (read_status() or {}).get("error") == "Air mouse needs Hyprland")
        assert read_status()["air"] is False
        assert not d.air.active and not d.gestures.air

    run_daemon(scenario, notes, hypr_factory=lambda: FakeHypr(fail=True))
    assert not [n for n in notes if n[0].startswith("Air mouse")]


def test_air_on_without_controller_flashes_error(env):
    write_cfg()   # no address: never connected, no packet

    async def scenario(d, sink):
        await until(state_is("searching"))
        for cmd in ("air-on", "air-toggle", "air-recenter"):
            d._flash = None
            control.request(cmd)
            await until(lambda: (read_status() or {}).get("error") == "Controller not connected")
        d._flash = None
        control.request("air-off")       # inactive: no-op
        await asyncio.sleep(0.1)
        assert read_status()["error"] is None and read_status()["air"] is False

    run_daemon(scenario)


def test_disconnect_turns_air_off_and_releases(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet())]
    notes = []

    async def scenario(d, sink):
        await until(lambda: d._last_ori is not None)
        control.request("air-on")
        await until(air_is(True))
        assert d.gestures.air
        feed(make_packet(buttons=0x01))
        await until(lambda: ("key", BTN_LEFT, True) in sink.log)
        FakeLink.instances[-1].on_state("searching", None)
        await until(state_is("searching"))
        assert read_status()["air"] is False
        assert not d.air.active and not d.gestures.air
        assert ("key", BTN_LEFT, False) in sink.log
        assert d._last_ori is None

    run_daemon(scenario, notes)
    titles = [n[0] for n in notes]
    assert "Air mouse on" in titles and "Daydream controller disconnected" in titles
    assert not [t for t in titles if t.startswith("Air mouse off")]


def test_disable_turns_air_off(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet())]

    async def scenario(d, sink):
        await until(lambda: d._last_ori is not None)
        control.request("air-toggle")
        await until(air_is(True))
        write_cfg(enabled=False, address=ADDR)
        await until(state_is("disabled"))
        assert not d.air.active and not d.gestures.air
        assert read_status()["air"] is False

    run_daemon(scenario)


def test_control_air_recenter(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet())]
    notes = []

    async def scenario(d, sink):
        await until(lambda: d._last_ori is not None)
        h = FakeHypr.instances[0]
        control.request("air-recenter")          # inactive: turns air on
        await until(air_is(True))
        assert h.moves == [(960, 540)]
        h.pos = (965, 540)                        # within YIELD_PX: still ours
        control.request("air-recenter")
        await until(lambda: len(h.moves) == 2)
        assert read_status()["air"] is True
        control.request("air-off")
        await until(air_is(False))
        control.request("air-off")                # already off: no-op
        await asyncio.sleep(0.1)

    run_daemon(scenario, notes)
    titles = [n[0] for n in notes]
    assert titles.count("Air mouse on") == 1 and titles.count("Air mouse off") == 1


def test_cursor_moved_elsewhere_turns_air_off(env, monkeypatch):
    from omarchy_daydream import air
    monkeypatch.setattr(air, "CURSOR_POLL_S", 0.02)
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet())]
    notes = []

    async def scenario(d, sink):
        await until(lambda: d._last_ori is not None)
        control.request("air-on")
        await until(air_is(True))
        FakeHypr.instances[0].pos = (100, 100)    # the real mouse moved it
        await until(air_is(False))

    run_daemon(scenario, notes)
    assert ("Air mouse off (cursor moved)", "") in notes


def test_touch_and_buttons_keep_air_on(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet())]
    now = [0.0]
    notes = []

    async def scenario(d, sink):
        await until(lambda: d._last_ori is not None)
        control.request("air-on")
        await until(air_is(True))
        for t in range(0, 62):                      # thumb on the touchpad, wrist still
            now[0] = float(t)
            feed(make_packet(touch=(0.5, 0.5)))
        for t in range(62, 124):                    # then a button held, wrist still
            now[0] = float(t)
            feed(make_packet(buttons=0x01))
        assert d.air.active
        for t in range(124, 186):                   # nothing touched: idle after idle_off_s
            now[0] = float(t)
            feed(make_packet())
        await until(air_is(False))

    run_daemon(scenario, notes, clock=lambda: now[0])
    assert ("Air mouse off (idle)", "") in notes


def test_status_keeps_air_during_flash_and_config_error(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet())]

    async def scenario(d, sink):
        await until(lambda: d._last_ori is not None)
        control.request("air-on")
        await until(air_is(True))
        d._set_flash("something went wrong")
        d._publish()
        st = read_status()
        assert st["error"] == "something went wrong" and st["air"] is True
        d._flash = None
        config.config_path().write_text("{ not json")
        await until(lambda: (read_status() or {}).get("state") == "error"
                    and read_status()["error"] != "something went wrong")
        assert read_status()["air"] is True
        assert d.air.active

    run_daemon(scenario)


def test_toggle_during_pending_enter_turns_off(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet())]
    notes = []
    gate = asyncio.Event()

    def factory():
        h = FakeHypr()
        h.gate = gate
        return h

    async def scenario(d, sink):
        await until(lambda: d._last_ori is not None)
        d._on_air("toggle")                 # enter() now waits in check()
        await asyncio.sleep(0.02)
        assert d.air.busy and not d.air.active
        d._on_air("toggle")                 # second toggle: off, not dropped
        gate.set()
        await until(lambda: not d._air_tasks)
        await asyncio.sleep(0.05)
        assert not d.air.active and not d.gestures.air
        assert read_status()["air"] is False
        assert FakeHypr.instances[0].moves == []

    run_daemon(scenario, notes, hypr_factory=factory)
    assert not [n for n in notes if n[0].startswith("Air mouse")]


def read_buttons():
    from omarchy_daydream import buttons
    try:
        return json.loads(buttons.buttons_path().read_text())
    except (OSError, ValueError):
        return None


def test_buttons_cleared_on_disconnect(env):
    write_cfg(address=ADDR)
    FakeLink.script = [("state", "connected"), ("packet", make_packet()),
                       ("packet", make_packet(buttons=0x01)), ("sleep", 0.1),
                       ("state", "searching")]
    seen = {}

    async def scenario(d, sink):
        await until(lambda: (read_buttons() or {}).get("click") is True)
        seen["held"] = True
        await until(state_is("searching"))

    run_daemon(scenario)
    assert seen["held"]
    b = read_buttons()
    assert not any(b[k] for k in ("click", "app", "home", "vol_up", "vol_down"))


def test_buttons_file_shows_raw_state_while_unarmed(env):
    write_cfg(address=ADDR)
    # Home held from the first packet: lit in the file, fires nothing
    FakeLink.script = [("state", "connected"), ("packet", make_packet(buttons=0x02)),
                       ("battery", 50)]

    async def scenario(d, sink):
        await until(lambda: (read_status() or {}).get("battery") == 50)
        assert read_buttons()["home"] is True
        assert sink.log == []

    run_daemon(scenario)
