# ZeroControl

Drive the M5Stack Cardputer Zero launcher with a gamepad.

ZeroControl reads a USB or Bluetooth pad and presses launcher keys for you.
It runs as a small background service, so it keeps working after a reboot and
picks up a controller you plug in later.

![Key mapping](screenshots/mapping.png)

## What it does

- A face button launches the app under the cursor; other buttons and the
  d-pad step through the grid.
- The stick and the d-pad step through the grid. Hold a direction and it
  repeats.
- Dead zones follow the range each pad reports, so pads with short or off-centre
  sticks still register.
- Saved settings: per-controller thresholds, per-device remaps, remap profiles
  and macros, stored in one JSON file.
- A controller plugged in after start is picked up without a restart.
- A key still held when you unplug the pad is released, so the launcher does not
  get a stuck key.

## Key map

APPLaunch's home screen acts on three keys only. `KEY_LEFT` and `KEY_RIGHT`
switch items when pressed, and `KEY_ENTER` launches the current app when
released. `KEY_UP`, `KEY_DOWN`, `KEY_BACK`, `KEY_MENU`, `KEY_HOME`, `KEY_ESC`
and the page keys do nothing there, so no default below uses them.

| Pad input | Launcher key | On the home screen |
| --- | --- | --- |
| A (south face), Y (north face), START | `KEY_ENTER` | launch the current app |
| X (west face), L1, SELECT | `KEY_LEFT` | next item |
| B (east face), R1 | `KEY_RIGHT` | previous item |
| D-pad left, stick left, d-pad up, stick up | `KEY_LEFT` | next item |
| D-pad right, stick right, d-pad down, stick down | `KEY_RIGHT` | previous item |

Two pad habits are handled too. A pad that labels its buttons by console
letter (`BTN_A`, `BTN_B`, `BTN_X`, `BTN_Y`) is read as the matching face
button. A d-pad that reports as a hat switch (`ABS_HAT0X`, `ABS_HAT0Y`), as
the Xbox Wireless Controller does, steers like the stick. Both were checked on
the device.

Because the launcher has no vertical movement, stick up and down repeat
`KEY_LEFT` and `KEY_RIGHT` instead of `KEY_UP` and `KEY_DOWN`. Holding a
direction repeats it.

Any of these can be changed per pad with `map_button()`, for example
`map_button(device, "BTN_EAST", "KEY_ESC")` to get a back button inside the
launcher's own pages, which do handle ESC.

## How it works

APPLaunch opens exactly one keyboard when it starts and keeps that device. A
plain virtual keyboard is invisible to it. The launcher picks its keyboard in
this order: the `keyboard_device` setting, then the
`LV_LINUX_KEYBOARD_DEVICE` variable, then
`/dev/input/by-path/platform-3f804000.i2c-event`. ZeroControl uses the variable:

1. it creates a virtual keyboard that copies the real keypad's name and ids,
2. it publishes a stable symlink to it in `~/.local/share/zerocontrol/`,
3. it sets `LV_LINUX_KEYBOARD_DEVICE` to that symlink in a systemd user
drop-in for APPLaunch,
4. it grabs the real keypad and forwards its events, so the built-in keyboard
   keeps working,
5. it restarts the launcher once, so the launcher opens the new device,
6. on stop it removes the drop-in and restarts the launcher again, which then
   opens the built-in keypad.

Steps 2 and 3 stay in your home directory, so the service needs no root and
no special permission. The package prepares everything; you do not edit the
launcher.

## What does not work yet

- A remap target outside the built-in key list is not guaranteed. The virtual
  keyboard only advertises the keys in `KEY_NAMES` in `zerocontrol/backend.py`.
- There is no on-device menu. Calibration, remaps and macros are set by editing
  the config file.
- Bluetooth pads are not verified. The code path is the same evdev path as USB,
  but nobody has reported a Bluetooth test yet.
- Settings written by a build older than 0.1 can map the stick wrongly, because
  the thresholds are now a fraction of each axis half-range. Delete
  `~/.config/zerocontrol/config.json` once after upgrading.

## Please help

This is an early release. It passes 43 unit tests, but it has not been through
wide hardware testing. Useful reports:

- Your pad model, and whether it is on USB or Bluetooth.
- The output of `zerocontrol --list`.
- What the launcher did when you pressed each button and moved the stick.

Open an issue with that, or send a pull request with the fix.

## Install

The package is built for the Cardputer Zero (Debian 13 "trixie", arm64,
Python 3.13) and for the APPLaunch store:

```sh
# from the store, or from a .deb built by CI
apt install ./zerocontrol_0.3-m5stack1_arm64.deb
```

The package installs a systemd service (`zerocontrol.service`), a udev rule that
lets the `input` group write to `/dev/uinput`, and a `modules-load.d` file for
`uinput`. It starts on install and on every boot.

To run it by hand:

```sh
zerocontrol --verbose          # print every key transition
zerocontrol --list             # list detected pads and exit
zerocontrol --device /dev/input/event3
zerocontrol --config /path/to/config.json
```

Settings live in `~/.config/zerocontrol/config.json` (or `$XDG_CONFIG_HOME`).
`postinst` binds the service to the first normal account, which is the account
the first-boot wizard creates and the one APPLaunch runs as, so that is the
config it reads.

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
