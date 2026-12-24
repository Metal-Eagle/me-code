"""Home Assistant, through the Supervisor. The app gets its token from there."""

from __future__ import annotations

import asyncio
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

    async def language(self) -> str:
        return str((await self._request("GET", "/core/api/config"))["language"])

    async def incubator_devices(self) -> list[dict[str, str]]:
        """Voice Incubator's satellites. They have no entity, so only the device registry knows them."""
        if not self.available:
            raise aiohttp.ClientError("not running inside Home Assistant")
        async with (
            asyncio.timeout(20),
            self._session.ws_connect(f"{self.url}/core/websocket", max_msg_size=0) as socket_,
        ):
            await socket_.receive_json()
            await socket_.send_json({"type": "auth", "access_token": self._token})
            if (await socket_.receive_json()).get("type") != "auth_ok":
                raise aiohttp.ClientError("Home Assistant refused the sign-in")
            found = []
            for number, kind in enumerate(("device", "area"), 1):
                await socket_.send_json({"id": number, "type": f"config/{kind}_registry/list"})
                found.append((await socket_.receive_json()).get("result") or [])
        areas = {area["area_id"]: area["name"] for area in found[1]}
        return [
            {
                "id": device["id"],
                "name": ": ".join(
                    filter(None, (areas.get(device["area_id"]), device["name_by_user"] or device["name"]))
                ),
            }
            for device in found[0]
            if any(one[0] == "voice_incubator" for one in device["identifiers"]) and not device["disabled_by"]
        ]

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
