"""Command-line entry point for ZeroControl (``python -m zerocontrol``)."""
from __future__ import annotations

import argparse
import functools
import signal
import sys

from .config import Config
from .core import ControllerInputMapper


class _LoggingOutput:
    """Wraps an output and prints each transition (``--verbose``)."""

    def __init__(self, inner):
        self._inner = inner

    def emit(self, key: str, pressed: bool) -> None:
        print(f"{'+' if pressed else '-'} {key}", file=sys.stderr)
        self._inner.emit(key, pressed)

    def close(self) -> None:
        self._inner.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zerocontrol",
        description="Map gamepad input to Cardputer Zero launcher key events.",
    )
    parser.add_argument(
        "-l", "--list", action="store_true", help="list detected gamepads and exit"
    )
    parser.add_argument(
        "-d",
        "--device",
        action="append",
        metavar="PATH",
        help="input device path (e.g. /dev/input/event3); repeatable",
    )
    parser.add_argument(
        "-c",
        "--config",
        metavar="PATH",
        help="config file (default: ~/.config/zerocontrol/config.json)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="print every key transition"
    )
    parser.add_argument(
        "-r",
        "--restore",
        action="store_true",
        help="point the launcher back at the real keypad and exit (service stop hook)",
    )
    return parser


def _open_output():
    """Open the keyboard the launcher reads.

    APPLaunch opens only the device behind
    ``/dev/input/by-path/platform-3f804000.i2c-event``, so this takes that path
    over (see :mod:`zerocontrol.takeover`). When the takeover is not possible
    the daemon still runs with a plain virtual keyboard, which other programs
    do read.
    """
    from . import backend, takeover

    try:
        return takeover.LauncherKeyboard()
    except (OSError, backend.BackendUnavailable) as exc:
        print(
            f"zerocontrol: cannot take over the launcher keyboard ({exc}); "
            "using a plain virtual keyboard instead",
            file=sys.stderr,
        )
        return backend.KeyboardOutput()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    from . import backend
    from .daemon import RESCAN_INTERVAL, ZeroControlDaemon

    if args.restore:
        from . import takeover

        moved = takeover.restore_link()
        takeover.restart_launcher()
        state = "restored" if moved else "already in place"
        print(f"zerocontrol: launcher keyboard link {state}")
        return 0

    try:
        devices = backend.discover_gamepads(args.device)
    except backend.BackendUnavailable as exc:
        print(f"zerocontrol: {exc}", file=sys.stderr)
        return 1

    if args.list:
        for device in devices:
            print(f"{device.path}\t{device.name}")
            device.close()
        return 0

    if not devices:
        print(
            "zerocontrol: no gamepads detected yet; waiting for one to be plugged in "
            "(use --device /dev/input/eventN to wait for a specific node)",
            file=sys.stderr,
        )

    config = Config(args.config)
    mapper = ControllerInputMapper()
    config.apply(mapper)

    try:
        output = _open_output()
    except backend.BackendUnavailable as exc:
        for device in devices:
            device.close()
        print(f"zerocontrol: {exc}", file=sys.stderr)
        return 1

    if args.verbose:
        output = _LoggingOutput(output)

    daemon = ZeroControlDaemon(
        mapper=mapper,
        output=output,
        discovery=functools.partial(backend.discover_gamepads, args.device),
        rescan_interval=RESCAN_INTERVAL,
    )
    for device in devices:
        daemon.add(device)

    def _stop(*_args):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    try:
        daemon.run()
    except KeyboardInterrupt:
        pass
    finally:
        daemon.close()
        output.close()
        config.save(mapper)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
