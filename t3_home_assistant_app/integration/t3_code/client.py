"""The connection to T3 Home Assistant App. The app tells what changes at once."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)
GRACE = 90
"""Seconds the app may be away, as for its backup, before its entities are unavailable."""
RETRY = (1, 2, 5, 10, 30)


class Away(Exception):
    """The app can't be reached."""


class Refused(Exception):
    """The app did not do it. The text says why."""


class AppClient:
    def __init__(self, session: aiohttp.ClientSession, host: str, port: int, key: str, grace: float = GRACE) -> None:
        self._session = session
        self._url = f"http://{host}:{port}/integration"
        self._key = key
        self._grace = grace
        self._socket: aiohttp.ClientWebSocketResponse | None = None
        self._late: asyncio.TimerHandle | None = None
        self._asked: dict[int, asyncio.Future[str]] = {}
        self._number = 0
        self._listeners: list[Callable[[], None]] = []
        self.ready = asyncio.Event()
        self.state: dict[str, Any] | None = None
        """What the app last told. None: not known."""

    def listen(self, changed: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(changed)
        return lambda: self._listeners.remove(changed)

    def _set(self, state: dict[str, Any] | None) -> None:
        if state != self.state:
            self.state = state
            for changed in list(self._listeners):
                changed()

    async def run(self) -> None:
        """Stay connected."""
        fails = 0
        while True:
            try:
                await self._connect()
                fails = 0
            except (aiohttp.ClientError, TimeoutError, ValueError, TypeError) as err:
                _LOGGER.debug("No connection to the app: %s", err)
            if self._late is None and self.state is not None:
                self._late = asyncio.get_running_loop().call_later(self._grace, self._gone)
            await asyncio.sleep(RETRY[min(fails, len(RETRY) - 1)])
            fails += 1

    def _gone(self) -> None:
        self._late = None
        self._set(None)

    def stop(self) -> None:
        if self._late:
            self._late.cancel()
            self._late = None

    async def _connect(self) -> None:
        async with asyncio.timeout(10):
            socket = await self._session.ws_connect(
                self._url, headers={"Authorization": f"Bearer {self._key}"}, heartbeat=30
            )
        try:
            self._socket = socket
            async for message in socket:
                if message.type is not aiohttp.WSMsgType.TEXT:
                    continue
                data = message.json()
                if data["type"] == "state":
                    self.stop()
                    self._set(data["state"])
                    self.ready.set()
                elif data["type"] == "result" and (asked := self._asked.pop(data["id"], None)) and not asked.done():
                    if data["ok"]:
                        asked.set_result(data["text"])
                    else:
                        asked.set_exception(Refused(data["text"]))
        finally:
            self._socket = None
            for asked in self._asked.values():
                if not asked.done():
                    asked.set_exception(Away())
            self._asked.clear()
            await socket.close()

    async def ask(self, what: str, **more: str) -> str:
        """Have the app do something. Returns what it says about it."""
        if self._socket is None:
            raise Away
        self._number += 1
        number = self._number
        answer = self._asked[number] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(75):
                await self._socket.send_json({"id": number, "type": what, **more})
                return await answer
        except (aiohttp.ClientError, TimeoutError) as err:
            raise Away from err
        finally:
            self._asked.pop(number, None)
