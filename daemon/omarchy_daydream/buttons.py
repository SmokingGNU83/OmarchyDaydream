"""Raw button state for the menu's controller diagram: written only when it changes."""
import logging
from pathlib import Path

from . import status
from .protocol import Packet

log = logging.getLogger("omarchy_daydream")

_NAMES = ("click", "app", "home", "vol_up", "vol_down")
_ALL_FALSE = (False,) * len(_NAMES)


def buttons_path() -> Path:
    return status.runtime_dir() / "buttons.json"


class ButtonsPublisher:
    def __init__(self) -> None:
        self._last: tuple | None = None  # last state written; None = unknown (stale file possible)
        self._seq = 0
        self._failing = False

    def update(self, p: Packet) -> None:
        self._write((p.click, p.app, p.home, p.vol_up, p.vol_down))

    def clear(self) -> None:
        self._write(_ALL_FALSE)

    def _write(self, state: tuple) -> None:
        if state == self._last:
            return
        obj = dict(zip(_NAMES, state))
        obj["seq"] = self._seq + 1
        try:
            status.ensure_runtime_dir()
            status.atomic_write_json(buttons_path(), obj)
        except OSError as exc:
            if not self._failing:
                log.warning("cannot write buttons state: %s", exc)
            self._failing = True
            return  # _last unchanged: the next change retries
        self._failing = False
        self._seq += 1
        self._last = state
