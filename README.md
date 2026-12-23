# ZeroControl

Use a USB or Bluetooth gamepad as a keyboard on the M5Stack Cardputer Zero.

ZeroControl reads a controller and presses keyboard keys for you. It runs as a
small background service, so it keeps working after a reboot and picks up a
controller you connect later.

![Key mapping](screenshots/mapping.png)

## Key map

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

- Hold a direction and it repeats.
- Dead zones follow the range each pad reports, so pads with short or off-centre
  sticks still register.
- A controller connected after start is picked up without a restart.
- A key still held when you disconnect the pad is released, so no key sticks.
- Pads that label their face buttons by console letter (`BTN_A`, `BTN_B`,
  `BTN_X`, `BTN_Y`) are read as the matching face button. A d-pad that reports
  as a hat switch (`ABS_HAT0X`, `ABS_HAT0Y`), as the Xbox Wireless Controller
  does, works like the stick. Both were checked on the device.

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
a small text screen with the service state, the connected gamepad, and the key
map. Press any key to go back to the launcher. That screen never changes the
service or the keyboard link. The daemon also takes a per-user lock, so a
second copy cannot start while the service runs.

## What does not work yet

- The launcher link uses APPLaunch's user service and the
  `LV_LINUX_KEYBOARD_DEVICE` setting. If a future APPLaunch changes that,
  ZeroControl falls back to a plain virtual keyboard and the launcher will
  ignore it.
- There is no config file or on-device menu. The key map is the table in
  `zerocontrol/core.py`.
- The Xbox Wireless Controller was tested over Bluetooth on the Cardputer
  Zero: the d-pad sent the arrow keys, and Select and Back worked. The face
  and shoulder buttons were not checked by hand on Bluetooth yet.

## Please help

This is an early release. It has not been through wide hardware testing.
Useful reports:

- Your pad model, and whether it is on USB or Bluetooth.
- The output of `zerocontrol --list`.
- Which keys you expected each button to send.

Open an issue with that, or send a pull request with the fix.

## Install

The package is built for the Cardputer Zero (Debian 13 "trixie", arm64,
Python 3.13) and for the APPLaunch store:

```sh
# from the store, or from a .deb built by CI
apt install ./zerocontrol_0.7-m5stack1_arm64.deb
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
zerocontrol --status           # show status and key map (the app entry)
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

CI does the same on an arm64 Linux runner: `.github/workflows/build.yml` runs
the tests on Linux and uploads the `.deb` as an artifact.

To run the tests locally:

```sh
python3 -m unittest discover -s tests
```

## Dependencies

- Python 3.9 or newer.
- `python3-evdev` (Debian package `python3-evdev`) at run time on the device.
- For packaging: `dpkg-dev`, `fakeroot`, and AppBuilder's `pack-deb.sh`.

## License

MIT. See [LICENSE](LICENSE).

The build fetches `scripts/pack-deb.sh` from
[CardputerZero/AppBuilder](https://github.com/CardputerZero/AppBuilder) at a
pinned commit. That project is the work of the Cardputer Zero team, and its
files keep their own licence.

## Support

If this saved you some typing on a tiny keyboard:
[Buy me a coffee](https://buymeacoffee.com/einnovoeg).
