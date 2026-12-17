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
virtual keyboard with uinput. It does not grab or change the built-in keypad.

## What does not work yet

- APPLaunch opens only one keyboard when it starts: its built-in keypad. It
  does not read the virtual keyboard ZeroControl creates, so these keys do not
  reach the launcher home screen. Programs that read all keyboards will see
  them.
- There is no config file or on-device menu. The key map is the table in
  `zerocontrol/core.py`.
- Bluetooth pads are not verified. The code path is the same evdev path as
  USB, but nobody has reported a Bluetooth test yet.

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
apt install ./zerocontrol_0.4-m5stack1_arm64.deb
```

The package installs a systemd service (`zerocontrol.service`), a udev rule that
lets the `input` group write to `/dev/uinput`, and a `modules-load.d` file for
`uinput`. It starts on install and on every boot.

To run it by hand:

```sh
zerocontrol --verbose          # print every key transition
zerocontrol --list             # list detected pads and exit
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
