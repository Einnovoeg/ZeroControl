"""Command-line entry point for ZeroControl (``python -m zerocontrol``)."""
from __future__ import annotations

import argparse
import functools
import signal
import sys
import threading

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
        description="Remap a gamepad to keyboard keys.",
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
        "-v", "--verbose", action="store_true", help="print every key transition"
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="open the settings screen (prints the status when not in a terminal)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.status:
        # The APPLaunch app entry runs this in its terminal page. It only reads
        # status: no lock, no virtual keyboard, and no change to the running
        # service.
        from . import status

        return status.show()

    from . import instance

    # Only one daemon may own the gamepads and the launcher's virtual keyboard.
    # A second start (for example the ZeroControl app entry in APPLaunch) exits
    # before it touches any device, link or service.
    lock = None
    if not args.list:
        lock = instance.InstanceLock()
        try:
            if not lock.acquire():
                print(
                    "zerocontrol: already running (systemctl status zerocontrol)",
                    file=sys.stderr,
                )
                return 0
        except OSError as exc:
            print(
                f"zerocontrol: cannot use lock file ({exc}); continuing without it",
                file=sys.stderr,
            )
            lock = None

    try:
        return _run(args)
    finally:
        if lock is not None:
            lock.release()


def _run(args) -> int:
    from . import backend, launcher
    from .daemon import RESCAN_INTERVAL, ZeroControlDaemon

    # Stop signals only set flags. Raising here could interrupt cleanup and
    # skip the launcher restore, which is exactly how APPLaunch can be left
    # pointing at a dead keyboard.
    stop = threading.Event()
    daemon = None

    def _stop(*_args):
        stop.set()
        if daemon is not None:
            daemon.stop()

    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            signal.signal(sig, _stop)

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
            "zerocontrol: no gamepads detected yet; waiting for one to be connected "
            "(use --device /dev/input/eventN to wait for a specific node)",
            file=sys.stderr,
        )

    try:
        # The launcher reads only the keyboard it opens at start, so this also
        # points APPLaunch at the virtual keyboard (see zerocontrol.launcher).
        output = launcher.open_keyboard()
    except backend.BackendUnavailable as exc:
        for device in devices:
            device.close()
        print(f"zerocontrol: {exc}", file=sys.stderr)
        return 1

    if args.verbose:
        output = _LoggingOutput(output)

    from .config import ConfigStore

    config_store = ConfigStore()
    mapper = ControllerInputMapper(config_store.load())

    def _reload_config() -> None:
        fresh = config_store.load_if_changed()
        if fresh is None:
            return
        for transition in mapper.apply_config(fresh):
            output.emit(transition.key, transition.pressed)

    daemon = ZeroControlDaemon(
        mapper=mapper,
        output=output,
        discovery=functools.partial(backend.discover_gamepads, args.device),
        rescan_interval=RESCAN_INTERVAL,
        reload=_reload_config,
    )
    for device in devices:
        daemon.add(device)

    try:
        if not stop.is_set():
            daemon.run()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            daemon.close()
        finally:
            output.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
