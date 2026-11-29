"""Control file: CLI asks the running daemon to pair/forget or change air mode."""
import json
import os
import time
from pathlib import Path

from .status import atomic_write_json, ensure_runtime_dir, runtime_dir

COMMANDS = ("pair", "forget", "air-on", "air-off", "air-toggle", "air-recenter")
MAX_AGE = 30.0


def control_path() -> Path:
    return runtime_dir() / "control.json"


def request(cmd: str) -> None:
    if cmd not in COMMANDS:
        raise ValueError(f"unknown control command {cmd!r}")
    ensure_runtime_dir()
    atomic_write_json(control_path(), {"cmd": cmd, "ts": time.time()})


def take() -> dict | None:
    p = control_path()
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        data = None
    try:
        os.unlink(p)
    except OSError:
        pass
    if (not isinstance(data, dict) or data.get("cmd") not in COMMANDS
            or not isinstance(data.get("ts"), (int, float))
            or time.time() - data["ts"] > MAX_AGE):
        return None
    return data
