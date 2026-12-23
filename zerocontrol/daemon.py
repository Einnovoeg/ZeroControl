"""Runtime loop that connects gamepad input to the uinput keyboard."""
from __future__ import annotations

import selectors
import time

from .core import ControllerInputMapper

#: How often the daemon looks for controllers that were plugged in or removed.
RESCAN_INTERVAL = 2.0


class ZeroControlDaemon:
    """Translate controller events into keyboard key events.

    Passing a *discovery* callable that takes ``exclude`` (a set of paths that
    are already open) and returns open device readers makes the loop keep
    running while nothing is attached: it rescans every ``rescan_interval``
    seconds, so a controller connected after the service started is picked up
    without a restart, and an unplugged one is dropped from the loop.
    """

    def __init__(
        self,
        mapper: ControllerInputMapper | None = None,
        output=None,
        discovery=None,
        rescan_interval: float | None = None,
        reload=None,
    ):
        self.mapper = mapper or ControllerInputMapper()
        self.output = output
        self._reload = reload
        self._selector = selectors.DefaultSelector()
        self._discovery = discovery
        self.rescan_interval = rescan_interval
        self._next_rescan = 0.0
        self._running = False

    @property
    def rescanning(self) -> bool:
        """True when the loop keeps watching for devices in the background."""
        return self._discovery is not None and self.rescan_interval is not None

    def dispatch(self, device_id: str, event) -> list:
        """Feed one :class:`~zerocontrol.backend.InputEvent` through the mapper."""
        if event.kind == "key":
            transitions = self.mapper.handle_key_event(
                device_id, event.code, event.value
            )
        elif event.kind == "abs":
            transitions = self.mapper.handle_axis_event(
                device_id, event.code, event.value, event.min, event.max
            )
        else:
            return []
        self._emit(transitions)
        return transitions

    def release(self, device_id: str) -> list:
        """Release every key held for *device_id* (e.g. on disconnect)."""
        transitions = self.mapper.release_device(device_id)
        self._emit(transitions)
        return transitions

    def _emit(self, transitions) -> None:
        if self.output is None:
            return
        for transition in transitions:
            self.output.emit(transition.key, transition.pressed)

    def add(self, device) -> None:
        self._selector.register(device.fd, selectors.EVENT_READ, device)

    def remove(self, device) -> None:
        try:
            self._selector.unregister(device.fd)
        except KeyError:
            pass
        self.release(device.path)
        device.close()

    def stop(self) -> None:
        """Ask :meth:`run` to return after the current batch of events."""
        self._running = False

    def run(self, timeout: float | None = None) -> None:
        """Poll devices (and rescan for new ones) until :meth:`stop` is called.

        Without a discovery callable the loop still ends as soon as no device
        is registered, which keeps the plain, hardware-free usage simple.
        """
        self._running = True
        self._rescan()
        try:
            while self._running and (self._selector.get_map() or self.rescanning):
                for key, _ in self._selector.select(self._wait(timeout)):
                    device = key.data
                    try:
                        events = device.read()
                    except OSError:
                        self.remove(device)
                        continue
                    for event in events:
                        self.dispatch(device.path, event)
                self._emit(self.mapper.repeats())
                self._rescan_if_due()
        finally:
            self._running = False

    def _wait(self, timeout: float | None) -> float | None:
        """Selector timeout, capped so a rescan or repeat is never skipped."""
        wait = timeout
        if self.rescanning:
            remaining = max(0.0, self._next_rescan - time.monotonic())
            wait = remaining if wait is None else min(wait, remaining)
        repeat_in = self.mapper.next_repeat_in()
        if repeat_in is not None:
            wait = repeat_in if wait is None else min(wait, repeat_in)
        return wait

    def _rescan_if_due(self) -> None:
        if self.rescanning and time.monotonic() >= self._next_rescan:
            self._rescan()

    def _rescan(self) -> None:
        """Register devices that appeared since the last scan.

        Devices are tracked by path, so one that was removed (and released)
        is opened again when it reappears, and a device that is already open
        is never registered twice.
        """
        if self._reload is not None:
            try:
                self._reload()
            except (OSError, ValueError):
                pass
        if self._discovery is None:
            return
        self._next_rescan = time.monotonic() + (self.rescan_interval or 0.0)
        open_paths = {key.data.path for key in self._selector.get_map().values()}
        try:
            devices = self._discovery(exclude=open_paths)
        except (OSError, RuntimeError):
            # BackendUnavailable (a RuntimeError) or a racing udev node: the
            # next interval tries again instead of taking the service down.
            return
        for device in devices:
            if device.path in open_paths:
                device.close()
                continue
            open_paths.add(device.path)
            self.add(device)

    def close(self) -> None:
        """Release all devices and close the selector."""
        for key in list(self._selector.get_map().values()):
            device = key.data
            try:
                self.release(device.path)
            finally:
                device.close()
        self._selector.close()
