# ZeroControl

Use a USB or Bluetooth gamepad as a keyboard on the M5Stack Cardputer Zero.

ZeroControl reads a controller and presses keyboard keys for you. It runs as a
small background service, so it keeps working after a reboot and picks up a
controller you connect later. The ZeroControl icon opens a settings screen
where you can change what every button does and tune the controls.

If ZeroControl is useful to you, you can [buy me a coffee](https://buymeacoffee.com/einnovoeg).

![ZeroControl settings screen](screenshots/settings.png)

## Settings screen

Open the ZeroControl app in APPLaunch. It runs in the terminal page as a
framed control panel. It shows a service status LED, the connected gamepad,
coloured button icons for every control, a selection marker and block gauges
for the timing options.

- `Up` / `Down`: move through the list.
- `Left` / `Right`: change the selected control or value. `Enter` also moves a
  control to its next key.
- `Enter`: open a section.
- `Esc` or `Backspace` (the gamepad's B and X by default): go back, or close the
  screen from the main menu.

What you can change:

- **Controls**: 18 pad controls (A, B, X, Y, LB, RB, LT, RT, Select, Start, D-pad
  up/down/left/right and left stick up/down/left/right). Each one maps to one
  of these keys: `KEY_ENTER`, `KEY_ESC`, `KEY_BACK`, `KEY_BACKSPACE`, `KEY_TAB`,
  `KEY_MENU`, `KEY_SPACE`, `KEY_UP`, `KEY_DOWN`, `KEY_LEFT`, `KEY_RIGHT`,
  `KEY_PAGE_UP`, `KEY_PAGE_DOWN`, `KEY_HOME`, `KEY_END`, `KEY_DELETE`.
- **Options**: stick dead zone, repeat delay, repeat interval, hold-to-repeat
  on/off, and left stick on/off.
- **Reset defaults**: put every control and option back to the table below.

Each change is saved at once to `~/.config/zerocontrol/config.json`. The
running service reloads the file within two seconds, so changes apply without
a restart and keys held when you change a control are released first. The file
is in your home directory, so updates and reinstalls of ZeroControl keep your
settings. You can also edit the file by hand; `ZEROCONTROL_CONFIG` selects a
different path.

## Default key map

| Pad input | Keyboard key |
| --- | --- |
| D-pad or left stick up | `KEY_UP` |
| D-pad or left stick down | `KEY_DOWN` |
| D-pad or left stick left | `KEY_LEFT` |
| D-pad or left stick right | `KEY_RIGHT` |
| A (south face), START | `KEY_ENTER` |
| B (east face) | `KEY_ESC` |
| X (north face) | `KEY_BACKSPACE` |
| Y (west face) | `KEY_MENU` |
| SELECT | `KEY_BACK` |
| L1 / LB | `KEY_PAGE_UP` |
| R1 / RB | `KEY_PAGE_DOWN` |
| L2 / LT trigger | `KEY_HOME` |
| R2 / RT trigger | `KEY_END` |

- Hold a direction key and it repeats; the delay and rate are settings.
- Dead zones follow the range each pad reports, so pads with short or off-centre
  sticks still register. The dead zone is a setting.
- A controller connected after start is picked up without a restart.
- A key still held when you disconnect the pad is released, so no key sticks.
- Pads that label their face buttons by console letter (`BTN_A`, `BTN_B`,
  `BTN_X`, `BTN_Y`) are read as the matching face button. A d-pad that reports
  as a hat switch (`ABS_HAT0X`, `ABS_HAT0Y`), as the Xbox Wireless Controller
  does, works like the stick. Both were checked on the device.
- Analog triggers press once when pulled past half way and release below about
  a third. Bluetooth Xbox pads send them as `ABS_BRAKE` (LT) and `ABS_GAS`
  (RT); USB pads that use `ABS_Z`/`ABS_RZ` for triggers are read the same way.
  Pads that send digital `BTN_TL2`/`BTN_TR2` buttons work too.

## How it works

ZeroControl reads the gamepad with evdev and writes the mapped keys to a
virtual keyboard with uinput. It does not remap the built-in keypad; it only
copies the keypad's events into the virtual keyboard so the physical keyboard
keeps working.

APPLaunch opens only one keyboard at start: its built-in keypad. So ZeroControl
points APPLaunch at its virtual keyboard. It makes a stable link to the virtual
keyboard, adds a small systemd user drop-in for `APPLaunch.service` that sets
`LV_LINUX_KEYBOARD_DEVICE`, and restarts the launcher once. The link and the
drop-in are in the user's home, so no root permission is needed. When ZeroControl
stops, it removes the drop-in and the link and restarts APPLaunch on the
built-in keypad again.

ZeroControl has no window of its own. The ZeroControl icon in APPLaunch opens
the settings screen described above. The screen never changes the service or
the keyboard link, and it does not start a second daemon. The daemon also takes
a per-user lock, so a second copy cannot start while the service runs.

## What does not work yet

- The launcher link uses APPLaunch's user service and the
  `LV_LINUX_KEYBOARD_DEVICE` setting. If a future APPLaunch changes that,
  ZeroControl falls back to a plain virtual keyboard and the launcher will
  ignore it.
- There is one key map for everything. Per-app profiles, macros and button
  combinations are not there yet, and a control can only send a key from the
  fixed list above.
- The Bluetooth Xbox Wireless Controller turns itself off after about 15
  minutes with no button presses. That timer is in the controller firmware;
  Linux and ZeroControl cannot change it. Press the Xbox button to turn the
  controller on again; ZeroControl picks it up without a restart.
- The Xbox Wireless Controller was tested over Bluetooth on the Cardputer
  Zero: the d-pad sent the arrow keys, and Select and Back worked. The face
  and shoulder buttons were not checked by hand on Bluetooth yet.

## Please help

This is an early release. It has not been through wide hardware testing.
Useful reports:

- Your pad model, and whether it is on USB or Bluetooth.
- The output of `zerocontrol --list`.
- Which keys you expected each button to send, or which settings you want.

Open an issue with that, or send a pull request with the fix.

## Install

The package is built for the Cardputer Zero (Debian 13 "trixie", arm64,
Python 3.13) and for the APPLaunch store:

```sh
# from the store, or from a .deb built by CI
apt install ./zerocontrol_1.0.0-m5stack1_arm64.deb
```

The package installs a systemd service (`zerocontrol.service`), a udev rule that
lets the `input` group write to `/dev/uinput`, and a `modules-load.d` file for
`uinput`. It starts on install and on every boot. Starting the service makes
APPLaunch open the ZeroControl virtual keyboard; stopping the service puts the
launcher back on the built-in keypad.

To run it by hand:

```sh
zerocontrol --verbose          # print every key transition
zerocontrol --list             # list detected pads and exit
zerocontrol --status           # settings screen in a terminal, else status
zerocontrol --device /dev/input/event3
```

`postinst` binds the service to the first normal account, which is the account
the first-boot wizard creates, so it can read the controller and write to
`/dev/uinput`.

## Build from source

The package uses AppBuilder's `pack-deb.sh`. Put this repo next to an AppBuilder
checkout and build the `app` directory:

```sh
AppBuilder/scripts/pack-deb.sh app --output-dir dist
```

CI does the same on an arm64 Linux runner: `.github/workflows/build.yml` runs a
Python compile check on Linux and uploads the `.deb` as an artifact.

## Dependencies

- Python 3.9 or newer.
- `python3-evdev` (Debian package `python3-evdev`) at run time on the device.
- For packaging: `dpkg-dev`, `fakeroot`, and AppBuilder's `pack-deb.sh`.

## License

MIT. See [LICENSE](LICENSE).

The build fetches `scripts/pack-deb.sh` from
[CardputerZero/AppBuilder](https://github.com/CardputerZero/AppBuilder) at a
pinned commit. That project is the work of the Cardputer Zero team, and its
files keep their own licence. `python3-evdev` is a runtime dependency and keeps
its own licence.

## Support

If this saved you some typing on a tiny keyboard:
[Buy me a coffee](https://buymeacoffee.com/einnovoeg).
