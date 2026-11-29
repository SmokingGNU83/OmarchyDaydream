"""omarchy-daydream command line."""
import argparse
import json
import os
import subprocess
import sys

from . import config, control
from .status import read_status

UNIT = "omarchy-daydream"
PROBE_TIMEOUT = 5


def _out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, allow_nan=False))


def _ok() -> int:
    _out({"ok": True})
    return 0


def _fail(msg) -> int:
    _out({"ok": False, "error": str(msg)})
    return 1


def _parse_value(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return text


def _set(dotted: str, value) -> int:
    try:
        cfg = config.set_path(config.load(), dotted, value)
        config.save(cfg)
    except (config.ConfigError, OSError) as e:
        return _fail(e)
    return _ok()


def cmd_status(args) -> int:
    st = read_status()
    if args.json:
        _out(st)
        return 0
    parts = [st["state"]]
    if st["battery"] is not None:
        parts.append(f"battery {st['battery']}%")
    if st["address"]:
        parts.append(st["address"])
    if st["error"]:
        parts.append(st["error"])
    print(" · ".join(parts))
    return 0


def cmd_config(args) -> int:
    if args.action == "get":
        try:
            _out(config.load())
        except (config.ConfigError, OSError) as e:
            return _fail(e)
        return 0
    return _set(args.path, _parse_value(args.value))


def _request(cmd: str) -> int:
    try:
        control.request(cmd)
    except OSError as e:
        return _fail(e)
    return _ok()


def cmd_forget(args) -> int:
    try:
        cfg = config.set_path(config.load(), "address", None)
        config.save(cfg)
        control.request("forget")
    except (config.ConfigError, OSError) as e:
        return _fail(e)
    return _ok()


def cmd_restart(args) -> int:
    try:
        return subprocess.run(["systemctl", "--user", "restart", UNIT]).returncode
    except OSError as e:
        return _fail(e)


def _run(cmd: list[str]):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=PROBE_TIMEOUT)


def _probe(label: str, fn, hint: str):
    try:
        ok = bool(fn())
    except Exception:
        ok = False
    return (label, ok, "" if ok else hint)


def _import_ok(name: str):
    def f():
        __import__(name)
        return True
    return f


def doctor_checks() -> list[tuple[str, bool, str]]:
    def bt_active():
        return _run(["systemctl", "is-active", "bluetooth"]).stdout.strip() == "active"

    def bt_powered():
        return "Powered: yes" in _run(["bluetoothctl", "show"]).stdout

    def unit_enabled():
        return _run(["systemctl", "--user", "is-enabled", UNIT]).stdout.strip() == "enabled"

    return [
        _probe("python bleak importable", _import_ok("bleak"),
               "install python-bleak (pacman -S python-bleak)"),
        _probe("python evdev importable", _import_ok("evdev"),
               "install python-evdev (pacman -S python-evdev)"),
        _probe("/dev/uinput writable", lambda: os.access("/dev/uinput", os.W_OK),
               "add a udev rule giving your user access to /dev/uinput (uaccess tag) and re-login"),
        _probe("bluetooth service active", bt_active,
               "sudo systemctl enable --now bluetooth"),
        _probe("bluetooth adapter powered", bt_powered,
               "bluetoothctl power on (is bluez-utils installed?)"),
        _probe("user unit enabled", unit_enabled,
               f"systemctl --user enable --now {UNIT}"),
    ]


def cmd_doctor(args) -> int:
    bad = 0
    for label, ok, hint in doctor_checks():
        if ok:
            print(f"✓ {label}")
        else:
            bad += 1
            print(f"✗ {label}\n    fix: {hint}")
    return 1 if bad else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="omarchy-daydream")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)
    c = sub.add_parser("config")
    csub = c.add_subparsers(dest="action", required=True)
    g = csub.add_parser("get")
    g.add_argument("--json", action="store_true")
    st = csub.add_parser("set")
    st.add_argument("path")
    st.add_argument("value")
    c.set_defaults(fn=cmd_config)
    sub.add_parser("pair").set_defaults(fn=lambda a: _request("pair"))
    sub.add_parser("forget").set_defaults(fn=cmd_forget)
    a = sub.add_parser("air")
    a.add_argument("action", choices=("on", "off", "toggle", "recenter"))
    a.set_defaults(fn=lambda args: _request(f"air-{args.action}"))
    sub.add_parser("enable").set_defaults(fn=lambda a: _set("enabled", True))
    sub.add_parser("disable").set_defaults(fn=lambda a: _set("enabled", False))
    sub.add_parser("restart").set_defaults(fn=cmd_restart)
    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
