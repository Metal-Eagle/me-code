"""Small helpers for work that goes on in the background."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any


async def cancel(*jobs: asyncio.Task[Any] | None) -> None:
    """Stop these and wait until they have stopped. None is skipped."""
    running = [job for job in jobs if job is not None]
    for job in running:
        job.cancel()
    await asyncio.gather(*running, return_exceptions=True)


async def wait_for_wake(wake: asyncio.Event, seconds: float) -> None:
    """Sleep, but no longer than until ``wake`` is set."""
    try:
        async with asyncio.timeout(seconds):
            await wake.wait()
    except TimeoutError:
        pass
    wake.clear()


class Jobs:
    """Work nobody waits for. asyncio itself keeps no hold on such tasks, so they could vanish halfway."""

    def __init__(self) -> None:
        self._running: set[asyncio.Task[Any]] = set()

    def start(self, work: Coroutine[Any, Any, Any]) -> None:
        job = asyncio.create_task(work)
        self._running.add(job)
        job.add_done_callback(self._running.discard)

    async def cancel(self) -> None:
        await cancel(*self._running)
