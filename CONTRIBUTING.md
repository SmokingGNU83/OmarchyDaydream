# Contributing

## Layout

```
manifest.json            plugin manifest (id smokinggnu83.daydream)
BarWidget.qml            bar widget: icon, tooltip, middle-click toggle
Panel.qml                the bar menu
Presets.js               button presets offered in the menu
components/              menu parts (controller diagram, mapping row, text)
i18n/en.json             UI strings
bin/omarchy-daydream     launcher for the CLI
daemon/omarchy_daydream/
  __main__.py            entry point: run the daemon, or replay a capture
  daemon.py              main loop: config/control watching, connection, input, status
  ble.py                 bleak wrapper: find, connect and reconnect the controller
  protocol.py            decoder for the controller's 20-byte BLE packets
  gestures.py            gesture state machine: packets and time in, input events out
  pointing.py            air mouse maths: controller orientation to a point on a monitor
  air.py                 air mouse runtime state (on/off, recentre, auto-off)
  hypr.py                Hyprland IPC client used by the air mouse
  actions.py             turns gesture events into uinput events and commands
  keys.py                key names to evdev codes
  buttons.py             raw button state for the menu's controller diagram
  config.py              config defaults, validation, load/save
  control.py             control file: the CLI's requests to the running daemon
  status.py              status file written by the daemon, read by the CLI
  cli.py                 the omarchy-daydream command
install.sh, uninstall.sh installer and uninstaller
systemd/                 the omarchy-daydream.service user unit
udev/                    the uinput rule, installed only when needed
tests/                   pytest suite, installer test, packet fixtures
```

## Running the tests

```
python -m pytest -q                 # daemon, gestures, config, CLI
bash tests/test_install.sh          # install/uninstall in a sandbox HOME (dry run)
omarchy plugin validate .
PYTHONPATH=daemon python -m omarchy_daydream --replay tests/fixtures/sample.jsonl
```

The automated tests need no controller. `--replay` feeds a recorded packet
capture through the daemon instead of a live connection.

`OMARCHY_DAYDREAM_DRY_RUN=1` makes `install.sh` and `uninstall.sh` print the
`sudo`, package, `systemctl`, `udevadm` and `omarchy plugin`/`bar` commands
(prefixed `DRY:`) instead of running them, while still writing the files under
`$HOME`.

## Installing a local checkout

Run `./install.sh` from your clone. It installs the clone's checked-out
**commit** (uncommitted edits are not installed, and it warns about them) as
the plugin, or moves an existing install to that commit, then carries on from
the installed copy.

To add the plugin from some other git URL instead, feed the script on stdin so
it runs in "add" mode. `OMARCHY_DAYDREAM_REPO` takes anything `git clone`
accepts. If the plugin is already installed, this mode updates the installed
copy from its own origin instead, so run `uninstall.sh` first.

```
OMARCHY_DAYDREAM_REPO=https://example.com/you/omarchy-daydream.git bash < install.sh
```

## Before a release

The automated tests use no hardware. Work through the checklists in
[docs/testing.md](docs/testing.md) by hand.
