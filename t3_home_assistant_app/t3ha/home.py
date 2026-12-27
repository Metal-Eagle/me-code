"""Lets agents on the user's machine control the home, when the user turns that on.

A small MCP server of the app itself, with its own sign-in. It never gives away Home
Assistant's, and reaches only the entities the user exposes to voice assistants.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import re
import secrets
import time
from collections.abc import Callable
from typing import Any

from aiohttp import web

from .client import T3_PROBLEMS, Client, ToolProblem
from .ha import HA_PROBLEMS, HomeAssistant
from .settings import Settings, Store

_LOGGER = logging.getLogger(__name__)
NAME = "t3-home-assistant-app"
"""What it is called in T3 Code on the machine."""
PORT = 10401
VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
"""Of MCP, the newest first."""
LOOK_AGAIN = 600
"""Seconds until it looks again whether its own address changed."""
MOST = 100
"""Entities in one call."""
SWITCH = {"turn_on", "turn_off", "toggle"}
ONLY = {
    "homeassistant": SWITCH,
    "automation": SWITCH | {"trigger"},
    "camera": {"turn_on", "turn_off"},
    "scene": {"turn_on"},
    "script": SWITCH,
}
"""Actions of these can reach further than the entity they are given."""
TARGETS = {"entity_id", "device_id", "area_id", "floor_id", "label_id"}

ENTITIES = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MOST}
TOOLS = [
    {
        "name": "home_find",
        "description": "Find entities in the user's home, with their state and area. Use this before home_act.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "search": {"type": "string", "description": "Words that are all in the name, id or area."},
                "domain": {"type": "string", "description": "For example light, cover, climate or script."},
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "home_state",
        "description": "The state and all attributes of entities.",
        "inputSchema": {"type": "object", "properties": {"entities": ENTITIES}, "required": ["entities"]},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "home_act",
        "description": "Run a Home Assistant action on entities in the user's real home. Only do what the user asked for.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "For example light.turn_on or climate.set_temperature."},
                "entities": ENTITIES,
                "data": {"type": "object", "description": 'More fields, such as {"brightness_pct": 40}.'},
            },
            "required": ["action", "entities"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
]


def strings(data: Any) -> list[str]:
    """Every text in it, however deep."""
    if isinstance(data, dict):
        return [text for pair in data.items() for one in pair for text in strings(one)]
    if isinstance(data, list):
        return [text for one in data for text in strings(one)]
    return [data] if isinstance(data, str) else []


class Refused(Exception):
    """The agent asked for something it may not or can't do. The text is for the agent."""


class Home:
    def __init__(
        self,
        ha: HomeAssistant,
        settings: Settings,
        store: Store,
        machine: Callable[[str], Client | None],
        port: int = PORT,
        host: str = "0.0.0.0",  # noqa: S104 agents on another machine must reach it
    ) -> None:
        self.ha = ha
        self.settings = settings
        self.machine = machine
        """The app's sign-in at a machine, by its id."""
        self.problem = ""
        self._store = store
        self._saved = store.load_dict(token="", machine="", leave=[])
        """``token``: what agents sign in with. ``machine``: where they are. ``leave``: machines that still have to be
        told it is over."""
        self._host, self._port = host, port
        self._runner: web.AppRunner | None = None
        self._checked = ""
        """The address that was registered, or seen to be, since the app started."""
        self._looked_at, self._looked_for = 0.0, ""
        """When, and with which ``control_address``, the address was last looked up."""
        self._lock = asyncio.Lock()
        self._areas: tuple[float, dict[str, str]] = (0.0, {})

    async def close(self) -> None:
        if self._runner:
            await self._runner.cleanup()
            self._runner = None

    # -------------------------------------------------------------- on, off

    async def apply_settings(self) -> None:
        """Make it as the settings say. Called again and again, so what fails now is done later."""
        async with self._lock:
            wanted = self.settings.machine if self.settings.control else ""
            if self._saved["machine"] != wanted:
                if self._saved["machine"]:
                    self._saved["leave"].append(self._saved["machine"])
                if wanted in self._saved["leave"]:
                    self._saved["leave"].remove(wanted)
                self._saved.update(machine=wanted, token=secrets.token_urlsafe(32) if wanted else "")
                self._checked = ""
                self._store.save(self._saved)
            await self._leave()
            if not wanted:
                self.problem = ""
                await self.close()
                return
            try:
                await self._serve()
                await self._register(wanted)
                self.problem = ""
            except (*T3_PROBLEMS, *HA_PROBLEMS, OSError) as err:
                before, self.problem = self.problem, str(err) or "Home Assistant does not answer."
                if self.problem != before:
                    _LOGGER.info("Agents can't control the home yet: %s", self.problem)

    async def _leave(self) -> None:
        for machine in list(self._saved["leave"]):
            client = self.machine(machine)
            try:
                if client is not None:
                    await client.call("t3_mcp_server_update", {"name": NAME, "server": None}, timeout=10)
            except T3_PROBLEMS as err:
                # The sign-in it had is worthless already.
                _LOGGER.info("Could not remove the home from a machine yet: %s", err)
                continue
            self._saved["leave"].remove(machine)
            self._store.save(self._saved)

    async def _serve(self) -> None:
        if self._runner:
            return
        server = web.Application(client_max_size=256 * 1024)
        server.router.add_route("*", "/mcp", self.handle)
        runner = web.AppRunner(server, shutdown_timeout=2)
        await runner.setup()
        try:
            await web.TCPSite(runner, self._host, self._port).start()
        except OSError:
            await runner.cleanup()
            raise
        self._runner = runner

    async def _register(self, machine: str) -> None:
        now, wanted = time.monotonic(), self.settings.control_address
        if self._checked and self._looked_for == wanted and now - self._looked_at < LOOK_AGAIN:
            return
        port = await self.ha.port(self._port)
        if port is None:
            raise ToolProblem("Its port is off. Turn it on in this app's configuration, under Network.")
        host = self.settings.control_address or await self.ha.address()
        if not host:
            raise ToolProblem("Fill in Home Assistant's address.")
        url = f"http://{f'[{host}]' if ':' in host else host}:{port}/mcp"
        self._looked_at, self._looked_for = now, wanted
        if url == self._checked:
            return
        client = self.machine(machine)
        if client is None:
            raise ToolProblem("Connect your machine again with “Show projects and threads” on.")
        server = {"url": url, "headers": {"Authorization": f"Bearer {self._saved['token']}"}}
        await client.call("t3_mcp_server_update", {"name": NAME, "server": server})
        self._checked = url
        _LOGGER.info("Agents on the machine can control the home, at %s", url)

    # --------------------------------------------------------------- server

    async def handle(self, request: web.Request) -> web.Response:
        token = self._saved["token"]
        given = request.headers.get("Authorization", "").encode()
        if not (self.settings.control and token and hmac.compare_digest(given, f"Bearer {token}".encode())):
            return web.Response(status=401)
        if request.method != "POST":
            return web.Response(status=405)
        try:
            message = await request.json()
            method, number = message["method"], message.get("id")
            if number is None:
                return web.Response(status=202)  # A notification: nothing to answer.
            result = await self._answer(method, message.get("params") or {})
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "Not a valid request."}, status=400)
        if result is None:
            error = {"code": -32601, "message": "Unknown method"}
            return web.json_response({"jsonrpc": "2.0", "id": number, "error": error})
        return web.json_response({"jsonrpc": "2.0", "id": number, "result": result})

    async def _answer(self, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
        """The result of one of MCP's methods. None: there is no such method here."""
        if method == "initialize":
            asked = params.get("protocolVersion")
            return {
                "protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "Home Assistant", "version": "1"},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            return await self._call(params["name"], params.get("arguments") or {})
        return None

    async def _call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            if tool == "home_find":
                found = await self.find(str(arguments.get("search") or ""), str(arguments.get("domain") or ""))
            elif tool == "home_state":
                found = await self.state(arguments.get("entities"))
            elif tool == "home_act":
                found = await self.act(arguments.get("action"), arguments.get("entities"), arguments.get("data"))
            else:
                raise Refused(f"There is no tool {tool}.")
        except (Refused, *HA_PROBLEMS) as err:
            text = str(err) if isinstance(err, Refused) else f"Home Assistant did not do it: {err or 'too slow'}"
            return {"content": [{"type": "text", "text": text}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(found, ensure_ascii=False)}]}

    # ---------------------------------------------------------------- tools

    async def find(self, search: str, domain: str) -> dict[str, Any]:
        exposed = await self.ha.exposed()
        areas = await self._areas_by_entity()
        words = search.lower().split()
        found = []
        for one in await self.ha.states():
            entity = one["entity_id"]
            if entity not in exposed or (domain and entity.split(".")[0] != domain):
                continue
            name, area = str(one.get("attributes", {}).get("friendly_name") or entity), areas.get(entity, "")
            if all(word in f"{entity} {name} {area}".lower() for word in words):
                found.append({"entity": entity, "name": name, "area": area, "state": one.get("state")})
        answer: dict[str, Any] = {"entities": found[:MOST]}
        if len(found) > MOST:
            answer["note"] = f"{len(found) - MOST} more. Search for something narrower."
        elif not found:
            answer["note"] = "Nothing found. Only entities the user exposes to voice assistants are here."
        return answer

    async def _areas_by_entity(self) -> dict[str, str]:
        at, known = self._areas
        if time.time() - at > 300:
            known = await self.ha.areas()
            self._areas = (time.time(), known)
        return known

    async def state(self, entities: Any) -> list[dict[str, Any]]:
        wanted = await self._allowed(entities)
        keep = ("entity_id", "state", "attributes", "last_changed")
        return [{k: one.get(k) for k in keep} for one in await self.ha.states() if one["entity_id"] in wanted]

    async def _allowed(self, entities: Any) -> list[str]:
        """The entities an agent named, when it may use all of them."""
        if not isinstance(entities, list) or not entities or not all(isinstance(one, str) for one in entities):
            raise Refused("Give a list of entity ids.")
        exposed = await self.ha.exposed()
        if hidden := [one for one in entities if one not in exposed]:
            raise Refused(f"Not found, or not exposed to voice assistants by the user: {', '.join(hidden[:10])}")
        return entities

    async def act(self, action: Any, entities: Any, data: Any = None) -> list[dict[str, Any]]:
        """Run an action on these entities only. Returns their states after it."""
        if not isinstance(action, str) or not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", action):
            raise Refused("An action looks like light.turn_on.")
        if not isinstance(data, dict | None):
            raise Refused("data must be an object.")
        data = data or {}
        entities = await self._allowed(entities)
        domain, name = action.split(".")
        if name not in ONLY.get(domain, {name}):
            raise Refused(f"{action} is not possible here. You can use {', '.join(sorted(ONLY[domain]))}.")
        if domain != "homeassistant" and any(one.split(".")[0] != domain for one in entities):
            raise Refused(f"{action} only works on {domain} entities.")
        if TARGETS & set(data):
            raise Refused("Name what it is for in entities, not in data.")
        await self._check_data(data)
        _LOGGER.info("An agent runs %s on %s", action, ", ".join(entities))
        await self.ha.act(action, {**data, "entity_id": entities})
        await asyncio.sleep(1)
        return [
            {"entity": one["entity_id"], "state": one.get("state")}
            for one in await self.ha.states()
            if one["entity_id"] in entities
        ]

    async def _check_data(self, data: dict[str, Any]) -> None:
        """Some actions take more entities in their fields, such as media_player.join. Those must be exposed too."""
        named = {name for text in strings(data) for name in re.findall(r"[a-z0-9_]+\.[a-z0-9_]+", text.lower())}
        if not named:
            return
        known = {one["entity_id"] for one in await self.ha.states()}
        if hidden := (named & known) - await self.ha.exposed():
            raise Refused(f"Not exposed to voice assistants by the user: {', '.join(sorted(hidden))}")
