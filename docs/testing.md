# Manual test checklists

The automated tests use no hardware. Before a release, check by hand.

## Hardware checklist

- [ ] **Pair:** hold Home to wake the controller, click **Pair controller**;
      the widget shows Connected and the address is saved.
- [ ] **Bonded:** `bluetoothctl info <address>` shows `Paired: yes` and
      `Bonded: yes`. With `sudo btmon` running, a reconnect shows
      "LE Start Encryption" and "Encryption Change ... Encryption: Enabled"
      before the first notification.
- [ ] **Unbonded refused:** `bluetoothctl remove <address>`, wake the
      controller: the widget shows the "not paired with this computer" error
      and the pointer never moves. Pair again and it connects.
- [ ] **Move:** the pointer follows the thumb smoothly, with no jitter at rest;
      the speed and acceleration sliders take effect.
- [ ] **Click:** touchpad click is a left click; click, hold and slide drags.
- [ ] **Scroll:** right strip scrolls vertically, bottom strip horizontally,
      decided by where the touch starts; natural scroll reverses it.
- [ ] **Buttons:** App tap and hold, Home tap and hold, Volume + and − tap and
      hold-to-repeat each do what the menu says.
- [ ] **Sleep and wake:** let the controller sleep, press a button; it
      reconnects without opening the menu.
- [ ] **Battery:** the widget tooltip and menu show a battery %.
- [ ] **Toggle off/on:** the menu switch (and middle-click on the widget)
      stops and restores input.
- [ ] **Air toggle:** App long hold (1.5 s) and the menu switch both turn air
      mouse on and off, with a notification and the bar icon change.
- [ ] **Air recentre:** on each monitor, turning air on centres the cursor
      there; Home tap re-centres while aiming.
- [ ] **Air aim:** pointing across the screen moves the cursor smoothly,
      with no jitter when held still.
- [ ] **Air click, drag, scroll:** all work while air mode is on.
- [ ] **Air auto-off:** put the controller down for 60 s; air turns off.
      Scrolling with the thumb (wrist still) for over 60 s keeps it on.
- [ ] **Air yields to the mouse:** grab the real mouse while aiming; air turns
      off with "Air mouse off (cursor moved)".
- [ ] **Air switch monitor:** air off, move to the other monitor with the
      touchpad, air on; the cursor centres on the new monitor.
- [ ] **Air disconnect:** disconnecting the controller turns air off.
- [ ] **App short hold:** still sends `f` (fullscreen), on release.
- [ ] **Fullscreen (Sup+f) preset:** set a button to it; pressing it toggles
      Omarchy fullscreen on the focused window.
- [ ] **Pinned install:** `git clone --branch vX.Y.Z --depth 1` the public repo,
      run `./install.sh`; `git -C ~/.config/omarchy/plugins/smokinggnu83.daydream
      rev-parse HEAD` equals the clone's `git rev-parse HEAD`.
- [ ] **Uninstall cleanliness:** after `uninstall.sh`, there is no service, no
      `~/.local/bin/omarchy-daydream`, no widget on the bar and no
      `~/.config/omarchy/plugins/smokinggnu83.daydream` folder; the udev rule
      is gone if the installer added it.

## Menu checklist

- [ ] Each button's dropdown lists the presets, then **Key combo…** and
      **Command…**, and picking a preset changes what the button does.
- [ ] **Key combo…** shows a text field; a valid combo (`ctrl+w`) is saved, an
      invalid one (`ctrl+nope`) shows an inline error and changes nothing.
- [ ] **Command…** shows a text field; a command (`notify-send hi`) is saved
      and runs on the button.
- [ ] The pointer speed, acceleration, scroll speed and scroll edge sliders save
      and take effect without a restart.
- [ ] The **Natural scroll** toggle saves and flips the scroll direction.
- [ ] The header switch and middle-click on the widget enable and disable the
      controller, and the icon dims when disabled.
- [ ] **Pair controller** starts a scan; **Forget** clears the saved
      controller.
- [ ] **Reset to defaults** restores the default mapping table in the README
      and the default pointer and scroll settings.
- [ ] The **Air mouse** section: the switch and **Recentre** work with a
      connected controller; the **Range**, **Smoothing** and **Auto-off**
      sliders save and take effect.
- [ ] App long hold, Home long hold and **In air mode: Home tap** rows offer
      the presets (the last also **Same as normal**).
- [ ] With the service stopped, the menu offers **Start daemon**; after a
      plugin update, it offers **Restart daemon**.
