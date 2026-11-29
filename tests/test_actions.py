from omarchy_daydream.actions import Executor, RecordingSink
from omarchy_daydream.gestures import Fire, Move, Press, Release, Scroll
from omarchy_daydream.keys import KEYS

BTN_LEFT = 0x110


def make():
    sink = RecordingSink()
    ran = []
    return sink, ran, Executor(sink, run_command=ran.append)


def test_move():
    sink, _, ex = make()
    ex.handle([Move(5, -3)])
    assert sink.log == [("rel", "x", 5), ("rel", "y", -3), ("syn",)]


def test_scroll_lowres_every_120():
    sink, _, ex = make()
    ex.handle([Scroll(60, 0)])
    ex.handle([Scroll(60, 0)])
    wheel = [e for e in sink.log if e[:2] == ("rel", "wheel")]
    assert wheel == [("rel", "wheel", 1)]
    hi = [e[2] for e in sink.log if e[:2] == ("rel", "wheel_hi")]
    assert hi == [60, 60]


def lowres(sink, code="wheel"):
    return [e[2] for e in sink.log if e[:2] == ("rel", code)]


def test_scroll_symmetric_about_rest():
    for v in (-59, 59):
        sink, _, ex = make()
        ex.handle([Scroll(v, 0)])
        assert lowres(sink) == []


def test_scroll_half_notch_rounds_away_from_zero():
    sink, _, ex = make()
    ex.handle([Scroll(60, 0)])
    assert lowres(sink) == [1]
    sink, _, ex = make()
    ex.handle([Scroll(-60, 0)])
    assert lowres(sink) == [-1]


def test_scroll_negative_and_horizontal():
    sink, _, ex = make()
    ex.handle([Scroll(-130, 130)])
    assert lowres(sink) == [-1]
    assert lowres(sink, "hwheel") == [1]


def test_fire_combo_order():
    sink, _, ex = make()
    ex.handle([Fire({"type": "key", "keys": "ctrl+w"})])
    ctrl, w = KEYS["ctrl"], KEYS["w"]
    assert sink.log == [
        ("key", ctrl, True), ("key", w, True), ("syn",),
        ("key", w, False), ("key", ctrl, False), ("syn",),
    ]


def test_press_release_mouse():
    sink, _, ex = make()
    a = {"type": "mouse", "button": "left"}
    ex.handle([Press(a)])
    ex.handle([Release(a)])
    assert [e for e in sink.log if e[0] == "key"] == [
        ("key", BTN_LEFT, True), ("key", BTN_LEFT, False)]


def test_fire_command_uses_runner():
    sink, ran, ex = make()
    ex.handle([Fire({"type": "command", "command": "omarchy menu"})])
    assert ran == ["omarchy menu"]
    assert sink.log == []


def test_press_command_spawns_release_does_not():
    _, ran, ex = make()
    a = {"type": "command", "command": "x"}
    ex.handle([Press(a), Release(a)])
    assert ran == ["x"]


def test_none_noop():
    sink, ran, ex = make()
    n = {"type": "none"}
    ex.handle([Press(n), Release(n), Fire(n)])
    assert sink.log == [] and ran == []


def test_unknown_type_ignored():
    sink, ran, ex = make()
    ex.handle([Fire({"type": "bogus"})])
    assert sink.log == [] and ran == []


def test_scroll_reversal_across_boundary():
    for axis, lo in (("v", "wheel"), ("h", "hwheel")):
        sink, _, ex = make()
        mk = (lambda n: Scroll(n, 0)) if axis == "v" else (lambda n: Scroll(0, n))
        ex.handle([mk(130)])
        ex.handle([mk(-80)])
        assert lowres(sink, lo) == [1, -1]


def _capture_popen(monkeypatch, which):
    from omarchy_daydream import actions
    calls = []

    class FakePopen:
        def __init__(self, argv, **kw):
            calls.append((argv, kw))

    monkeypatch.setattr(actions.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(actions.shutil, "which", lambda name: which.get(name))
    return actions, calls


def test_spawn_uses_own_scope_when_systemd_run_exists(monkeypatch):
    actions, calls = _capture_popen(monkeypatch, {"systemd-run": "/usr/bin/systemd-run"})
    actions.spawn_detached("mpv 'a b.mkv'")
    argv, kw = calls[0]
    # its own transient scope: a daemon restart (cgroup kill) leaves the app running
    assert argv == ["/usr/bin/systemd-run", "--user", "--scope", "--collect", "--quiet",
                    "--", "sh", "-c", "mpv 'a b.mkv'"]
    assert kw["start_new_session"] is True and kw["stdin"] is actions.subprocess.DEVNULL


def test_spawn_falls_back_without_systemd_run(monkeypatch):
    actions, calls = _capture_popen(monkeypatch, {})
    actions.spawn_detached("omarchy menu")
    assert calls[0][0] == ["sh", "-c", "omarchy menu"]


def test_executor_routes_air_actions():
    sink, ran = RecordingSink(), []
    calls = []
    ex = Executor(sink, run_command=ran.append, on_air=calls.append)
    t, r = {"type": "air-toggle"}, {"type": "air-recenter"}
    ex.handle([Fire(t), Fire(r), Press(t), Release(t), Press(r), Release(r)])
    assert calls == ["toggle", "recenter", "toggle", "recenter"]
    assert sink.log == [] and ran == []
    # without a handler: ignored, no crash
    ex2 = Executor(sink, run_command=ran.append)
    ex2.handle([Fire(t), Press(r), Release(r)])
    assert sink.log == [] and ran == []
