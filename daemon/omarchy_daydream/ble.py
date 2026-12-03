"""Thin bleak wrapper: find the controller, keep a connection, forward notifications.

Never scans continuously: every scan is bounded (find: `timeout`, reconnect: 5 s) and
reconnect attempts back off 2, 4, 8, 16, 30, 30... seconds. A session that drops within
STABLE_SESSION_S of connecting counts as a failed attempt, so a flapping link keeps backing
off; only a stable session resets the backoff (and reconnects straight away).

Trust: input is only ever taken from a controller that is *bonded* with this computer
(BlueZ holds a long-term key for it). Bonding happens only in `pair()`, which the user starts
by holding Home and clicking Pair; it refuses when more than one controller is advertising.
`run()` connects only through the bonded BlueZ device object and never pairs on its own.
BlueZ connects to a bonded LE device at security level "medium", so the link must encrypt
with the stored key before any notification flows; a device that merely copies the
controller's address cannot do that and never reaches the virtual mouse or keyboard.
The Daydream has no display or keypad, so the first pairing is "Just Works" (encrypted but
not MITM-authenticated): the trust decision is the user's deliberate Pair, once.
"""
import asyncio
import logging
import time
from typing import Callable, NamedTuple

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
PAIR_SETTLE_S = 3.0  # after the first controller shows up, keep listening for a second one
_AUTH_HINTS = ("auth", "permit", "encrypt", "insufficient", "notpermitted", "key missing")
_now = time.monotonic

NOT_BONDED = ("This controller is not paired with this computer. "
              "Hold Home on it and click Pair controller.")
PAIR_NONE = "No Daydream controller found — hold Home and try again"
PAIR_MANY = ("{n} Daydream controllers are advertising. Turn the others off "
             "(or move away from them) and try again.")
PAIR_INCOMPLETE = "Pairing did not complete — hold Home and try again"


class NotBonded(Exception):
    """The controller is not bonded with this computer; no input is taken from it."""


class PairError(Exception):
    """User-facing reason a pairing attempt failed."""


class Known(NamedTuple):
    address: str
    path: str
    connected: bool
    bonded: bool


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


async def known_devices() -> list[Known]:
    """Daydream controllers BlueZ already knows. Read from BlueZ's object manager over the
    system bus; any failure means none (and so nothing is trusted)."""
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
                found.append(Known(str(dev["Address"].value), str(path),
                                   _flag(dev, "Connected"), _is_bonded(dev)))
        return found
    except Exception as exc:  # no bus, no BlueZ, odd reply: nothing known
        log.debug("cannot list BlueZ devices: %s", exc)
        return []
    finally:
        if bus is not None:
            bus.disconnect()


def _flag(dev: dict, name: str) -> bool:
    return bool(dev[name].value) if name in dev else False


def _is_bonded(dev: dict) -> bool:
    """Paired with a stored long-term key. BlueZ before 5.67 has no Bonded property; there,
    Paired is the best available signal."""
    if "Bonded" in dev:
        return _flag(dev, "Paired") and _flag(dev, "Bonded")
    return _flag(dev, "Paired")


async def bonded(address: str) -> Known | None:
    """The BlueZ record for `address` if it is bonded, else None."""
    for k in await known_devices():
        if k.address.upper() == address.upper() and k.bonded:
            return k
    return None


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

    async def pair(self, timeout: float = 15.0) -> str:
        """User-initiated: bond with the one controller advertising now and return its
        address. Raises PairError when none, or more than one, is advertising, or when
        bonding does not complete. This is the only place trust is granted."""
        seen: dict[str, object] = {}
        first = asyncio.Event()

        def on_adv(dev, adv):
            if SERVICE_UUID in (u.lower() for u in adv.service_uuids):
                seen[dev.address.upper()] = dev
                first.set()

        async with BleakScanner(on_adv, service_uuids=[SERVICE_UUID]):
            if await _wait_any([first], timeout):
                await asyncio.sleep(PAIR_SETTLE_S)
        if not seen:
            raise PairError(PAIR_NONE)
        if len(seen) > 1:
            raise PairError(PAIR_MANY.format(n=len(seen)))
        address, device = next(iter(seen.items()))
        client = BleakClient(device)
        await client.connect()
        try:
            await client.pair()
        finally:
            if client.is_connected:
                try:
                    await client.disconnect()
                except Exception as exc:  # best effort
                    log.debug("disconnect after pairing failed: %s", exc)
        if await bonded(address) is None:
            raise PairError(PAIR_INCOMPLETE)
        log.info("bonded with %s", address)
        return address

    async def run(self, address: str, stop: asyncio.Event) -> None:
        attempt = 0
        refused = False
        while not stop.is_set():
            if not refused:
                self.on_state("searching", None)
            uptime = None
            try:
                device = await self._lookup(address)
                refused = False
                self.on_state("connecting", None)
                uptime = await self._session(device, stop)
            except NotBonded:
                if not refused:
                    log.warning("%s is not bonded with this computer; ignoring it", address)
                    self.on_state("error", NOT_BONDED)
                refused = True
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
        """The bonded BlueZ device object for `address`. Never a scan result: an address
        alone is not an identity."""
        k = await bonded(address)
        if k is None:
            raise NotBonded(address)
        return BLEDevice(k.address, "Daydream controller", {"path": k.path, "props": {}})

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
            # The bond is broken (e.g. the controller was reset). Never re-pair here: that
            # would grant trust without the user asking.
            if _is_auth_error(exc):
                raise NotBonded(str(exc)) from exc
            raise

    async def _read_battery(self, client) -> None:
        try:
            data = await client.read_gatt_char(BATTERY_UUID)
            if data:
                self.on_battery(int(data[0]))
        except Exception as exc:  # battery is optional
            log.debug("battery read failed: %s", exc)
