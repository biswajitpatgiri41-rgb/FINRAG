import asyncio
import signal
from collections.abc import Callable
from types import FrameType

import finrag_worker.main as worker_main
import pytest


def test_sigterm_requests_graceful_worker_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    handlers: dict[int, Callable[[int, FrameType | None], None]] = {}
    shutdown_observed = False

    monkeypatch.setattr(worker_main, "configure_logging", lambda: None)
    monkeypatch.setattr(worker_main, "configure_telemetry", lambda **_: None)

    def install_handler(
        signal_number: int,
        handler: Callable[[int, FrameType | None], None] | int | None,
    ) -> object:
        if signal_number == signal.SIGTERM and callable(handler):
            handlers[signal_number] = handler
        return signal.SIG_DFL

    monkeypatch.setattr(worker_main.signal, "signal", install_handler)

    async def stop_worker(stop_event: asyncio.Event | None = None) -> None:
        assert stop_event is not None
        handler = handlers[signal.SIGTERM]
        handler(signal.SIGTERM, None)
        await stop_event.wait()
        nonlocal shutdown_observed
        shutdown_observed = stop_event.is_set()

    monkeypatch.setattr(worker_main, "run_worker", stop_worker)

    worker_main.main()

    assert shutdown_observed
