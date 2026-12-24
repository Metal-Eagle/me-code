"""Home Assistant, through the Supervisor. The app gets its token from there."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

import aiohttp

_LOGGER = logging.getLogger(__name__)
HA_PROBLEMS = (aiohttp.ClientError, TimeoutError)
"""What the calls here raise when Home Assistant refuses, is away or is too slow."""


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
        except HA_PROBLEMS:
            return None

    async def services(self) -> dict[str, list[str]]:
        found = await self._request("GET", "/core/api/services")
        return {domain["domain"]: list(domain["services"]) for domain in found}

    async def language(self) -> str:
        return str((await self._request("GET", "/core/api/config"))["language"])

    async def _socket(self) -> aiohttp.ClientWebSocketResponse:
        """A signed-in websocket. The caller closes it."""
        if not self.available:
            raise aiohttp.ClientError("not running inside Home Assistant")
        async with asyncio.timeout(20):
            socket_ = await self._session.ws_connect(f"{self.url}/core/websocket", max_msg_size=0, heartbeat=30)
            try:
                await socket_.receive_json()
                await socket_.send_json({"type": "auth", "access_token": self._token})
                if (await socket_.receive_json()).get("type") != "auth_ok":
                    raise aiohttp.ClientError("Home Assistant refused the sign-in")
            except BaseException:
                await socket_.close()
                raise
        return socket_

    async def commands(self, *commands: dict[str, Any]) -> list[Any]:
        """What only the websocket can tell. A command that is refused gives None."""
        try:
            async with await self._socket() as socket_, asyncio.timeout(20):
                found = []
                for number, command in enumerate(commands, 1):
                    await socket_.send_json({"id": number, **command})
                    found.append((await socket_.receive_json()).get("result"))
                return found
        except (TypeError, ValueError) as err:
            raise aiohttp.ClientError("Home Assistant closed the connection") from err

    async def events(self, *subscriptions: dict[str, Any]) -> AsyncIterator[tuple[int, dict[str, Any]]]:
        """Which subscription, and its event, until the connection ends. First (-1, {}) when it is listening."""
        async with await self._socket() as socket_:
            for number, subscription in enumerate(subscriptions, 1):
                await socket_.send_json({"id": number, **subscription})
            yield -1, {}
            async for message in socket_:
                if message.type is not aiohttp.WSMsgType.TEXT:
                    continue
                data = message.json()
                if data.get("type") == "event":
                    yield data["id"] - 1, data["event"]
                elif data.get("success") is False:
                    _LOGGER.warning("Home Assistant refused a subscription: %s", data.get("error"))

    async def exposed(self) -> set[str]:
        """The entities the user lets voice assistants use."""
        found = (await self.commands({"type": "homeassistant/expose_entity/list"}))[0]
        return {
            entity for entity, where in (found or {}).get("exposed_entities", {}).items() if where.get("conversation")
        }

    async def areas(self) -> dict[str, str]:
        """Entity -> the name of the area it is in."""
        kinds = ("entity", "device", "area")
        entities, devices, areas = await self.commands(*({"type": f"config/{kind}_registry/list"} for kind in kinds))
        names = {area["area_id"]: area["name"] for area in areas or []}
        of_device = {device["id"]: device.get("area_id") for device in devices or []}
        found = {one["entity_id"]: one.get("area_id") or of_device.get(one.get("device_id")) for one in entities or []}
        return {entity: names[area] for entity, area in found.items() if area in names}

    async def address(self) -> str:
        """The name or IP address of Home Assistant on the user's own network."""
        urls, network = await self.commands({"type": "network/url"}, {"type": "network"})
        if host := urlsplit((urls or {}).get("internal") or "").hostname:
            return host
        for adapter in (network or {}).get("adapters", []):
            if adapter.get("default") and adapter.get("ipv4"):
                return adapter["ipv4"][0]["address"]
        return ""

    async def port(self, inside: int) -> int | None:
        """The port on the network that leads to this one of the app. None: the user turned it off."""
        about = (await self._request("GET", "/addons/self/info"))["data"]
        return (about.get("network") or {}).get(f"{inside}/tcp")

    async def slug(self) -> str:
        """What the app is called in Home Assistant. It is also the address of its page."""
        return str((await self._request("GET", "/addons/self/info"))["data"]["slug"])

    async def announce(self, service: str, config: dict[str, Any]) -> str:
        """Let an integration of Home Assistant find the app. Returns the id of the announcement."""
        return str((await self._request("POST", "/discovery", {"service": service, "config": config}))["data"]["uuid"])

    async def withdraw(self, uuid: str) -> None:
        try:
            await self._request("DELETE", f"/discovery/{uuid}")
        except aiohttp.ClientResponseError as err:
            if err.status not in (400, 404):  # It is gone already.
                raise

    async def show(self, entity: str, state: str, attributes: dict[str, Any]) -> None:
        await self._request("POST", f"/core/api/states/{entity}", {"state": state, "attributes": attributes})

    async def hide(self, entity: str) -> None:
        await self._request("DELETE", f"/core/api/states/{entity}")

    async def fire(self, event: str, data: dict[str, Any]) -> None:
        await self._request("POST", f"/core/api/events/{event}", data)

    async def incubator_devices(self) -> list[dict[str, str]]:
        """Voice Incubator's satellites. They have no entity, so only the device registry knows them."""
        kinds = ("device", "area")
        found = [one or [] for one in await self.commands(*({"type": f"config/{k}_registry/list"} for k in kinds))]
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
        await self.announce("wyoming", {"uri": f"tcp://{socket.gethostname()}:{port}"})
        _LOGGER.info("Home Assistant knows about this voice assistant")
