"""Thin bleak wrapper: find the controller, keep a connection, forward notifications.

Never scans continuously: every scan is bounded (find: `timeout`, reconnect: 5 s) and
reconnect attempts back off 2, 4, 8, 16, 30, 30... seconds. A session that drops within
STABLE_SESSION_S of connecting counts as a failed attempt, so a flapping link keeps backing
off; only a stable session resets the backoff (and reconnects straight away).

A controller BlueZ already knows (paired or connected) is used through its BlueZ device
object instead of a scan: a connected BLE device does not advertise, so a scan never sees it.
"""
import asyncio
import logging
import time
from typing import Callable

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from dbus_fast import BusType, Message
from dbus_fast.aio import MessageBus

log = logging.getLogger("omarchy_daydream")

SERVICE_UUID = "0000fe55-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "00000001-1000-1000-8000-00805f9b34fb"
BATTERY_UUID = "00002a19-0000-1000-8000-00805f9b34fb"
SCAN_TIMEOUT_S = 5.0
BACKOFF_S = (2, 4, 8, 16, 30)
STABLE_SESSION_S = 10.0
BUS_TIMEOUT_S = 5.0
BATTERY_PERIOD_S = 300.0
_AUTH_HINTS = ("auth", "permit", "encrypt", "insufficient", "notpermitted")
_now = time.monotonic


async def _wait_any(events, timeout: float | None) -> bool:
    """Wait until any event is set or the timeout passes. True if an event was set."""
    if any(e.is_set() for e in events):
        return True
    waits = [asyncio.ensure_future(e.wait()) for e in events]
    try:
        done, _ = await asyncio.wait(waits, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        return bool(done)
    finally:
        for w in waits:
            w.cancel()


async def known_devices() -> list[tuple[str, str, bool]]:
    """Daydream controllers BlueZ already knows: [(address, object path, connected)].
    Read from BlueZ's object manager over the system bus; any failure means none."""
    bus = None
    try:
        bus = await asyncio.wait_for(MessageBus(bus_type=BusType.SYSTEM).connect(), BUS_TIMEOUT_S)
        reply = await asyncio.wait_for(bus.call(Message(
            destination="org.bluez", path="/",
            interface="org.freedesktop.DBus.ObjectManager", member="GetManagedObjects")), BUS_TIMEOUT_S)
        found = []
        for path, interfaces in reply.body[0].items():
            dev = interfaces.get("org.bluez.Device1")
            if not dev or "UUIDs" not in dev or "Address" not in dev:
                continue
            if SERVICE_UUID in (u.lower() for u in dev["UUIDs"].value):
                connected = bool(dev["Connected"].value) if "Connected" in dev else False
                found.append((str(dev["Address"].value), str(path), connected))
        return found
    except Exception as exc:  # no bus, no BlueZ, odd reply: fall back to scanning
        log.debug("cannot list BlueZ devices: %s", exc)
        return []
    finally:
        if bus is not None:
            bus.disconnect()


def _is_auth_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(h in text for h in _AUTH_HINTS)


class ControllerLink:
    def __init__(self, on_packet: Callable[[bytes], None],
                 on_state: Callable[[str, str | None], None],
                 on_battery: Callable[[int], None]):
        self.on_packet = on_packet
        self.on_state = on_state
        self.on_battery = on_battery

    async def find(self, timeout: float = 15.0) -> str | None:
        """A connected controller BlueZ knows (it can't advertise, so a scan would miss it);
        else the one advertising now (the user holds Home); else a remembered one."""
        known = await known_devices()
        for addr, _path, connected in known:
            if connected:
                log.info("using the controller BlueZ has connected: %s", addr)
                return addr

        def match(_dev, adv):
            return SERVICE_UUID in (u.lower() for u in adv.service_uuids)

        dev = await BleakScanner.find_device_by_filter(
            match, timeout=timeout, service_uuids=[SERVICE_UUID])
        if dev is not None:
            return dev.address
        if known:
            log.info("no controller advertising; using one BlueZ remembers: %s", known[0][0])
            return known[0][0]
        return None

    async def run(self, address: str, stop: asyncio.Event) -> None:
        attempt = 0
        while not stop.is_set():
            self.on_state("searching", None)
            uptime = None
            try:
                device = await self._lookup(address)
                if device is not None:
                    self.on_state("connecting", None)
                    uptime = await self._session(device, stop)
            except (BleakError, OSError, asyncio.TimeoutError) as exc:
                log.warning("controller link: %s", exc)
            if uptime is not None and uptime >= STABLE_SESSION_S:
                attempt = 0
                continue  # disconnected: search again straight away (stop is checked above)
            delay = BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)]
            attempt += 1
            if await _wait_any([stop], delay):
                return

    async def _lookup(self, address: str):
        """The BlueZ device object if BlueZ knows it, else a bounded scan for it."""
        for addr, path, _connected in await known_devices():
            if addr.upper() == address.upper():
                return BLEDevice(addr, "Daydream controller", {"path": path, "props": {}})
        return await BleakScanner.find_device_by_address(address, timeout=SCAN_TIMEOUT_S)

    async def _session(self, device, stop: asyncio.Event) -> float:
        """Connect and stay connected until stop or disconnect. Returns seconds connected."""
        gone = asyncio.Event()
        client = BleakClient(device, disconnected_callback=lambda _c: gone.set())
        await client.connect()
        try:
            await self._start_notify(client)
            self.on_state("connected", None)
            log.info("connected to %s", device.address)
            since = _now()
            while True:
                await self._read_battery(client)
                if await _wait_any([stop, gone], BATTERY_PERIOD_S):
                    break
            return _now() - since
        finally:
            if client.is_connected:
                try:
                    await client.disconnect()
                except Exception as exc:  # best effort on the way out
                    log.debug("disconnect failed: %s", exc)

    async def _start_notify(self, client) -> None:
        def cb(_sender, data: bytearray):
            self.on_packet(bytes(data))

        try:
            await client.start_notify(NOTIFY_UUID, cb)
        except BleakError as exc:
            if not _is_auth_error(exc):
                raise
            log.info("notify needs pairing (%s); pairing once", exc)
            await client.pair()
            await client.start_notify(NOTIFY_UUID, cb)

    async def _read_battery(self, client) -> None:
        try:
            data = await client.read_gatt_char(BATTERY_UUID)
            if data:
                self.on_battery(int(data[0]))
        except Exception as exc:  # battery is optional
            log.debug("battery read failed: %s", exc)
