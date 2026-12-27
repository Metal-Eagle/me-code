"""The web server for Home Assistant: the app's own page and its API, T3 Code's page, and the integration.

- ``/`` and ``/settings``: the app's page, with ``/static`` and ``/api`` (JSON, below).
- ``/t3-<stamp>/``: T3 Code's own page, see proxy.py.
- ``/integration``: Home Assistant's end of bridge.py.
- ``/health``: for Docker.
- ``/backup/pause`` and ``/backup/resume``: from backup.py, inside this app only.

Who may connect is checked in ``guard``, before anything else.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from .app import App
from .client import T3_PROBLEMS
from .environments import short
from .ha import HA_PROBLEMS
from .page_data import page_choices, page_state
from .proxy import MOUNT
from .runtime import scrub
from .voice import ALLOWED as HOME_ASSISTANT

_LOGGER = logging.getLogger(__name__)
STATIC = Path(__file__).with_name("static")
INGRESS = {"172.30.32.2"}
"""Home Assistant's ingress, which has already checked who it is."""
CONTENT_POLICY = {
    "default-src": "'none'",
    "script-src": "'self'",
    "style-src": "'self'",
    "img-src": "'self'",
    "connect-src": "'self'",
    "font-src": "'self'",
    "frame-ancestors": "'self'",
    "frame-src": "'self'",
    "base-uri": "'none'",
    "form-action": "'none'",
}
HEADERS = {
    "Content-Security-Policy": "; ".join(f"{name} {value}" for name, value in CONTENT_POLICY.items()),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
FOR_THE_USER = (*T3_PROBLEMS, ValueError)
"""Errors with a text that the page shows."""
FILES = {
    name: hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:8]
    for name in ("common.js", "menu.js", "settings.css", "settings.js", "shell.css", "shell.js", "theme.js")
}
"""In the address of each file, so a browser can keep it until it changes."""
APP: web.AppKey[App] = web.AppKey("app", App)


def make_web(app: App, version: str, allowed: set[str] | None = None) -> web.Application:
    """``allowed``: the addresses that may connect, when that is not Home Assistant."""
    browsers, core = (INGRESS, HOME_ASSISTANT) if allowed is None else (allowed, allowed)
    handlers = Handlers(app, version, browsers, core)
    server = web.Application(middlewares=[handlers.guard], client_max_size=64 * 1024)
    server[APP] = app
    server.add_routes(
        [
            web.get("/", handlers.shell_page),
            web.get("/settings", handlers.settings_page),
            web.get("/health", handlers.health),
            web.post("/backup/{what:pause|resume}", handlers.backup),
            web.get("/api/state", handlers.state),
            web.get("/api/choices", handlers.choices),
            web.post("/api/link", handlers.link),
            web.post("/api/machine", handlers.machine),
            web.post("/api/unlink", handlers.unlink),
            web.post("/api/settings", handlers.settings),
            web.post("/api/check", handlers.check),
            web.post("/api/update", handlers.update),
            web.post("/api/restart", handlers.restart),
            web.post("/api/agent", handlers.agent),
            web.post("/api/ask", handlers.ask),
            web.route("*", MOUNT + "/{path:.*}", app.proxy.handle),
            web.static("/static/", STATIC),
        ]
    )
    return server


def read_page(name: str) -> str:
    """A page from ``static``, with the stamps of FILES in it."""
    text = (STATIC / name).read_text()
    return re.sub(r"static/([\w.]+)", lambda found: f"{found[0]}?v={FILES[found[1]]}", text)


async def read_body(request: web.Request) -> dict[str, Any]:
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("Expected an object.")
    return data


class Handlers:
    def __init__(self, app: App, version: str, browsers: set[str], core: set[str]) -> None:
        self.app = app
        self.version = version
        self._browsers = browsers
        self._core = core
        """Home Assistant itself, not a browser."""
        self._pages = {name: read_page(name) for name in ("index.html", "settings.html")}

    @web.middleware
    async def guard(self, request: web.Request, handler: Any) -> web.StreamResponse:
        """Refuse who may not be here, and give every answer of the app's own page its headers."""
        if request.path == "/health":
            return await handler(request)
        if request.path.startswith("/backup/"):
            return await handler(request) if request.remote == "127.0.0.1" else web.Response(status=403)
        if request.path == "/integration":
            # It has its own key as well.
            return await self.app.bridge.handle(request) if request.remote in self._core else web.Response(status=403)
        if request.remote not in self._browsers:
            raise web.HTTPForbidden(text="Open this page from Home Assistant.")
        if request.path.startswith(f"{MOUNT}/"):
            return await self.app.proxy.handle(request)
        if request.method == "POST" and request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType(text="JSON only")
        try:
            answer = await handler(request)
        except FOR_THE_USER as err:
            answer = web.json_response({"error": scrub(str(err))}, status=400)
        answer.headers.update(HEADERS)
        name = request.path.removeprefix("/static/")
        if answer.status == 200 and name in FILES and request.query.get("v") == FILES[name]:
            answer.headers["Cache-Control"] = "private, max-age=31536000, immutable"
        return answer

    async def health(self, _: web.Request) -> web.Response:
        return web.Response(text="ok")

    async def backup(self, request: web.Request) -> web.Response:
        if request.match_info["what"] == "pause":
            await self.app.runtime.pause()
        else:
            self.app.runtime.resume()
        return web.Response(text="ok")

    # ---------------------------------------------------------------- pages

    def _page(self, name: str) -> web.Response:
        """The page, with what it would ask for first already in it."""
        now = html.escape(json.dumps(page_state(self.app, self.version)))
        text = self._pages[name].replace("<body>", f'<body data-state="{now}">', 1)
        return web.Response(text=text, content_type="text/html")

    async def shell_page(self, _: web.Request) -> web.Response:
        return self._page("index.html")

    async def settings_page(self, _: web.Request) -> web.Response:
        return self._page("settings.html")

    # ------------------------------------------------------------------ api

    async def state(self, _: web.Request) -> web.Response:
        return web.json_response(page_state(self.app, self.version))

    async def choices(self, _: web.Request) -> web.Response:
        return web.json_response(await page_choices(self.app))

    async def link(self, request: web.Request) -> web.Response:
        data = await read_body(request)
        address, code, access = (str(data.get(name, "")) for name in ("address", "code", "access"))
        await self.app.connect(address, code, access, data.get("show") is True)
        return web.json_response({})

    async def machine(self, request: web.Request) -> web.Response:
        wanted = str((await read_body(request)).get("id", ""))
        machines = [link["environmentId"] for link in self.app.links]
        await self.app.choose(next((machine for machine in machines if short(machine) == wanted), ""))
        return web.json_response({})

    async def unlink(self, _: web.Request) -> web.Response:
        await self.app.disconnect()
        return web.json_response({})

    async def settings(self, request: web.Request) -> web.Response:
        data = await read_body(request)
        if "machine" in data:
            raise ValueError("Link a machine to change it.")
        self.app.change_settings(data)
        return web.json_response({})

    async def check(self, _: web.Request) -> web.Response:
        await self.app.check()
        return web.json_response({})

    async def update(self, _: web.Request) -> web.Response:
        await self.app.update()
        return web.json_response({})

    async def agent(self, request: web.Request) -> web.Response:
        """Install or remove a coding agent. The state then tells how that goes."""
        data = await read_body(request)
        self.app.agents.begin(str(data.get("id", "")), str(data.get("do", "")))
        return web.json_response({})

    async def restart(self, _: web.Request) -> web.Response:
        """Restart Home Assistant."""
        try:
            await self.app.ha.act("homeassistant.restart", {})
        except aiohttp.ClientResponseError as err:
            raise ValueError(
                "Home Assistant did not restart. Look at its logs: its configuration may be wrong."
            ) from err
        except HA_PROBLEMS:
            _LOGGER.info("Home Assistant went away, as it should when it restarts")
        return web.json_response({})

    async def ask(self, request: web.Request) -> web.Response:
        """Try on the page what would be said."""
        data = await read_body(request)
        conversation = str(data.get("conversation", ""))
        if not re.fullmatch(r"[\w-]{8,64}", conversation):
            raise ValueError("No conversation.")
        text = str(data.get("text", ""))[:4000]
        reply = await self.app.tasks.handle(text, f"page-{conversation}", language=data.get("language"))
        return web.json_response({"text": reply.text})
