import asyncio

import pytest
from bleak.exc import BleakError

from omarchy_daydream import ble

ADDR = "AA:BB:CC:DD:EE:FF"
OTHER = "11:22:33:44:55:66"
PATH = "/org/bluez/hci0/dev_AA"


def _known(*entries):
    """known_devices() stand-in. Entries: (address, path, connected, bonded)."""
    async def known():
        return [ble.Known(*e) for e in entries]
    return known


BONDED = _known((ADDR, PATH, False, True))


class _NoScan:
    """Any scan from the link is a bug: it connects only through the bonded BlueZ object."""
    def __init__(self, *a, **kw):
        raise AssertionError("the link must never scan")

    @staticmethod
    async def find_device_by_address(*a, **kw):
        raise AssertionError("the link must never scan")


class _Client:
    """BleakClient stand-in; class attributes collect what happened."""
    made = []
    notify_error = None

    def __init__(self, device, disconnected_callback=None):
        self.device = device
        self.is_connected = False
        self.paired = False
        _Client.made.append(self)

    async def connect(self):
        self.is_connected = True

    async def pair(self):
        self.paired = True

    async def start_notify(self, uuid, cb):
        if _Client.notify_error is not None:
            raise _Client.notify_error

    async def read_gatt_char(self, uuid):
        return bytearray([80])

    async def disconnect(self):
        self.is_connected = False


@pytest.fixture(autouse=True)
def _reset_client():
    _Client.made = []
    _Client.notify_error = None


def run_link(monkeypatch, sessions, rounds, known=BONDED):
    """Drive ControllerLink.run with a fake BlueZ/client and a fake clock.
    `sessions`: how long each successive connection stays up (seconds).
    Returns (backoff delays waited between attempts, states reported)."""
    clock = [0.0]
    delays = []
    sessions = list(sessions)
    stop = asyncio.Event()

    async def fake_wait_any(events, timeout):
        if len(events) == 2:                 # in a session: [stop, gone] -> link drops
            clock[0] += sessions.pop(0)
            return True
        delays.append(timeout)               # backoff between attempts
        clock[0] += timeout
        if len(delays) >= rounds:
            stop.set()
        return stop.is_set()

    monkeypatch.setattr(ble, "known_devices", known)
    monkeypatch.setattr(ble, "BleakScanner", _NoScan)
    monkeypatch.setattr(ble, "BleakClient", _Client)
    monkeypatch.setattr(ble, "_wait_any", fake_wait_any)
    monkeypatch.setattr(ble, "_now", lambda: clock[0])
    states = []
    link = ble.ControllerLink(lambda d: None, lambda s, e: states.append((s, e)), lambda p: None)
    asyncio.run(asyncio.wait_for(link.run(ADDR, stop), 2))
    return delays, states


# --- backoff -------------------------------------------------------------

def test_brief_sessions_keep_backing_off(monkeypatch):
    delays, states = run_link(monkeypatch, [1.0] * 7, rounds=7)
    assert delays == [2, 4, 8, 16, 30, 30, 30]
    assert [s for s, _ in states].count("connected") == 7


def test_stable_session_resets_backoff(monkeypatch):
    # 3 brief drops, a 12 s session (reconnect at once), then brief drops again
    delays, _ = run_link(monkeypatch, [1.0, 1.0, 1.0, 12.0, 1.0, 1.0], rounds=5)
    assert delays == [2, 4, 8, 2, 4]


def test_session_just_under_threshold_is_brief(monkeypatch):
    delays, _ = run_link(monkeypatch, [9.9, 9.9], rounds=2)
    assert delays == [2, 4]


# --- trust: only a bonded controller ever connects ------------------------

def test_run_connects_through_the_bonded_bluez_object(monkeypatch):
    _, states = run_link(monkeypatch, [1.0], rounds=1)
    assert len(_Client.made) == 1
    dev = _Client.made[0].device
    assert dev.address == ADDR and dev.details["path"] == PATH
    assert not _Client.made[0].paired          # the link never pairs on its own
    assert ("connected", None) in states


@pytest.mark.parametrize("known", [
    _known(),                                   # BlueZ doesn't know it at all
    _known((ADDR, PATH, False, False)),         # known (seen, maybe connected) but not bonded
    _known((ADDR, PATH, True, False)),          # connected but not bonded
    _known((OTHER, "/org/bluez/hci0/dev_11", False, True)),  # a different bonded device
])
def test_unbonded_controller_is_never_connected(monkeypatch, known):
    delays, states = run_link(monkeypatch, [], rounds=3, known=known)
    assert _Client.made == []                   # no connection, so no packet can arrive
    assert ("error", ble.NOT_BONDED) in states
    assert "connected" not in [s for s, _ in states]
    assert [s for s, _ in states].count("error") == 1   # reported once, not on every retry
    assert delays == [2, 4, 8]


def test_broken_bond_refuses_and_never_repairs(monkeypatch):
    _Client.notify_error = BleakError("Operation failed with ATT error: 0x05 (Insufficient Authentication)")
    _, states = run_link(monkeypatch, [], rounds=2)
    assert _Client.made and not any(c.paired for c in _Client.made)
    assert not any(c.is_connected for c in _Client.made)   # dropped again
    assert ("error", ble.NOT_BONDED) in states
    assert "connected" not in [s for s, _ in states]


def test_recovers_once_bonded(monkeypatch):
    calls = [0]

    async def known():
        calls[0] += 1
        bonded = calls[0] > 1                   # bonded from the second look on
        return [ble.Known(ADDR, PATH, False, bonded)]

    _, states = run_link(monkeypatch, [1.0], rounds=2, known=known)
    names = [s for s, _ in states]
    assert names.index("error") < names.index("connected")


def test_is_bonded_needs_paired_and_bonded():
    class V:
        def __init__(self, v):
            self.value = v

    assert ble._is_bonded({"Paired": V(True), "Bonded": V(True)})
    assert not ble._is_bonded({"Paired": V(True), "Bonded": V(False)})
    assert not ble._is_bonded({"Paired": V(False), "Bonded": V(True)})
    assert ble._is_bonded({"Paired": V(True)})       # BlueZ < 5.67: no Bonded property
    assert not ble._is_bonded({})


# --- pairing: the one place trust is granted ------------------------------

def make_scanner(advertisers, uuids=(ble.SERVICE_UUID,)):
    """BleakScanner stand-in: reports each address in `advertisers` once."""
    class Adv:
        service_uuids = list(uuids)

    class Dev:
        def __init__(self, address):
            self.address = address

    class Scanner:
        def __init__(self, cb, service_uuids):
            assert service_uuids == [ble.SERVICE_UUID]
            self.cb = cb

        async def __aenter__(self):
            for a in advertisers:
                self.cb(Dev(a), Adv())
            return self

        async def __aexit__(self, *exc):
            return False

    return Scanner


def do_pair(monkeypatch, advertisers, known_after, uuids=(ble.SERVICE_UUID,)):
    monkeypatch.setattr(ble, "BleakScanner", make_scanner(advertisers, uuids))
    monkeypatch.setattr(ble, "BleakClient", _Client)
    monkeypatch.setattr(ble, "known_devices", known_after)
    monkeypatch.setattr(ble, "PAIR_SETTLE_S", 0)
    link = ble.ControllerLink(lambda d: None, lambda s, e: None, lambda p: None)
    return asyncio.run(asyncio.wait_for(link.pair(0.05), 2))


def test_pair_bonds_the_single_advertising_controller(monkeypatch):
    assert do_pair(monkeypatch, [ADDR], BONDED) == ADDR
    assert len(_Client.made) == 1 and _Client.made[0].paired
    assert not _Client.made[0].is_connected     # disconnected afterwards; run() reconnects


def test_pair_refuses_when_several_controllers_advertise(monkeypatch):
    with pytest.raises(ble.PairError) as exc:
        do_pair(monkeypatch, [ADDR, OTHER], BONDED)
    assert "2 Daydream controllers" in str(exc.value)
    assert _Client.made == []                   # nothing connected, nothing bonded


def test_pair_with_nothing_advertising(monkeypatch):
    with pytest.raises(ble.PairError) as exc:
        do_pair(monkeypatch, [], BONDED)
    assert str(exc.value) == ble.PAIR_NONE
    assert _Client.made == []


def test_pair_ignores_devices_without_the_daydream_service(monkeypatch):
    with pytest.raises(ble.PairError):
        do_pair(monkeypatch, [ADDR], BONDED, uuids=("0000180f-0000-1000-8000-00805f9b34fb",))


def test_pair_fails_when_bonding_does_not_stick(monkeypatch):
    with pytest.raises(ble.PairError) as exc:
        do_pair(monkeypatch, [ADDR], _known((ADDR, PATH, False, False)))
    assert str(exc.value) == ble.PAIR_INCOMPLETE


def test_pair_never_trusts_a_remembered_or_connected_device(monkeypatch):
    # Old behaviour picked a BlueZ-connected or remembered controller without a scan hit.
    known = _known((ADDR, PATH, True, True))
    with pytest.raises(ble.PairError):
        do_pair(monkeypatch, [], known)


# --- BlueZ access ----------------------------------------------------------

def test_known_devices_never_raises_without_bluez(monkeypatch):
    class Boom:
        def __init__(self, *a, **kw):
            raise OSError("no system bus")

    monkeypatch.setattr(ble, "MessageBus", Boom)
    assert asyncio.run(ble.known_devices()) == []


def test_known_devices_bounds_the_bus_connect(monkeypatch):
    class Hang:
        def __init__(self, *a, **kw):
            pass

        async def connect(self):
            await asyncio.sleep(3600)

    monkeypatch.setattr(ble, "MessageBus", Hang)
    monkeypatch.setattr(ble, "BUS_TIMEOUT_S", 0.05)
    assert asyncio.run(asyncio.wait_for(ble.known_devices(), 2)) == []
