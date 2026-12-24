"""Home Assistant, through the Supervisor. The app gets its token from there."""

from __future__ import annotations

import logging
import os
import socket
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)


class HomeAssistant:
    def __init__(
        self, session: aiohttp.ClientSession, url: str = "http://supervisor", token: str | None = None
    ) -> None:
        self.url = url
        self._session = session
        self._token = token if token is not None else os.environ.get("SUPERVISOR_TOKEN", "")

    @property
    def available(self) -> bool:
        return bool(self._token)

    async def _request(self, method: str, path: str, data: Any = None, timeout: float = 30) -> Any:
        if not self.available:
            raise aiohttp.ClientError("not running inside Home Assistant")
        async with self._session.request(
            method,
            f"{self.url}{path}",
            json=data,
            headers={"Authorization": f"Bearer {self._token}"},
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as answer:
            answer.raise_for_status()
            return await answer.json(content_type=None)

    async def states(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/core/api/states")

    async def state(self, entity: str) -> str | None:
        try:
            return (await self._request("GET", f"/core/api/states/{entity}")).get("state")
        except (aiohttp.ClientError, TimeoutError):
            return None

    async def services(self) -> dict[str, list[str]]:
        found = await self._request("GET", "/core/api/services")
        return {domain["domain"]: list(domain["services"]) for domain in found}

    async def act(self, action: str, data: dict[str, Any], answer: bool = False, timeout: float = 60) -> Any:
        """Run an action. With ``answer``, return what it says back."""
        domain, _, name = action.partition(".")
        query = "?return_response" if answer else ""
        result = await self._request("POST", f"/core/api/services/{domain}/{name}{query}", data, timeout)
        return result.get("service_response", {}) if answer else None

    async def announce_app(self, port: int) -> None:
        """Tell Home Assistant there is a voice assistant here."""
        await self._request(
            "POST", "/discovery", {"service": "wyoming", "config": {"uri": f"tcp://{socket.gethostname()}:{port}"}}
        )
        _LOGGER.info("Home Assistant knows about this voice assistant")
