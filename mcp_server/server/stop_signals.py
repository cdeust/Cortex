"""Serve until the input ends, or until the host sends a signal.

source: ADR-1158"""

from __future__ import annotations

import asyncio
import signal
from collections.abc import Callable, Coroutine
from typing import Any

# What a host sends to stop a server: Claude Code sends both, 0.1 s apart.
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)


async def signal_ends(serve: Callable[[], Coroutine[Any, Any, None]]) -> bool:
    """True when a signal came first; the calls under way in a thread are then over.

    ``serve`` is left as it is, not cancelled: it holds the thread that reads stdin,
    which nothing can stop while the host keeps stdin open. An error of ``serve`` is
    raised. A second signal changes nothing."""
    loop = asyncio.get_running_loop()
    stopped = asyncio.Event()
    for number in STOP_SIGNALS:
        signal.signal(number, lambda *_: loop.call_soon_threadsafe(stopped.set))
    serving = asyncio.ensure_future(serve())
    stopping = asyncio.ensure_future(stopped.wait())
    await asyncio.wait({serving, stopping}, return_when=asyncio.FIRST_COMPLETED)
    if serving.done():
        stopping.cancel()
        await serving
        return False
    await loop.shutdown_default_executor()
    return True
