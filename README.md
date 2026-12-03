# Daydream Controller for Omarchy

Use a Google Daydream VR controller as a couch remote for Omarchy: the touchpad
moves the pointer, its edges scroll, and the buttons click, play/pause, go back
and change the volume. On Hyprland you can also switch on an air mouse and point
the controller at the screen to move the cursor.

<p align="center">
  <img src="docs/images/panel.png" width="320" alt="The Daydream menu: connection and battery, pointer and air-mouse settings, a labelled drawing of the controller, and the button mappings">
</p>

A bar widget shows the connection and battery, and its menu pairs the
controller and edits every setting. The controller is not a normal Bluetooth
HID device, so a small Python daemon (`python-bleak` + `python-evdev`, run as a
user systemd service) reads its BLE stream and drives a virtual mouse and
keyboard through `/dev/uinput`.

## Requirements

- Omarchy (Hyprland) and a Bluetooth adapter.
- A Google Daydream controller.
- The air mouse needs Hyprland: the daemon places the cursor through
  Hyprland's IPC.

## Install

Install a tagged release from a git clone, so you run exactly the code you
checked. Replace `v0.2.4` with the
[latest release](https://github.com/SmokingGNU83/OmarchyDaydream/releases):

```
git clone --branch v0.2.4 --depth 1 https://github.com/SmokingGNU83/OmarchyDaydream.git
cd OmarchyDaydream
git rev-parse HEAD
```

Check that the commit hash printed matches the one published for that
version on its release page, then read `install.sh` and run it:

```
less install.sh
./install.sh
```

Run from a clone, `install.sh` installs that clone's checked-out commit as the
plugin and fetches nothing else from the network. You can delete the clone
afterwards.

If you added the plugin another way (for example
`omarchy plugin add https://github.com/SmokingGNU83/OmarchyDaydream.git`), the
bar widget shows **Finish setup**, which runs the installed copy's `install.sh`
in a terminal.

`install.sh` is safe to run again. It:

- installs the plugin `smokinggnu83.daydream` from the clone, or moves an
  existing install to the clone's commit;
- installs `python-bleak` and `python-evdev` if they are missing;
- installs a udev rule
  (`/etc/udev/rules.d/70-omarchy-daydream-uinput.rules`, with `sudo`) only if
  you can't already write `/dev/uinput`. You may need to log out and back in
  after that;
- enables and starts `bluetooth.service` (with `sudo`) if it isn't already;
- links `omarchy-daydream` into `~/.local/bin`, installs and starts the
  `omarchy-daydream.service` user unit (restarting it after an update);
- puts the widget on the right of the bar if it isn't there yet.

It refuses to run as root or outside Omarchy. It records the system changes it
made (the udev rule, enabling bluetooth) in `~/.config/omarchy-daydream/.installed`,
so the uninstaller undoes only those.

To update, clone the newer tag and run its `install.sh` the same way. Your
settings are kept.

## First pairing

1. Make sure no other Daydream controller nearby is awake.
2. Hold **Home** on the controller until it wakes.
3. Open the bar menu and click **Pair controller**.

Pairing bonds the controller with this computer: BlueZ stores an encryption
key for it, and the controller's address is saved. The widget shows
**Connected**. After that it reconnects by itself when you press a button to
wake it. **Forget** clears the saved controller.

Only a bonded controller is ever used. Every later connection has to encrypt
with the stored key before any button press or movement reaches your mouse or
keyboard, so a device that only copies the controller's address is refused.
If more than one controller is advertising when you click **Pair**, pairing
stops and asks you to turn the others off. If the bond is lost (for example
after removing the controller in Bluetooth settings), the widget says so and
waits until you pair again. The Daydream has no screen or keypad, so the
first pairing can't be confirmed with a code: pair it in a place where no
one else is trying to pair a controller at the same time.

## Which button is which

- **App** is the upper round button.
- **Home** is the lower round button.
- **Volume + / −** is the rocker on the right edge.

The menu has a drawing of the controller: press a button on your controller
and it lights up there.

## Default mapping

| Control | Action | Default |
|---|---|---|
| Touchpad | slide | move the pointer |
| Touchpad click | press | left click (hold and slide to drag) |
| App | tap | right click |
| App | hold | `f` (fullscreen in video players and browsers), fires on release |
| App | long hold (1.5 s) | toggle air mouse |
| Home | tap | play/pause |
| Home | hold | `alt+left` (browser back) |
| Home | long hold | nothing |
| Volume + | tap | volume up, repeats while held |
| Volume − | tap | volume down, repeats while held |
| In air mode: Home | tap | recentre the air mouse (normal mode: play/pause) |

Hold time is 450 ms and long hold time is 1500 ms (800–4000, always longer than
the hold time). For a button with a long-hold action:

- releasing before the hold time is a tap;
- releasing between the hold time and the long hold time fires the hold action
  **on release** (so App's `f` fires when you let go);
- holding for the long hold time fires the long-hold action while still held.

A button with no long-hold action fires its hold at the hold time.

You can set each button and gesture from the bar menu to a preset, a key combo
(**Key combo…**, for example `ctrl+w`), a shell command (**Command…**), or
**None**. There are two fullscreen presets: **Fullscreen (f)** sends `f`, which
video players and browser video use; **Fullscreen (Sup+f)** sends Super+F,
Omarchy's shortcut to make the focused window fullscreen.

## Edge scrolling

The edges of the touchpad scroll instead of moving the pointer:

- a touch that **starts** in the right 20 % of the pad scrolls vertically;
- a touch that **starts** in the bottom 20 % scrolls horizontally;
- anywhere else, the touch moves the pointer.

Where the touch starts decides the mode for the whole slide, so you can drift
out of the strip without the mode changing. The bottom-right corner counts as
the right edge (vertical). Set the strip width with the **Scroll edge** slider;
0 turns edge scrolling off. **Natural scroll** reverses the direction.

## Air mouse

Point the controller at the screen and the cursor goes where it points, like a
laser pointer. It needs Hyprland ("Air mouse needs Hyprland" otherwise) and a
connected controller ("Controller not connected" otherwise). Air mode always
starts off after a restart or reconnect.

- **Turn it on or off:** hold App for 1.5 s, use the **Air mouse on** switch in
  the menu, or run `omarchy-daydream air on|off|toggle`. A notification says
  "Air mouse on" or "Air mouse off", and the bar icon changes to a cursor with
  the tooltip "Air mouse".
- **Turning it on recentres:** the direction you are pointing becomes the
  middle of the screen, and the cursor jumps to the centre of its monitor.
- **Recentre while aiming** (to correct drift): point at the middle of the
  screen and tap Home, press **Recentre** in the menu, or run
  `omarchy-daydream air recenter`. Outside air mode, Home tap is still
  play/pause. Set the **In air mode: Home tap** row to **Same as normal** to
  keep play/pause in air mode too.
- **Switching monitors:** air mode stays on one monitor. Turn it off, move to
  the other monitor with the touchpad, and turn it on again.
- **Touchpad in air mode:** click, drag and edge scrolling work as usual;
  pointer slides are ignored.
- **It turns itself off** when the controller is idle for the **Auto-off** time
  (default 60 s, 0 = never), when something else moves the cursor (the real
  mouse, a keyboard warp, an app), and when the controller disconnects. The
  cursor stays where it is. Idle means no motion, no touch and no button held,
  so scrolling with your thumb while your wrist rests keeps air mode on.
- **Notifications:** "Air mouse on", "Air mouse off", "Air mouse off (idle)"
  and "Air mouse off (cursor moved)" follow the connection notification setting
  (`notify.connection`). A disconnect only sends "Daydream controller
  disconnected".

The menu's **Air mouse** section has the switch, **Recentre**, and the
**Range** (degrees from the centre to the left or right screen edge, default
25), **Smoothing** and **Auto-off** sliders. In the config these are
`air.range`, `air.smoothing` and `air.idle_off_s`. Any button can also be set
to **Toggle air mouse** or **Recentre air mouse**; the `air_buttons` config
block holds the mappings used while aiming.

## Settings, CLI and troubleshooting

Settings live in `~/.config/omarchy-daydream/config.json`. Change them from the
bar menu, or from a shell:

```
omarchy-daydream config get --json
omarchy-daydream config set pointer.speed 1.4
omarchy-daydream status --json
```

Other commands: `pair`, `forget`, `enable`, `disable`, `restart`, and
`air on|off|toggle|recenter`. Middle-click on the widget also turns the
controller on or off.

If something doesn't work, run:

```
omarchy-daydream doctor
```

It checks the Python packages, `/dev/uinput` access, `bluetooth.service`, the
adapter's power state and the user unit, and prints a fix for each problem.

The daemon logs to the journal:

```
journalctl --user -u omarchy-daydream -f
```

If the daemon cannot start (for example it cannot open `/dev/uinput`), the bar
menu shows the reason under **Start daemon**. systemd retries a few times, then
waits until you start it again. After a plugin update, the menu offers
**Restart daemon** to load the new version.

## Uninstall

```
bash ~/.config/omarchy/plugins/smokinggnu83.daydream/uninstall.sh          # keep settings
bash ~/.config/omarchy/plugins/smokinggnu83.daydream/uninstall.sh --purge  # also delete ~/.config/omarchy-daydream
```

It stops and removes the user service, the `~/.local/bin/omarchy-daydream`
link, the widget on the bar and the plugin, plus the udev rule if `install.sh`
added it. It leaves the packages and `bluetooth.service` alone and prints how to
remove or disable them.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the code layout, running the tests
and installing a local checkout.

## License

MIT. See [LICENSE](LICENSE).
