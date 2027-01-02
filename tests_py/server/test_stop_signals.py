"""The server stops on a signal without waiting for the reader of its input.

source: ADR-1158"""

from __future__ import annotations

import asyncio
import signal
import threading

import pytest

from mcp_server.server.stop_signals import signal_ends


@pytest.fixture(autouse=True)
def _handlers():
    """pytest has its own SIGINT."""
    kept = {n: signal.getsignal(n) for n in (signal.SIGINT, signal.SIGTERM)}
    yield
    for number, handler in kept.items():
        signal.signal(number, handler)


async def _forever(cancelled: list[bool]) -> None:
    try:
        await asyncio.Event().wait()
    finally:
        cancelled.append(True)


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_a_signal_ends_the_wait_and_leaves_the_server_as_it_is(number):
    async def scene() -> tuple[bool, list[bool]]:
        cancelled: list[bool] = []
        asyncio.get_running_loop().call_soon(signal.raise_signal, number)
        ended = await asyncio.wait_for(signal_ends(lambda: _forever(cancelled)), 10)
        return ended, list(cancelled)

    assert asyncio.run(scene()) == (True, [])


def test_a_call_under_way_is_waited_for_whatever_comes_after():
    """Claude Code sends SIGTERM 0.1 s after SIGINT."""
    done: list[str] = []
    began, may_end = threading.Event(), threading.Event()

    def write() -> None:
        began.set()
        may_end.wait(10)
        done.append("written")

    async def serve() -> None:
        loop = asyncio.get_running_loop()
        writing = asyncio.ensure_future(asyncio.to_thread(write))
        while not began.is_set():
            await asyncio.sleep(0.001)
        signal.raise_signal(signal.SIGINT)
        loop.call_later(0.05, signal.raise_signal, signal.SIGTERM)
        loop.call_later(0.1, may_end.set)
        await writing
        await asyncio.Event().wait()

    async def scene() -> tuple[bool, list[str]]:
        ended = await asyncio.wait_for(signal_ends(serve), 10)
        return ended, list(done)

    assert asyncio.run(scene()) == (True, ["written"])


def test_the_end_of_the_input_is_no_signal_and_leaves_no_task():
    async def scene() -> tuple[bool, int]:
        ended = await signal_ends(lambda: asyncio.sleep(0))
        await asyncio.sleep(0)
        return ended, len(asyncio.all_tasks())

    assert asyncio.run(scene()) == (False, 1)


def test_an_error_of_the_server_is_raised():
    async def breaks() -> None:
        raise OSError("the output is gone")

    with pytest.raises(OSError, match="the output is gone"):
        asyncio.run(signal_ends(breaks))
