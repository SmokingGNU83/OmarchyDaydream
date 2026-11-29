"""Entry point: run the daemon, or replay a packet capture without hardware."""
import argparse
import asyncio
import copy
import json
import logging
import signal
import sys
import time

from . import config
from .actions import Executor, RecordingSink
from .gestures import Gestures
from .protocol import parse

log = logging.getLogger("omarchy_daydream")

UINPUT_ERROR = "Cannot open /dev/uinput — log out and back in, or run omarchy-daydream doctor"


def replay(path) -> list:
    """Feed a JSONL capture ({"t": float, "hex": "..."}) through the pipeline (default config)."""
    sink = RecordingSink()
    ex = Executor(sink, run_command=lambda cmd: sink.log.append(("command", cmd)))
    g = Gestures(copy.deepcopy(config.DEFAULTS))
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            ex.handle(g.feed(parse(bytes.fromhex(rec["hex"])), float(rec["t"])))
    ex.handle(g.reset())
    return sink.log


def _recorder(path):
    f = open(path, "a", buffering=1)

    def record(data: bytes) -> None:
        try:
            f.write(json.dumps({"t": time.monotonic(), "hex": data.hex()}) + "\n")
        except OSError as exc:
            log.warning("cannot record packet: %s", exc)

    return f, record


async def _run_live(record_path=None) -> int:
    from . import actions
    from .daemon import Daemon
    from .status import write_status

    try:
        sink = actions.UinputSink()
    except Exception as exc:
        # leave the reason where the widget/CLI read it, then fail the unit
        log.error("cannot open /dev/uinput: %s", exc)
        try:
            write_status("error", battery=None, address=None, error=UINPUT_ERROR)
        except OSError as werr:
            log.warning("cannot write status: %s", werr)
        return 1
    rec_file, on_raw = _recorder(record_path) if record_path else (None, None)
    try:
        d = Daemon(sink, on_raw=on_raw)
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, d.stop)
        await d.run()
        return 0
    finally:
        sink.close()
        if rec_file:
            rec_file.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="omarchy_daydream")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--replay", metavar="FILE", help="replay a JSONL capture and print the input log")
    mode.add_argument("--record", metavar="FILE", help="run the daemon and append raw packets to FILE")
    args = ap.parse_args(argv)
    if args.replay:
        for entry in replay(args.replay):
            print(entry)
        return 0
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    return asyncio.run(_run_live(args.record))


if __name__ == "__main__":
    sys.exit(main())
