import math

import pytest

from omarchy_daydream.pointing import Monitor, Smoother, Stillness, aim, rotmat, to_screen


# Hand-copied from the hardware-validated airspike.py (variant x+ y+, no swap).
def _spike_mT(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def _spike_mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _spike_rotmat(r):
    ang = math.sqrt(r[0] ** 2 + r[1] ** 2 + r[2] ** 2)
    if ang < 1e-9:
        return [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    x, y, z = (c / ang for c in r)
    c, s, C = math.cos(ang), math.sin(ang), 1 - math.cos(ang)
    return [[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
            [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
            [z * x * C - y * s, z * y * C + x * s, c + z * z * C]]


def _spike_point(ori0, ori, mon, half=25, alpha=0.5, fx=None, fy=None):
    R = _spike_mm(_spike_mT(_spike_rotmat(ori0)), _spike_rotmat(ori))
    fxv, fyv, fzv = -R[0][2], -R[1][2], -R[2][2]
    yaw = math.degrees(math.atan2(fxv, -fzv))
    pitch = math.degrees(math.atan2(fyv, math.hypot(fxv, fzv)))
    mx, my, w, h = mon
    tx = mx + w / 2 + (yaw / half) * (w / 2)
    ty = my + h / 2 - (pitch / half) * (w / 2)
    tx = min(max(tx, mx), mx + w - 1)
    ty = min(max(ty, my), my + h - 1)
    if fx is None:
        fx, fy = mx + w / 2, my + h / 2
    fx += alpha * (tx - fx)
    fy += alpha * (ty - fy)
    return yaw, pitch, tx, ty, fx, fy


def test_identity_aims_straight():
    o = (0.3, -0.65, 0.0)
    yaw, pitch = aim(rotmat(o), o)
    assert yaw == pytest.approx(0, abs=1e-9)
    assert pitch == pytest.approx(0, abs=1e-9)


def test_rotmat_identity_for_tiny():
    assert rotmat((0, 0, 1e-12)) == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def test_yaw_right():
    yaw, pitch = aim(rotmat((0, 0, 0)), (0, math.radians(-25), 0))
    assert yaw == pytest.approx(25, abs=0.01)
    assert pitch == pytest.approx(0, abs=0.01)


def test_pitch_up():
    yaw, pitch = aim(rotmat((0, 0, 0)), (math.radians(10), 0, 0))
    assert pitch == pytest.approx(10, abs=0.01)
    assert yaw == pytest.approx(0, abs=0.01)


def test_to_screen_centre_and_edges():
    m = Monitor(0, 0, 3440, 1440)
    assert to_screen(0, 0, m, 25) == pytest.approx((1720, 720))
    assert to_screen(25, 0, m, 25)[0] == 3439
    assert to_screen(0, 25, m, 25)[1] == 0
    assert to_screen(-12.5, 0, m, 25)[0] == pytest.approx(860)


def test_to_screen_offset_monitor():
    assert to_screen(0, 0, Monitor(0, -1080, 1920, 1080), 25) == pytest.approx((960, -540))


def test_smoother():
    s = Smoother(0.5, (0, 0))
    assert s.step((100, 0)) == (50, 0)
    assert s.step((100, 0)) == (75, 0)


def test_stillness():
    st = Stillness()
    assert st.still_since() is None
    t = 10.0
    while t <= 11.2:
        st.feed((0.05, 0, 0), t)
        t += 0.1
    assert st.still_since() == 10.0
    st.feed((0.5, 0, 0), 11.3)
    assert st.still_since() is None
    st.feed((0.0, 0.0, 0.0), 11.4)
    st.feed((0.0, 0.0, 0.0), 11.5)
    assert st.still_since() == 11.4


def test_parity_with_spike():
    mon = (100, -200, 1920, 1080)
    ori0 = (0.3, -0.65, 0.1)
    R0 = rotmat(ori0)
    sm = None
    fx = fy = None
    for ori in [(0.3, -0.65, 0.1), (0.35, -0.5, 0.0), (0.1, -0.9, 0.2), (0.6, -0.2, -0.1), (-0.2, 0.4, 0.3)]:
        yaw, pitch, tx, ty, fx, fy = _spike_point(ori0, ori, mon, fx=fx, fy=fy)
        gy, gp = aim(R0, ori)
        assert gy == pytest.approx(yaw, abs=1e-9)
        assert gp == pytest.approx(pitch, abs=1e-9)
        gx, gyy = to_screen(gy, gp, Monitor(*mon), 25)
        assert (gx, gyy) == pytest.approx((tx, ty), abs=1e-6)
        if sm is None:
            sm = Smoother(0.5, (mon[0] + mon[2] / 2, mon[1] + mon[3] / 2))
        assert sm.step((gx, gyy)) == pytest.approx((fx, fy), abs=1e-6)
