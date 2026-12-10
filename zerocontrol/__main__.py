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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    from . import backend
    from .daemon import RESCAN_INTERVAL, ZeroControlDaemon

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
        output = backend.KeyboardOutput()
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
