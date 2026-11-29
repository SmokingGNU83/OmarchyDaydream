import asyncio

from omarchy_daydream import ble

ADDR = "AA:BB:CC:DD:EE:FF"


def run_link(monkeypatch, sessions, rounds):
    """Drive ControllerLink.run with a fake scanner/client and a fake clock.
    `sessions`: how long each successive connection stays up (seconds).
    Returns the backoff delays waited between attempts."""
    clock = [0.0]
    delays = []
    sessions = list(sessions)
    stop = asyncio.Event()

    class Device:
        address = ADDR

    class Scanner:
        @staticmethod
        async def find_device_by_address(address, timeout):
            return Device()

    class Client:
        def __init__(self, device, disconnected_callback):
            self.is_connected = False

        async def connect(self):
            self.is_connected = True

        async def start_notify(self, uuid, cb):
            pass

        async def read_gatt_char(self, uuid):
            return bytearray([80])

        async def disconnect(self):
            self.is_connected = False

    async def fake_wait_any(events, timeout):
        if len(events) == 2:                 # in a session: [stop, gone] -> link drops
            clock[0] += sessions.pop(0)
            return True
        delays.append(timeout)               # backoff between attempts
        clock[0] += timeout
        if len(delays) >= rounds:
            stop.set()
        return stop.is_set()

    async def no_known():
        return []

    monkeypatch.setattr(ble, "known_devices", no_known)
    monkeypatch.setattr(ble, "BleakScanner", Scanner)
    monkeypatch.setattr(ble, "BleakClient", Client)
    monkeypatch.setattr(ble, "_wait_any", fake_wait_any)
    monkeypatch.setattr(ble, "_now", lambda: clock[0])
    states = []
    link = ble.ControllerLink(lambda d: None, lambda s, e: states.append(s), lambda p: None)
    asyncio.run(asyncio.wait_for(link.run(ADDR, stop), 2))
    return delays, states


def test_brief_sessions_keep_backing_off(monkeypatch):
    delays, states = run_link(monkeypatch, [1.0] * 7, rounds=7)
    assert delays == [2, 4, 8, 16, 30, 30, 30]
    assert states.count("connected") == 7


def test_stable_session_resets_backoff(monkeypatch):
    # 3 brief drops, a 12 s session (reconnect at once), then brief drops again
    delays, _ = run_link(monkeypatch, [1.0, 1.0, 1.0, 12.0, 1.0, 1.0], rounds=5)
    assert delays == [2, 4, 8, 2, 4]


def test_session_just_under_threshold_is_brief(monkeypatch):
    delays, _ = run_link(monkeypatch, [9.9, 9.9], rounds=2)
    assert delays == [2, 4]


# --- Controllers BlueZ already knows (paired/connected devices don't advertise) ---

class _NoScan:
    @staticmethod
    async def find_device_by_address(address, timeout):
        raise AssertionError("must not scan for a device BlueZ already knows")

    @staticmethod
    async def find_device_by_filter(*a, **kw):
        raise AssertionError("must not scan when BlueZ already knows a controller")


def _known(*entries):
    async def known():
        return list(entries)
    return known


def test_find_prefers_known_connected_controller(monkeypatch):
    monkeypatch.setattr(ble, "known_devices", _known(
        ("11:22:33:44:55:66", "/org/bluez/hci0/dev_11", False),
        (ADDR, "/org/bluez/hci0/dev_AA", True)))
    monkeypatch.setattr(ble, "BleakScanner", _NoScan)
    link = ble.ControllerLink(lambda d: None, lambda s, e: None, lambda p: None)
    assert asyncio.run(link.find(1)) == ADDR


def test_find_scans_when_bluez_knows_none(monkeypatch):
    class Scanner:
        @staticmethod
        async def find_device_by_filter(match, timeout, service_uuids):
            class D:
                address = ADDR
            return D()

    monkeypatch.setattr(ble, "known_devices", _known())
    monkeypatch.setattr(ble, "BleakScanner", Scanner)
    link = ble.ControllerLink(lambda d: None, lambda s, e: None, lambda p: None)
    assert asyncio.run(link.find(1)) == ADDR


def test_run_connects_to_known_device_without_scanning(monkeypatch):
    seen = []
    stop = asyncio.Event()

    class Client:
        def __init__(self, device, disconnected_callback):
            seen.append(device)
            self.is_connected = False

        async def connect(self):
            self.is_connected = True

        async def start_notify(self, uuid, cb):
            pass

        async def read_gatt_char(self, uuid):
            return bytearray([98])

        async def disconnect(self):
            self.is_connected = False

    async def fake_wait_any(events, timeout):
        stop.set()
        return True

    monkeypatch.setattr(ble, "known_devices", _known((ADDR, "/org/bluez/hci0/dev_AA", True)))
    monkeypatch.setattr(ble, "BleakScanner", _NoScan)
    monkeypatch.setattr(ble, "BleakClient", Client)
    monkeypatch.setattr(ble, "_wait_any", fake_wait_any)
    states, battery = [], []
    link = ble.ControllerLink(lambda d: None, lambda s, e: states.append(s), battery.append)
    asyncio.run(asyncio.wait_for(link.run(ADDR, stop), 2))
    assert len(seen) == 1 and seen[0].address == ADDR
    assert seen[0].details["path"] == "/org/bluez/hci0/dev_AA"
    assert "connected" in states and battery == [98]


def test_known_devices_never_raises_without_bluez(monkeypatch):
    class Boom:
        def __init__(self, *a, **kw):
            raise OSError("no system bus")

    monkeypatch.setattr(ble, "MessageBus", Boom)
    assert asyncio.run(ble.known_devices()) == []


def test_find_scans_first_when_known_controller_not_connected(monkeypatch):
    # A remembered-but-absent (or old) controller must not win over the one the user holds.
    class Scanner:
        @staticmethod
        async def find_device_by_filter(match, timeout, service_uuids):
            class D:
                address = "11:22:33:44:55:66"
            return D()

    monkeypatch.setattr(ble, "known_devices", _known((ADDR, "/org/bluez/hci0/dev_AA", False)))
    monkeypatch.setattr(ble, "BleakScanner", Scanner)
    link = ble.ControllerLink(lambda d: None, lambda s, e: None, lambda p: None)
    assert asyncio.run(link.find(1)) == "11:22:33:44:55:66"


def test_find_falls_back_to_known_when_scan_finds_nothing(monkeypatch):
    class Scanner:
        @staticmethod
        async def find_device_by_filter(match, timeout, service_uuids):
            return None

    monkeypatch.setattr(ble, "known_devices", _known((ADDR, "/org/bluez/hci0/dev_AA", False)))
    monkeypatch.setattr(ble, "BleakScanner", Scanner)
    link = ble.ControllerLink(lambda d: None, lambda s, e: None, lambda p: None)
    assert asyncio.run(link.find(1)) == ADDR


def test_known_devices_bounds_the_bus_connect(monkeypatch):
    class Hang:
        def __init__(self, *a, **kw):
            pass

        async def connect(self):
            await asyncio.sleep(3600)

    monkeypatch.setattr(ble, "MessageBus", Hang)
    monkeypatch.setattr(ble, "BUS_TIMEOUT_S", 0.05)
    assert asyncio.run(asyncio.wait_for(ble.known_devices(), 2)) == []
