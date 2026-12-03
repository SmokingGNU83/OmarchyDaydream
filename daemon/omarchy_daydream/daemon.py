"""Long-running daemon: config/control watching, link lifecycle, gestures -> input, status."""
import asyncio
import inspect
import logging
import subprocess
import time
from typing import Callable

from . import air as air_mod
from . import config, control
from .actions import Executor, Sink
from .air import AirMouse
from .ble import PAIR_NONE, ControllerLink, PairError
from .buttons import ButtonsPublisher
from .gestures import Gestures
from .hypr import Hypr
from .protocol import parse
from .status import write_status

log = logging.getLogger("omarchy_daydream")

TICK_S = 0.02
CONFIG_POLL_S = 1.0
CONTROL_POLL_S = 0.5
HEARTBEAT_S = 2.0
PAIR_TIMEOUT_S = 15.0
LINK_STOP_TIMEOUT_S = 3.0
LOW_BATTERY = 15
PAIR_FAILED = PAIR_NONE
FLASH_BEATS = 4  # heartbeats a one-off message stays up (~8 s; the bar polls every 2 s)
AIR_NO_CONTROLLER = "Controller not connected"
AIR_NO_HYPR = "Air mouse needs Hyprland"
_AIR_OFF_NOTES = {None: "Air mouse off", "idle": "Air mouse off (idle)",
                  "cursor moved": "Air mouse off (cursor moved)"}


def notify_send(title: str, body: str) -> None:
    """Fire-and-forget: never waits for notify-send."""
    try:
        subprocess.Popen(["notify-send", "-a", "Daydream", title, body],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except Exception as exc:
        log.debug("notify-send failed: %s", exc)


def _log_notify_error(fut) -> None:
    if not fut.cancelled() and fut.exception() is not None:
        log.debug("notifier failed: %s", fut.exception())


def _log_air_error(task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("air mouse task failed", exc_info=task.exception())


class Daemon:
    def __init__(self, sink: Sink, link_factory=ControllerLink, notifier=notify_send,
                 clock=time.monotonic, on_raw: Callable[[bytes], None] | None = None,
                 hypr_factory=Hypr):
        self.sink = sink
        self.executor = Executor(sink, on_air=self._on_air)
        self.link_factory = link_factory
        self.notifier = notifier
        self.clock = clock
        self.on_raw = on_raw
        self.cfg: dict | None = None        # last good config
        self.gestures: Gestures | None = None
        self._cfg_error: str | None = None
        self._cfg_mtime: int | None = None
        self._flash: str | None = None      # transient error shown for one heartbeat cycle
        self._flash_beats = 0
        self._link_task: asyncio.Task | None = None
        self._link_stop: asyncio.Event | None = None
        self._link_addr: str | None = None
        self._link_state = "searching"
        self._link_error = None  # why the link refused the controller (state "error")
        self._link_lock = asyncio.Lock()
        self._bg: set[asyncio.Task] = set()
        self._gen = 0                       # bumps on every link stop; stale callbacks ignored
        self._pairing: asyncio.Task | None = None
        self._battery: int | None = None
        self._low_armed = True
        self._last_status = None
        self._shutting_down = False
        self._stop = asyncio.Event()
        self.buttons = ButtonsPublisher()
        self.hypr = hypr_factory()
        self.air = AirMouse(self.hypr, self._on_air_change, clock)
        self._last_ori: tuple[float, float, float] | None = None  # latest packet's orientation
        self._air_tasks: set[asyncio.Task] = set()

    # -- public ----------------------------------------------------------
    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        self._poll_config()
        self._publish(force=True)
        # intervals are read from the module each round so tests can shrink them
        loops = [asyncio.create_task(self._every(get, fn)) for get, fn in (
            (lambda: TICK_S, self._tick), (lambda: CONFIG_POLL_S, self._poll_config),
            (lambda: CONTROL_POLL_S, self._poll_control), (lambda: HEARTBEAT_S, self._heartbeat),
            (lambda: air_mod.CURSOR_POLL_S, self._poll_air))]
        try:
            await self._stop.wait()
        finally:
            self._shutting_down = True
            pending = loops + ([self._pairing] if self._pairing else []) + list(self._air_tasks)
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            async with self._link_lock:
                await self._stop_link()
            self._release()
            try:
                await self.hypr.close()
            except Exception:
                log.exception("closing hyprland client failed")

    # -- helpers ---------------------------------------------------------
    async def _every(self, interval: Callable[[], float], fn: Callable[[], object]) -> None:
        while True:
            await asyncio.sleep(interval())
            try:
                r = fn()
                if inspect.isawaitable(r):
                    await r
            except Exception:
                log.exception("periodic task %s failed", getattr(fn, "__name__", fn))

    def _release(self) -> None:
        # Air off first, so the reset releases in the normal layer.
        self.air.exit("disconnected")
        self._last_ori = None
        self.buttons.clear()
        if self.gestures is not None:
            self.executor.handle(self.gestures.reset())

    def _notify(self, kind: str, title: str, body: str = "") -> None:
        if self.cfg and self.cfg["notify"][kind]:
            # off the event loop: a slow notifier must not stall packet handling
            fut = asyncio.get_running_loop().run_in_executor(None, self.notifier, title, body)
            fut.add_done_callback(_log_notify_error)

    # -- status ----------------------------------------------------------
    def _status(self):
        addr = self.cfg["address"] if self.cfg else None
        air = self._link_state == "connected" and self.air.active
        if self._flash:
            return ("error", self._battery, addr, self._flash, air)
        if self.cfg is None or self._cfg_error:
            return ("error", self._battery, addr, self._cfg_error, air)
        if not self.cfg["enabled"]:
            return ("disabled", None, addr, None, False)
        if addr is None or self._link_task is None:
            return ("searching", None, addr, None, False)
        if self._link_state == "error":
            return ("error", None, addr, self._link_error, False)
        return (self._link_state, self._battery, addr, None, air)

    def _publish(self, force: bool = False) -> None:
        st = self._status()
        if not force and st == self._last_status:
            return
        try:
            write_status(st[0], battery=st[1], address=st[2], error=st[3], air=st[4])
            self._last_status = st
        except OSError as exc:
            log.warning("cannot write status: %s", exc)

    def _set_flash(self, msg: str) -> None:
        self._flash, self._flash_beats = msg, FLASH_BEATS

    def _heartbeat(self) -> None:
        if self._flash:
            if self._flash_beats:
                self._flash_beats -= 1   # survives FLASH_BEATS heartbeats
            else:
                self._flash = None
        self._publish(force=True)

    # -- config ----------------------------------------------------------
    def _poll_config(self) -> None:
        path = config.config_path()
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            mtime = None
        if mtime == self._cfg_mtime and (self.cfg is not None or self._cfg_error):
            return
        self._cfg_mtime = mtime
        try:
            cfg = config.load(path)
        except (config.ConfigError, OSError) as exc:
            msg = str(exc)
            if msg != self._cfg_error:
                log.error("config: %s", msg)
            self._cfg_error = msg
            self._publish()
            return
        if mtime is None:  # load() just created the defaults
            try:
                self._cfg_mtime = path.stat().st_mtime_ns
            except OSError:
                pass
        self._cfg_error = None
        self._apply(cfg)

    def _apply(self, cfg: dict) -> None:
        self.cfg = cfg
        if self.gestures is None:
            self.gestures = Gestures(cfg)
        else:
            self.gestures.update_config(cfg)
        self.air.update_config(cfg["air"])
        self._reconcile()
        self._publish()

    def _wanted_address(self) -> str | None:
        if self._shutting_down or self._pairing is not None or not self.cfg or not self.cfg["enabled"]:
            return None
        return self.cfg["address"]

    def _reconcile(self) -> None:
        """Detach a link that no longer matches the config right away (releasing held input),
        then schedule the async stop/start."""
        if self._wanted_address() != self._link_addr:
            detached = self._detach_link()
            t = asyncio.get_running_loop().create_task(self._sync_link(detached))
            self._bg.add(t)
            t.add_done_callback(self._bg.discard)

    async def _sync_link(self, detached=None) -> None:
        async with self._link_lock:
            if detached is not None:
                await self._finish_stop(*detached)
            want = self._wanted_address()
            if want == self._link_addr:
                return
            await self._stop_link()
            if want:
                self._start_link(want)
            self._publish()

    # -- link ------------------------------------------------------------
    def _callbacks(self):
        gen = self._gen

        def on_packet(data: bytes) -> None:
            if gen == self._gen:
                self._on_packet(data)

        def on_state(state: str, error: str | None = None) -> None:
            if gen == self._gen:
                self._on_link_state(state, error)

        def on_battery(pct: int) -> None:
            if gen == self._gen:
                self._on_battery(pct)

        return on_packet, on_state, on_battery

    def _start_link(self, address: str) -> None:
        self._link_addr = address
        self._link_state = "searching"
        self._link_stop = asyncio.Event()
        cbs = self._callbacks()
        link = self.link_factory(*cbs)
        self._link_task = asyncio.get_running_loop().create_task(
            self._run_link(link, address, self._link_stop, cbs[1]))

    async def _run_link(self, link, address, stop, on_state) -> None:
        while not stop.is_set():
            try:
                await link.run(address, stop)
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("controller link crashed; restarting")
                on_state("searching")
                try:
                    await asyncio.wait_for(stop.wait(), 5)
                except asyncio.TimeoutError:
                    pass

    def _detach_link(self):
        """Synchronous half of a stop: ignore the old link's callbacks, release held input,
        signal the task. Returns (task, was_connected) for _finish_stop."""
        task, was_connected = self._link_task, self._link_state == "connected"
        self._gen += 1
        self._release()  # before anything else: nothing may stay held
        self._link_task = None
        self._link_addr = None
        self._link_state = "searching"
        self._battery = None
        if task is not None:
            self._link_stop.set()
            task.cancel()
        return task, was_connected

    async def _finish_stop(self, task, was_connected) -> None:
        if task is None:
            return
        await asyncio.wait({task}, timeout=LINK_STOP_TIMEOUT_S)
        if was_connected and not self._shutting_down:
            self._notify("connection", "Daydream controller disconnected")

    async def _stop_link(self) -> None:
        await self._finish_stop(*self._detach_link())

    def _on_link_state(self, state: str, error: str | None = None) -> None:
        prev, self._link_state = self._link_state, state
        self._link_error = error if state == "error" else None
        if prev == "connected" and state != "connected":
            self._release()  # turns air off first
            self._battery = None
            log.info("controller disconnected")
            self._notify("connection", "Daydream controller disconnected")
        elif state == "connected" and prev != "connected":
            body = f"Battery {self._battery}%" if self._battery is not None else ""
            self._notify("connection", "Daydream controller connected", body)
        self._publish()

    def _on_battery(self, pct: int) -> None:
        self._battery = pct
        if pct < LOW_BATTERY:
            if self._low_armed:
                self._low_armed = False
                self._notify("low_battery", "Daydream controller battery low", f"{pct}% remaining")
        else:
            self._low_armed = True
        self._publish()

    def _on_packet(self, data: bytes) -> None:
        if self.on_raw is not None:
            self.on_raw(data)
        try:
            p = parse(data)
        except ValueError as exc:
            log.debug("dropping packet: %s", exc)
            return
        self._last_ori = p.ori
        self.buttons.update(p)
        if self.gestures is not None:
            now = self.clock()
            self.executor.handle(self.gestures.feed(p, now))
            active_input = (p.touch is not None or p.click or p.app or p.home
                            or p.vol_up or p.vol_down)
            self.air.on_packet(p.ori, p.gyro, now, active_input=active_input)

    def _tick(self) -> None:
        if self.gestures is not None:
            self.executor.handle(self.gestures.tick(self.clock()))

    # -- air mouse -------------------------------------------------------
    def _air_task(self, coro) -> None:
        t = asyncio.get_running_loop().create_task(coro)
        self._air_tasks.add(t)
        t.add_done_callback(self._air_tasks.discard)
        t.add_done_callback(_log_air_error)

    def _on_air(self, what: str) -> None:
        """Air action from a button or the control file: toggle, recenter, on, off."""
        if what == "off" or (what == "toggle" and (self.air.active or self.air.busy)):
            self.air.exit()
            return
        if what == "on" and self.air.active:
            return
        if self._last_ori is None:
            log.info("air %s ignored: controller not connected", what)
            self._set_flash(AIR_NO_CONTROLLER)
            self._publish()
            return
        if what == "recenter":
            self._air_task(self.air.recenter(self._last_ori))
        else:
            self._air_task(self.air.enter(self._last_ori))

    def _on_air_change(self, active: bool, reason: str | None) -> None:
        if self.gestures is not None:
            self.gestures.set_air(active)
        log.info("air mouse %s%s", "on" if active else "off", f" ({reason})" if reason else "")
        if active:
            self._notify("connection", "Air mouse on")
        elif reason == "error":
            self._set_flash(AIR_NO_HYPR)
        elif reason in _AIR_OFF_NOTES:
            self._notify("connection", _AIR_OFF_NOTES[reason])
        # "disconnected": the disconnect notification already says it
        self._publish()

    async def _poll_air(self) -> None:
        if self.air.active:
            await self.air.poll_cursor()

    # -- control ---------------------------------------------------------
    def _poll_control(self) -> None:
        req = control.take()
        if req is None:
            return
        cmd = req["cmd"]
        log.info("control request: %s", cmd)
        if cmd == "forget":
            self._cfg_mtime = None  # force a reload; the CLI has already nulled the address
            self._poll_config()
        elif cmd == "pair":
            if self._cfg_error is not None:
                log.warning("pair request refused: config is invalid")
                self._set_flash(f"Fix config.json before pairing: {self._cfg_error}")
                self._publish()
                return
            if self.cfg is None or not self.cfg["enabled"]:
                log.warning("pair request ignored: %s",
                            "daemon disabled" if self.cfg else "no valid config")
                return
            if self._pairing is None:
                self._pairing = asyncio.get_running_loop().create_task(self._pair())
        elif cmd.startswith("air-"):
            self._on_air(cmd[len("air-"):])

    async def _pair(self) -> None:
        try:
            await self._sync_link()  # _pairing is set, so this stops the link
            link = self.link_factory(*self._callbacks())
            failed = PAIR_FAILED
            try:
                # the scan, plus connecting and bonding
                addr = await asyncio.wait_for(link.pair(PAIR_TIMEOUT_S), PAIR_TIMEOUT_S + 30)
            except PairError as exc:
                log.warning("pair: %s", exc)
                addr, failed = None, str(exc)
            except Exception as exc:  # bleak/adapter errors, timeouts
                log.warning("pairing failed: %s", exc)
                addr = None
            if addr is None:
                self._set_flash(failed)
            elif self._cfg_error is not None:  # config broke during the scan: don't overwrite it
                self._set_flash(f"Fix config.json before pairing: {self._cfg_error}")
            else:
                try:
                    new = config.set_path(self.cfg, "address", addr)
                    config.save(new)
                    self._cfg_mtime = config.config_path().stat().st_mtime_ns
                    self._apply(new)
                    log.info("paired with %s", addr)
                except (config.ConfigError, OSError) as exc:
                    log.error("cannot save paired address: %s", exc)
                    self._set_flash(f"Cannot save paired address: {exc}")
        finally:
            self._pairing = None
        if not self._shutting_down:
            await self._sync_link()
            self._publish()
