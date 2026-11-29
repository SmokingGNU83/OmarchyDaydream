"""Daemon status file: written by the daemon, read by the CLI."""
import json
import math
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from . import __version__

STALE_SECONDS = 10.0
STATES = ("disabled", "searching", "connecting", "connected", "error")


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(base) / "omarchy-daydream"


def ensure_runtime_dir() -> Path:
    d = runtime_dir()
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def status_path() -> Path:
    return runtime_dir() / "status.json"


def atomic_write_json(path: Path, obj: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_status(state: str, *, battery: int | None, address: str | None,
                 error: str | None, air: bool = False) -> None:
    ensure_runtime_dir()
    atomic_write_json(status_path(), {
        "version": __version__, "state": state, "battery": battery,
        "address": address, "error": error, "updated": time.time(), "air": bool(air),
    })


def _stopped() -> dict:
    return {"version": __version__, "state": "stopped", "battery": None,
            "address": None, "error": None, "updated": None, "air": False}


def _systemctl_state() -> str:
    """`systemctl --user is-active` for the unit: active, activating, failed, inactive, ..."""
    try:
        r = subprocess.run(
            ["systemctl", "--user", "is-active", "omarchy-daydream"],
            timeout=2, capture_output=True, text=True)
        return r.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


# The unit is down but not deliberately stopped: systemd is about to restart it
# (Restart=on-failure) or gave up (StartLimitBurst). The daemon's last `error`
# then says why, e.g. /dev/uinput could not be opened.
_DIED = ("activating", "failed")


def read_status(now: float | None = None,
                service_state: Callable[[], str] = _systemctl_state) -> dict:
    """Status for the CLI/widget. `stopped` whenever the daemon isn't running; a daemon
    that exited with an error (unit failed or restarting) keeps that error as
    `stopped` + `error`, however old the file is."""
    try:
        raw = json.loads(status_path().read_text())
        if not isinstance(raw, dict):
            return _stopped()
        state = raw["state"]
        updated = float(raw["updated"])
        battery = raw.get("battery")
        address = raw.get("address")
        error = raw.get("error")
        if (state not in STATES
                or not math.isfinite(updated)
                or (battery is not None and (isinstance(battery, bool) or not isinstance(battery, int)))
                or (address is not None and not isinstance(address, str))
                or (error is not None and not isinstance(error, str))):
            return _stopped()
        unit = service_state()
        if unit != "active":
            if unit in _DIED and state == "error" and error:
                return {**_stopped(), "error": error}
            return _stopped()
        age = (time.time() if now is None else now) - updated
        if age > STALE_SECONDS or age < -STALE_SECONDS:
            return _stopped()
    except Exception:
        return _stopped()
    return {"version": raw.get("version") if isinstance(raw.get("version"), str) else __version__,
            "state": state, "battery": battery, "address": address,
            "error": error, "updated": updated, "air": raw.get("air") is True}
