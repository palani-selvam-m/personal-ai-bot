"""Notices at once that the app is told to stop."""

import signal
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager


@contextmanager
def when_told_to_stop(act: Callable[[], None]) -> Iterator[None]:
    """The web server waits for open connections before it lets the app close anything, and those
    of open pages would never end. So this acts on the signal itself, and then passes it on."""
    if threading.current_thread() is not threading.main_thread():
        yield  # only there can signals be received; tests run elsewhere
        return
    kinds = [getattr(signal, k) for k in ("SIGINT", "SIGTERM", "SIGBREAK") if hasattr(signal, k)]
    before = {kind: signal.getsignal(kind) for kind in kinds}

    def stop(kind, frame) -> None:
        act()
        # Whatever was there before: the web server's own, or none.
        if callable(before[kind]):
            before[kind](kind, frame)
        elif before[kind] == signal.SIG_DFL:
            signal.signal(kind, signal.SIG_DFL)
            signal.raise_signal(kind)

    for kind in kinds:
        signal.signal(kind, stop)
    try:
        yield
    finally:
        for kind in kinds:
            if signal.getsignal(kind) is stop:
                signal.signal(kind, before[kind] or signal.SIG_DFL)
