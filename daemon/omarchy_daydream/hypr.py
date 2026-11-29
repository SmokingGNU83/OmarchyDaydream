"""Async Hyprland IPC client for the air mouse.

Every request opens its own connection to Hyprland's request socket, sends one
command, reads the reply to EOF and closes, all under a timeout, so nothing
here can stall the daemon's event loop. ``move`` is the hot path: it is a
plain function that only records the newest target and makes sure one
background sender is running.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os

from .pointing import Monitor

log = logging.getLogger("omarchy_daydream")

HYPR_TIMEOUT_S = 0.5

_MOVE_FORMS = {
    "lua": "dispatch hl.dsp.cursor.move({{ x = {x}, y = {y} }})",
    "legacy": "dispatch movecursor {x} {y}",
}


class HyprUnavailable(Exception):
    """Hyprland's IPC socket can't be reached, or it can't place the cursor."""


class Hypr:
    def __init__(self, socket_path: str | None = None, timeout: float = HYPR_TIMEOUT_S):
        self._socket_path = socket_path
        self.timeout = timeout
        self.available = True
        self._form: str | None = None
        self._pending: tuple[int, int] | None = None
        self._task: asyncio.Task | None = None
        self._logged: set[str] = set()

    # -- plumbing ------------------------------------------------------------

    def _log_once(self, key: str, msg: str, *args) -> None:
        if key not in self._logged:
            self._logged.add(key)
            log.warning(msg, *args)

    def _path(self) -> str:
        if self._socket_path is not None:
            return self._socket_path
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        run = os.environ.get("XDG_RUNTIME_DIR")
        if not sig or not run:
            raise HyprUnavailable("HYPRLAND_INSTANCE_SIGNATURE / XDG_RUNTIME_DIR not set")
        return os.path.join(run, "hypr", sig, ".socket.sock")

    async def _exchange(self, path: str, cmd: str) -> bytes:
        reader, writer = await asyncio.open_unix_connection(path)
        try:
            writer.write(cmd.encode())
            await writer.drain()
            return await reader.read()  # to EOF: Hyprland closes after replying
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def _request(self, cmd: str) -> str:
        path = self._path()
        try:
            data = await asyncio.wait_for(self._exchange(path, cmd), self.timeout)
        except (OSError, TimeoutError) as e:
            raise HyprUnavailable(f"{cmd!r}: {e or type(e).__name__}") from e
        return data.decode(errors="replace").strip()

    async def _query(self, what: str):
        reply = await self._request(f"j/{what}")
        try:
            return json.loads(reply)
        except ValueError as e:
            raise HyprUnavailable(f"j/{what}: bad reply {reply[:80]!r}") from e

    async def _send_move(self, x: int, y: int) -> bool:
        """Place the cursor; learn and cache the working form.

        A cached form that stops replying ``ok`` (e.g. Hyprland upgraded
        mid-session) is logged once and re-learned with both forms. If no form
        works, ``available`` goes False and moves drop until ``check()``.
        """
        if self._form is not None:
            reply = await self._request(_MOVE_FORMS[self._form].format(x=x, y=y))
            if reply == "ok":
                return True
            self._log_once("stale", "hyprland: cached cursor move form %s rejected (%r); "
                           "re-learning", self._form, reply[:200])
            self._form = None
        for form in _MOVE_FORMS:
            reply = await self._request(_MOVE_FORMS[form].format(x=x, y=y))
            if reply == "ok":
                log.info("hyprland: cursor move form %s", form)
                self._form = form
                self._logged.discard("stale")
                return True
        self.available = False
        self._log_once("noform", "hyprland: no cursor move form works (last reply %r)",
                       reply[:200])
        return False

    # -- public API ----------------------------------------------------------

    async def cursor_pos(self) -> tuple[float, float]:
        pos = await self._query("cursorpos")
        try:
            return float(pos["x"]), float(pos["y"])
        except (KeyError, TypeError, ValueError) as e:
            raise HyprUnavailable(f"j/cursorpos: bad reply {pos!r}") from e

    async def monitor_at(self, x: float, y: float) -> Monitor:
        """The monitor (logical px) containing (x, y); the first monitor if none does."""
        mons = await self._query("monitors")
        out = []
        try:
            for m in mons:
                scale = float(m.get("scale") or 1) or 1.0
                w, h = float(m["width"]) / scale, float(m["height"]) / scale
                if int(m.get("transform") or 0) % 2:  # 90/270 (flipped or not): pre-rotation size
                    w, h = h, w
                out.append(Monitor(float(m["x"]), float(m["y"]), w, h))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise HyprUnavailable(f"j/monitors: bad reply: {e}") from e
        if not out:
            raise HyprUnavailable("j/monitors: no monitors")
        for mon in out:
            if mon.x <= x < mon.x + mon.w and mon.y <= y < mon.y + mon.h:
                return mon
        return out[0]

    async def check(self) -> None:
        """Raise HyprUnavailable unless the cursor can be placed.

        Re-learns the move form by placing the cursor where it already is.
        """
        x, y = await self.cursor_pos()
        self._form = None
        if not await self._send_move(round(x), round(y)):
            raise HyprUnavailable("hyprland rejected every cursor move form")
        self.available = True
        self._logged.discard("noform")
        self._logged.discard("stale")

    def move(self, x: int, y: int) -> None:
        """Non-blocking, coalescing cursor placement. Never raises."""
        try:
            if not self.available:
                return
            self._pending = (round(x), round(y))
            if self._task is None or self._task.done():
                self._task = asyncio.get_running_loop().create_task(self._sender())
        except RuntimeError:
            self._pending = None
            self._log_once("noloop", "hyprland: move() with no running event loop; dropped")
        except Exception:
            log.exception("hyprland: move() failed")

    def cancel_moves(self) -> None:
        """Drop a queued placement. A send already in flight can't be recalled."""
        self._pending = None

    async def _sender(self) -> None:
        while self._pending is not None:
            x, y = self._pending
            self._pending = None
            try:
                if await self._send_move(x, y):
                    self._logged.discard("send")
                else:
                    self._pending = None  # unavailable: drop until check()
                    return
            except HyprUnavailable as e:
                self._log_once("send", "hyprland: cursor move failed: %s", e)
            except Exception:
                log.exception("hyprland: cursor move failed")

    async def close(self) -> None:
        self._pending = None
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
