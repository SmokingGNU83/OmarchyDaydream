import copy

from omarchy_daydream.config import DEFAULTS
from omarchy_daydream.gestures import Fire, Gestures, Move, Press, Release, Scroll
from omarchy_daydream.protocol import Packet


def pkt(touch=None, **buttons):
    flags = dict(click=False, home=False, app=False, vol_down=False, vol_up=False)
    flags.update(buttons)
    return Packet(seq=0, time=0, ori=(0, 0, 0), acc=(0, 0, 0), gyro=(0, 0, 0),
                  touch=touch, **flags)


def make(arm=True, **over):
    cfg = copy.deepcopy(DEFAULTS)
    for k, v in over.items():
        sec, key = k.split("__")
        cfg[sec][key] = v
    g = Gestures(cfg)
    if arm:  # buttons only count once seen released (see test_button_held_at_connect_ignored)
        assert g.feed(pkt(), -1.0) == []
    return g


C = 1 / 255  # one touch count


def run(g, touches, t0=0.0, dt=0.01):
    out = []
    for i, t in enumerate(touches):
        out += g.feed(pkt(t), t0 + i * dt)
    return out


def of(events, cls):
    return [e for e in events if isinstance(e, cls)]


def slide(start, step, n):
    return [(start[0] + step[0] * i, start[1] + step[1] * i) for i in range(n)]


def test_rest_noise_does_not_move():
    g = make()
    # +-1 count of jitter about a fixed rest point, on both axes, as the pad really reports
    base = 128 * C
    jitter = (0.0, C, 0.0, -C)
    # touch-down + the two skipped packets settle the anchor on the rest point
    touches = [(base, base)] * 3 + [(base + jitter[i % 4], base + jitter[(i + 1) % 4])
                                    for i in range(30)]
    assert of(run(g, touches), Move) == []


def test_slow_drag_accumulates_past_dead_zone():
    g = make()
    # one count per packet is below the dead zone on its own; it must still add up
    touches = [(100 * C, 128 * C)] * 3 + [((100 + i) * C, 128 * C) for i in range(1, 11)]
    ev = of(run(g, touches), Move)
    assert ev and all(m.dx > 0 and m.dy == 0 for m in ev)


def test_first_packets_skipped():
    g = make()
    # packets: 0 down, 1 skipped, 2 skipped (big jump), 3 moves nothing? -> delta on 4 moves
    ev = run(g, [(0.3, 0.5), (0.3, 0.5), (0.5, 0.5)])
    assert of(ev, Move) == []
    g = make()
    ev = run(g, [(0.3, 0.5), (0.3, 0.5), (0.3, 0.5), (0.3, 0.5), (0.5, 0.5)])
    assert len(of(ev, Move)) == 1


def test_pointer_moves_right():
    g = make()
    ev = of(run(g, slide((0.2, 0.5), (0.02, 0), 15)), Move)
    assert ev and all(m.dx > 0 and m.dy == 0 for m in ev)


def test_pointer_down_is_positive_dy():
    g = make()
    ev = of(run(g, slide((0.5, 0.2), (0, 0.02), 15)), Move)
    assert ev and all(m.dy > 0 and m.dx == 0 for m in ev)


def test_lift_resets_anchor():
    g = make()
    run(g, slide((0.2, 0.5), (0.02, 0), 8) + [None])
    ev = run(g, [(0.8, 0.8), (0.8, 0.8), (0.8, 0.8)], t0=1.0)
    assert of(ev, Move) == []


def test_right_edge_scrolls_vertically():
    g = make()
    ev = run(g, slide((0.9, 0.3), (0, 0.02), 15))
    assert of(ev, Move) == []
    sc = of(ev, Scroll)
    assert sc and all(s.v < 0 and s.h == 0 for s in sc)  # drag down = negative v


def test_bottom_edge_scrolls_horizontally():
    g = make()
    ev = run(g, slide((0.3, 0.9), (0.02, 0), 15))
    assert of(ev, Move) == []
    sc = of(ev, Scroll)
    assert sc and all(s.h > 0 and s.v == 0 for s in sc)


def test_corner_is_vertical():
    g = make()
    ev = run(g, slide((0.95, 0.95), (0, -0.02), 15))
    sc = of(ev, Scroll)
    assert sc and all(s.v > 0 and s.h == 0 for s in sc)


def test_zone_fixed_at_touchdown():
    g = make()
    ev = run(g, slide((0.5, 0.5), (0.03, 0), 20))  # slides into the right edge
    assert of(ev, Scroll) == []
    assert len(of(ev, Move)) > 5


def test_edge_zero_disables_scroll():
    g = make(scroll__edge=0)
    ev = run(g, slide((0.95, 0.3), (0, 0.02), 15))
    assert of(ev, Scroll) == []
    assert of(ev, Move)


def test_natural_flips_sign():
    g = make(scroll__natural=True)
    sc = of(run(g, slide((0.9, 0.3), (0, 0.02), 15)), Scroll)
    assert sc and all(s.v > 0 for s in sc)


def test_click_drag():
    g = make()
    ev = []
    ev += g.feed(pkt((0.2, 0.5)), 0.00)
    ev += g.feed(pkt((0.2, 0.5), click=True), 0.01)
    for i in range(2, 12):
        ev += g.feed(pkt((0.2 + 0.02 * i, 0.5), click=True), i * 0.01)
    ev += g.feed(pkt((0.2 + 0.02 * 11, 0.5)), 0.2)
    left = {"type": "mouse", "button": "left"}
    kinds = [type(e) for e in ev]
    assert kinds[0] is Press and ev[0] == Press(left)
    assert kinds[-1] is Release and ev[-1] == Release(left)
    assert Move in kinds[1:-1]


def test_app_tap():
    g = make()
    ev = g.feed(pkt(app=True), 0.0)
    ev += g.tick(0.2)
    ev += g.feed(pkt(app=False), 0.3)
    assert ev == [Fire({"type": "mouse", "button": "right"})]


def test_app_hold():
    g = make()
    g._cfg["buttons"]["app"]["long"] = {"type": "none"}  # v0.1 timing: hold fires while held
    key_f = {"type": "key", "keys": "f"}
    assert g.feed(pkt(app=True), 0.0) == []
    assert g.tick(0.44) == []
    assert g.tick(0.46) == [Fire(key_f)]
    assert g.tick(0.5) == []
    assert g.feed(pkt(app=False), 0.6) == []


def test_late_release_runs_hold_first():
    g = make()
    g.feed(pkt(app=True), 0.0)
    ev = g.feed(pkt(app=False), 0.7)
    assert ev == [Fire({"type": "key", "keys": "f"})]


def test_none_action_emits_nothing():
    g = make()
    g._cfg["buttons"]["app"]["tap"] = {"type": "none"}
    g.feed(pkt(app=True), 0.0)
    assert g.feed(pkt(app=False), 0.1) == []


def test_volume_repeat():
    g = make()
    up = Fire({"type": "key", "keys": "volumeup"})
    ev = g.feed(pkt(vol_up=True), 0.0)
    assert ev == [up]
    t = 0.0
    while t < 0.56:
        t += 0.02
        ev += g.tick(t)
    ev += g.tick(0.56)
    assert ev == [up] * 4
    g.feed(pkt(vol_up=False), 0.57)
    assert g.tick(1.0) == []


def test_volume_late_tick_catches_up():
    g = make()
    g.feed(pkt(vol_down=True), 0.0)
    assert len(g.tick(0.57)) == 3  # 0.40, 0.48, 0.56


def test_volume_no_repeat():
    g = make()
    g._cfg["buttons"]["vol_up"]["repeat"] = False
    assert len(g.feed(pkt(vol_up=True), 0.0)) == 1
    assert g.tick(2.0) == []


def test_reset_releases_held_buttons():
    g = make()
    g.feed(pkt(click=True, app=True, vol_up=True), 0.0)
    assert g.reset() == [Release({"type": "mouse", "button": "left"})]
    assert g.tick(5.0) == []
    assert g.reset() == []


def test_click_none_emits_nothing():
    g = make()
    g._cfg["buttons"]["click"]["press"] = {"type": "none"}
    assert g.feed(pkt(click=True), 0.0) == []
    assert g.feed(pkt(click=False), 0.1) == []


def test_update_config_keeps_state():
    g = make()
    g.feed(pkt(click=True), 0.0)
    new = copy.deepcopy(DEFAULTS)
    new["pointer"]["speed"] = 2.0
    g.update_config(new)
    assert g.feed(pkt(click=False), 0.1) == [Release({"type": "mouse", "button": "left"})]


def test_click_release_uses_pressed_action_after_remap():
    g = make()
    left = {"type": "mouse", "button": "left"}
    assert g.feed(pkt(click=True), 0.0) == [Press(left)]
    new = copy.deepcopy(DEFAULTS)
    new["buttons"]["click"]["press"] = {"type": "mouse", "button": "middle"}
    g.update_config(new)
    assert g.feed(pkt(click=False), 0.1) == [Release(left)]
    mid = {"type": "mouse", "button": "middle"}
    assert g.feed(pkt(click=True), 0.2) == [Press(mid)]
    assert g.feed(pkt(click=False), 0.3) == [Release(mid)]


def test_reset_releases_pressed_action_after_remap():
    g = make()
    g.feed(pkt(click=True), 0.0)
    new = copy.deepcopy(DEFAULTS)
    new["buttons"]["click"]["press"] = {"type": "none"}
    g.update_config(new)
    assert g.reset() == [Release({"type": "mouse", "button": "left"})]
    assert g.reset() == []


def test_volume_repeat_keeps_pressed_action():
    g = make()
    up = Fire({"type": "key", "keys": "volumeup"})
    assert g.feed(pkt(vol_up=True), 0.0) == [up]
    new = copy.deepcopy(DEFAULTS)
    new["buttons"]["vol_up"]["tap"] = {"type": "none"}
    g.update_config(new)
    assert g.tick(0.41) == [up]
    g.feed(pkt(vol_up=False), 0.45)
    assert g.feed(pkt(vol_up=True), 0.5) == []
    assert g.tick(1.5) == []


def test_click_key_fires_on_press_only():
    g = make()
    g._cfg["buttons"]["click"]["press"] = {"type": "key", "keys": "ctrl+w"}
    assert g.feed(pkt(click=True), 0.0) == [Fire({"type": "key", "keys": "ctrl+w"})]
    assert g.tick(2.0) == []
    assert g.feed(pkt(click=False), 2.1) == []
    assert g.reset() == []


def test_click_command_fires_on_press_only():
    g = make()
    cmd = {"type": "command", "command": "omarchy menu"}
    g._cfg["buttons"]["click"]["press"] = cmd
    assert g.feed(pkt(click=True), 0.0) == [Fire(cmd)]
    assert g.reset() == []


def test_click_key_then_remap_releases_nothing():
    g = make()
    g._cfg["buttons"]["click"]["press"] = {"type": "key", "keys": "f"}
    g.feed(pkt(click=True), 0.0)
    g._cfg["buttons"]["click"]["press"] = {"type": "mouse", "button": "left"}
    assert g.feed(pkt(click=False), 0.1) == []


def test_button_held_at_connect_ignored():
    g = make(arm=False)
    # Home still held from "hold Home, then Pair" when the first packet arrives
    assert g.feed(pkt(home=True, click=True, vol_up=True), 0.0) == []
    assert g.tick(1.0) == []
    assert g.feed(pkt(home=True), 1.1) == []
    assert g.feed(pkt(), 1.2) == []          # released once: now armed
    assert g.feed(pkt(home=True), 1.3) == []
    assert g.feed(pkt(), 1.4) == [Fire({"type": "key", "keys": "playpause"})]


def test_button_held_across_reset_ignored():
    g = make()
    g.feed(pkt(app=True), 0.0)
    g.reset()
    assert g.feed(pkt(app=True), 0.1) == []
    assert g.tick(1.0) == []
    assert g.feed(pkt(), 1.1) == []
    g.feed(pkt(app=True), 1.2)
    assert g.feed(pkt(), 1.3) == [Fire({"type": "mouse", "button": "right"})]


# -- long hold, air override layer, air-aware touch ---------------------------

AIR_TOGGLE = {"type": "air-toggle"}
AIR_RECENTER = {"type": "air-recenter"}
KEY_F = {"type": "key", "keys": "f"}
RIGHT = {"type": "mouse", "button": "right"}
PLAYPAUSE = {"type": "key", "keys": "playpause"}


def test_air_defaults_off():
    g = make()
    assert g.air is False
    g.set_air(True)
    assert g.air is True
    g.set_air(False)
    assert g.air is False


def test_app_long_fires_air_toggle():
    g = make()
    assert g.feed(pkt(app=True), 0.0) == []
    assert g.tick(0.5) == []
    assert g.tick(1.49) == []
    assert g.tick(1.5) == [Fire(AIR_TOGGLE)]
    assert g.tick(2.0) == []
    assert g.feed(pkt(app=False), 2.1) == []


def test_app_long_late_release_fires_long_only():
    g = make()
    g.feed(pkt(app=True), 0.0)
    assert g.feed(pkt(app=False), 1.6) == [Fire(AIR_TOGGLE)]


def test_app_hold_fires_on_release_when_long_mapped():
    g = make()
    assert g.feed(pkt(app=True), 0.0) == []
    assert g.tick(0.5) == []
    assert g.feed(pkt(app=False), 0.8) == [Fire(KEY_F)]
    assert g.tick(3.0) == []


def test_app_tap_when_long_mapped():
    g = make()
    g.feed(pkt(app=True), 0.0)
    assert g.feed(pkt(app=False), 0.2) == [Fire(RIGHT)]


def test_long_mapped_hold_none_emits_nothing():
    g = make()
    g._cfg["buttons"]["app"]["hold"] = {"type": "none"}
    g.feed(pkt(app=True), 0.0)
    assert g.feed(pkt(app=False), 0.8) == []


def test_long_none_keeps_v01_hold_timing():
    g = make()
    g._cfg["buttons"]["app"]["long"] = {"type": "none"}
    g.feed(pkt(app=True), 0.0)
    assert g.tick(0.44) == []
    assert g.tick(0.45) == [Fire(KEY_F)]
    assert g.tick(2.0) == []
    assert g.feed(pkt(app=False), 2.1) == []


def test_home_long_when_mapped():
    g = make()
    g._cfg["buttons"]["home"]["long"] = AIR_RECENTER
    g.feed(pkt(home=True), 0.0)
    assert g.tick(0.5) == []
    assert g.tick(1.5) == [Fire(AIR_RECENTER)]
    assert g.feed(pkt(home=False), 1.6) == []


def test_air_override_home_tap():
    g = make()
    g.set_air(True)
    g.feed(pkt(home=True), 0.0)
    assert g.feed(pkt(home=False), 0.1) == [Fire(AIR_RECENTER)]
    g.set_air(False)
    g.feed(pkt(home=True), 0.2)
    assert g.feed(pkt(home=False), 0.3) == [Fire(PLAYPAUSE)]


def test_inherit_uses_normal():
    g = make()
    g.set_air(True)
    g.feed(pkt(app=True), 0.0)
    assert g.feed(pkt(app=False), 0.2) == [Fire(RIGHT)]
    # inherited long (air-toggle) still fires in air mode, so App can leave it
    g.feed(pkt(app=True), 1.0)
    assert g.tick(2.5) == [Fire(AIR_TOGGLE)]


def test_air_override_long():
    g = make()
    g._cfg["air_buttons"]["home"]["long"] = AIR_TOGGLE   # buttons.home.long is none
    g.set_air(True)
    g.feed(pkt(home=True), 0.0)
    assert g.tick(0.5) == []                       # long mapped in air: hold waits for release
    assert g.tick(1.5) == [Fire(AIR_TOGGLE)]
    g.feed(pkt(home=False), 1.6)
    g.set_air(False)
    g.feed(pkt(home=True), 2.0)
    assert g.tick(2.45) == [Fire({"type": "key", "keys": "alt+left"})]  # v0.1 timing


def test_mode_latched_at_press():
    g = make()
    g.set_air(True)
    g.feed(pkt(home=True), 0.0)
    g.set_air(False)
    assert g.feed(pkt(home=False), 0.1) == [Fire(AIR_RECENTER)]


def test_mode_latched_at_press_for_long():
    g = make()
    g.feed(pkt(app=True), 0.0)          # normal: long = air-toggle
    assert g.tick(1.5) == [Fire(AIR_TOGGLE)]
    g.set_air(True)                     # the toggle it fired turns air on mid-press
    assert g.feed(pkt(app=False), 1.6) == []


def test_click_release_after_air_toggle():
    g = make()
    mid = {"type": "mouse", "button": "middle"}
    g._cfg["air_buttons"]["click"]["press"] = mid
    g.set_air(True)
    assert g.feed(pkt(click=True), 0.0) == [Press(mid)]
    g.set_air(False)
    assert g.feed(pkt(click=False), 0.1) == [Release(mid)]
    assert g.feed(pkt(click=True), 0.2) == [Press({"type": "mouse", "button": "left"})]


def test_click_air_action_fires_on_press():
    g = make()
    g._cfg["air_buttons"]["click"]["press"] = AIR_RECENTER
    g.set_air(True)
    assert g.feed(pkt(click=True), 0.0) == [Fire(AIR_RECENTER)]
    assert g.feed(pkt(click=False), 0.1) == []
    assert g.reset() == []


def test_volume_air_override_repeats_from_buttons():
    g = make()
    mute = {"type": "key", "keys": "mute"}
    g._cfg["air_buttons"]["vol_up"]["tap"] = mute
    g.set_air(True)
    assert g.feed(pkt(vol_up=True), 0.0) == [Fire(mute)]
    g.set_air(False)
    assert g.tick(0.41) == [Fire(mute)]       # latched at press
    g.feed(pkt(vol_up=False), 0.45)
    g._cfg["buttons"]["vol_up"]["repeat"] = False
    g.set_air(True)
    assert g.feed(pkt(vol_up=True), 0.5) == [Fire(mute)]
    assert g.tick(2.0) == []


def test_air_ignores_pointer_slides():
    g = make()
    g.set_air(True)
    assert of(run(g, slide((0.2, 0.5), (0.02, 0), 15)), Move) == []
    g.feed(pkt(), 0.5)
    sc = of(run(g, slide((0.9, 0.3), (0, 0.02), 15), t0=1.0), Scroll)
    assert sc and all(s.v < 0 for s in sc)


def test_air_on_mid_touch_stops_moves():
    g = make()
    ev = run(g, slide((0.2, 0.5), (0.02, 0), 8))
    assert of(ev, Move)
    g.set_air(True)
    ev = run(g, slide((0.36, 0.5), (0.02, 0), 8), t0=0.1)
    assert of(ev, Move) == []


def test_air_off_mid_touch_does_not_jump():
    g = make()
    g.set_air(True)
    run(g, slide((0.2, 0.5), (0.02, 0), 10))
    g.set_air(False)
    # next packet is far from where the finger was last seen: it is a fresh anchor, no Move
    assert of(g.feed(pkt((0.6, 0.5)), 0.2), Move) == []
    # no skip: the following packet already moves
    ev = of(g.feed(pkt((0.62, 0.5)), 0.21), Move)
    assert len(ev) == 1 and ev[0].dx > 0
    # and the move is only that small step, not the distance travelled while aiming
    assert ev[0].dx < 0.05 * 900 * 4


def test_reset_in_air_releases():
    g = make()
    g.set_air(True)
    g.feed(pkt(click=True), 0.0)
    assert g.reset() == [Release({"type": "mouse", "button": "left"})]
    assert g.reset() == []


def test_air_long_toggle_off_then_release_fires_nothing():
    g = make()
    g.set_air(True)
    g.feed(pkt(app=True), 0.0)              # air layer: long inherits air-toggle
    assert g.tick(1.5) == [Fire(AIR_TOGGLE)]
    g.set_air(False)                        # the toggle turns air off mid-press
    assert g.feed(pkt(app=False), 1.6) == []
    assert g.tick(3.0) == []
