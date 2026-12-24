"""The setup page in Home Assistant's sidebar (ingress)."""

from __future__ import annotations

import asyncio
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
from .client import ToolProblem
from .environments import short
from .proxy import MOUNT
from .runtime import RuntimeProblem, scrub
from .voice import ALLOWED as CORE

_LOGGER = logging.getLogger(__name__)
STATIC = Path(__file__).with_name("static")
INGRESS = {"172.30.32.2"}
"""Home Assistant's ingress, which has already checked who it is."""
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; font-src 'self'; frame-ancestors 'self'; frame-src 'self'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
PROBLEMS = (ToolProblem, RuntimeProblem, ValueError)
FILES = {
    name: hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:8]
    for name in ("menu.js", "settings.css", "settings.js", "shell.css", "shell.js", "theme.js")
}
"""In the address of each file, so a browser can keep it until it changes."""
APP: web.AppKey[App] = web.AppKey("app", App)


def read_page(name: str) -> str:
    text = (STATIC / name).read_text()
    return re.sub(r"static/([\w.]+)", lambda found: f"{found[0]}?v={FILES[found[1]]}", text)


def make_web(app: App, version: str, allowed: set[str] | None = None) -> web.Application:
    may = INGRESS if allowed is None else allowed
    core = CORE if allowed is None else allowed

    @web.middleware
    async def guard(request: web.Request, handler: Any) -> web.StreamResponse:
        if request.path == "/health":
            return await handler(request)
        if request.path == "/integration":
            # Home Assistant itself, not a browser. It has its own key as well.
            return await app.bridge.handle(request) if request.remote in core else web.Response(status=403)
        if request.remote not in may:
            raise web.HTTPForbidden(text="Open this page from Home Assistant.")
        if request.path.startswith(f"{MOUNT}/"):
            return await app.proxy.handle(request)
        if request.method == "POST" and request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType(text="JSON only")
        try:
            answer = await handler(request)
        except PROBLEMS as err:
            answer = web.json_response({"error": scrub(str(err))}, status=400)
        answer.headers.update(HEADERS)
        name = request.path.removeprefix("/static/")
        if answer.status == 200 and name in FILES and request.query.get("v") == FILES[name]:
            answer.headers["Cache-Control"] = "private, max-age=31536000, immutable"
        return answer

    async def health(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    pages = {name: read_page(name) for name in ("index.html", "settings.html")}

    def with_state(name: str) -> web.Response:
        """The page, with what it would ask for first already in it."""
        now = html.escape(json.dumps(state_now()))
        return web.Response(
            text=pages[name].replace("<body>", f'<body data-state="{now}">', 1), content_type="text/html"
        )

    async def page(_: web.Request) -> web.Response:
        return with_state("index.html")

    async def settings_page(_: web.Request) -> web.Response:
        return with_state("settings.html")

    async def state(_: web.Request) -> web.Response:
        return web.json_response(state_now())

    def state_now() -> dict[str, Any]:
        link = app.link and {k: app.link.get(k) for k in ("label", "status", "access", "expiresAt")}
        return {
            "version": version,
            "state": app.state,
            "problem": app.problem,
            "t3": app.runtime.version,
            "newest": app.newest,
            "ahead": app.ahead,
            "page": f"{MOUNT[1:]}/",
            "questions": app.asker.problem,
            "home": app.home.problem,
            "integration": {"status": app.bridge.status, "problem": app.bridge.problem},
            "links": [{"id": short(one["environmentId"]), "name": one.get("label", "")} for one in app.links],
            "machine": short(app.settings.machine),
            "shown": sorted(short(one) for one in app.environments.known),
            "linked": bool(app.settings.machine),
            "link": link,
            "settings": {k: v for k, v in vars(app.settings).items() if k != "machine"},
            "tasks": [
                {"title": t.title, "status": t.status, "changed": t.changed}
                for t in sorted(app.tasks.tasks, key=lambda t: -t.changed)[:10]
            ],
        }

    async def of_machine() -> dict[str, Any]:
        if not app.settings.machine:
            return {}
        found: dict[str, Any] = {}

        async def projects() -> None:
            known = await app.tasks.projects()
            found["projects"] = sorted(
                ({"id": k, "name": v} for k, v in known.items()), key=lambda p: p["name"].lower()
            )

        async def providers() -> None:
            found["providers"] = await app.tasks.models()

        for err in await asyncio.gather(projects(), providers(), return_exceptions=True):
            if isinstance(err, PROBLEMS):
                found["error"] = scrub(str(err))
            elif err is not None:
                raise err
        return found

    async def of_home() -> dict[str, Any]:
        async def satellites() -> list[dict[str, str]]:
            try:
                return await app.ha.incubator_devices()
            except (aiohttp.ClientError, TimeoutError, KeyError, TypeError, ValueError):
                return []

        try:
            states, services, incubator = await asyncio.gather(app.ha.states(), app.ha.services(), satellites())
        except (aiohttp.ClientError, TimeoutError):
            return {}
        groups = {"media_player": [], "tts": [], "presence": [], "assist_satellite": incubator}
        for one in states:
            entity = one["entity_id"]
            domain = entity.split(".")[0]
            attributes = one.get("attributes", {})
            name = str(attributes.get("friendly_name") or entity)
            if domain in ("person", "group") or (
                domain == "binary_sensor" and attributes.get("device_class") in ("occupancy", "motion", "presence")
            ):
                domain = "presence"
            if domain in groups:
                groups[domain].append({"id": entity, "name": name})
        entities = {k: sorted(v, key=lambda e: e["name"].lower()) for k, v in groups.items()}
        skip = {"send_message", "persistent_notification"}
        notify = [f"notify.{name}" for name in sorted(services.get("notify", [])) if name not in skip]
        return {"entities": entities, "notify": notify}

    async def choices(_: web.Request) -> web.Response:
        machine, home = await asyncio.gather(of_machine(), of_home())
        nothing: dict[str, Any] = {"projects": [], "providers": [], "entities": {}, "notify": []}
        return web.json_response({**nothing, **machine, **home})

    async def body(request: web.Request) -> dict[str, Any]:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("Expected an object.")
        return data

    async def link(request: web.Request) -> web.Response:
        data = await body(request)
        address, code, access = (str(data.get(name, "")) for name in ("address", "code", "access"))
        await app.connect(address, code, access, data.get("show") is True)
        return web.json_response({})

    async def machine(request: web.Request) -> web.Response:
        wanted = str((await body(request)).get("id", ""))
        await app.choose(next((m for one in app.links if short(m := one["environmentId"]) == wanted), ""))
        return web.json_response({})

    async def unlink(_: web.Request) -> web.Response:
        await app.disconnect()
        return web.json_response({})

    async def settings(request: web.Request) -> web.Response:
        data = await body(request)
        if "machine" in data:
            raise ValueError("Link a machine to change it.")
        channel = app.settings.channel
        app.settings.change(data)
        app.save()
        app.changed(data)
        if app.settings.channel != channel:
            app.newest = ""
        return web.json_response({})

    async def update(_: web.Request) -> web.Response:
        await app.update()
        return web.json_response({})

    async def restart(_: web.Request) -> web.Response:
        try:
            await app.ha.act("homeassistant.restart", {})
        except aiohttp.ClientResponseError as err:
            raise ValueError(
                "Home Assistant did not restart. Look at its logs: its configuration may be wrong."
            ) from err
        except (aiohttp.ClientError, TimeoutError):
            _LOGGER.info("Home Assistant went away, as it should when it restarts")
        return web.json_response({})

    async def ask(request: web.Request) -> web.Response:
        data = await body(request)
        conversation = str(data.get("conversation", ""))
        if not re.fullmatch(r"[\w-]{8,64}", conversation):
            raise ValueError("No conversation.")
        reply = await app.tasks.handle(
            str(data.get("text", ""))[:4000], f"page-{conversation}", language=data.get("language")
        )
        return web.json_response({"text": reply.text})

    made = web.Application(middlewares=[guard], client_max_size=64 * 1024)
    made[APP] = app
    made.router.add_get("/", page)
    made.router.add_get("/settings", settings_page)
    made.router.add_get("/health", health)
    made.router.add_get("/api/state", state)
    made.router.add_get("/api/choices", choices)
    for name, handler in (
        ("link", link),
        ("machine", machine),
        ("unlink", unlink),
        ("settings", settings),
        ("update", update),
        ("restart", restart),
        ("ask", ask),
    ):
        made.router.add_post(f"/api/{name}", handler)
    made.router.add_route("*", MOUNT + "/{path:.*}", app.proxy.handle)
    made.router.add_static("/static/", STATIC)
    return made
