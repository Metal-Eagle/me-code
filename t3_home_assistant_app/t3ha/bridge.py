"""Puts the T3 Code integration in Home Assistant, when the user turns that on, and feeds it.

Home Assistant only finds a new integration when it starts. After that the app announces
itself, and Home Assistant offers the device under Devices & services.
"""

from __future__ import annotations

import asyncio
import filecmp
import hmac
import json
import logging
import secrets
import shutil
import socket
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web

from .background import Jobs
from .ha import HA_PROBLEMS, HomeAssistant
from .settings import Settings, Store

_LOGGER = logging.getLogger(__name__)
DOMAIN = "t3_code"
SOURCE = Path(__file__).resolve().parent.parent / "integration" / DOMAIN
CONFIG = Path("/private/homeassistant")
"""Home Assistant's configuration, see map in config.yaml. Agents in this app can't get into /private."""
PORT = 8099
"""Where Home Assistant finds the app: the web server of web.py."""
NOT_INSTALLED = {"key": "", "announced": "", "installed": False}
ICON, OLD_ICON = "t3:house", "mdi:code-braces"
"""The integration brings the first. The second is in config.yaml, and stays when the user has another."""
PROBLEMS = (*HA_PROBLEMS, OSError, KeyError, TypeError, ValueError)
Command = Callable[[dict[str, Any]], Awaitable[tuple[bool, str]]]
"""Does what the integration asks. Returns whether that worked, and what to say about it."""


def same_files(a: Path, b: Path) -> bool:
    """The same files with the same content. What Python compiled doesn't count."""

    def files(top: Path) -> set[Path]:
        return {p.relative_to(top) for p in top.rglob("*") if p.is_file() and "__pycache__" not in p.parts}

    if not b.is_dir() or files(a) != files(b):
        return False
    return all(filecmp.cmp(a / name, b / name, shallow=False) for name in files(a))


def manifest(folder: Path) -> dict[str, Any]:
    """An integration's manifest.json. Empty when there is none."""
    try:
        found = json.loads((folder / "manifest.json").read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


class Bridge:
    def __init__(
        self,
        ha: HomeAssistant,
        settings: Settings,
        store: Store,
        command: Command,
        config: Path = CONFIG,
        source: Path = SOURCE,
    ) -> None:
        self.ha = ha
        self.settings = settings
        self.status = ""
        """What the user has to do, if anything: restart (Home Assistant), add (the device) or connected.
        Empty when it is off."""
        self.problem = ""
        self.on_change: Callable[[], None] = lambda: None
        """Called when ``status`` is another one."""
        self._command = command
        self._config, self._source = config, source
        self._store = store
        self._saved = store.load_dict(**NOT_INSTALLED)
        """``key``: what Home Assistant signs in with. ``announced``: the id of the announcement."""
        self._sockets: set[web.WebSocketResponse] = set()
        self._state: dict[str, Any] = {"known": False, "running": [], "waiting": [], "last": None}
        self._announced_now = False
        self._icon_seen = False
        self._lock = asyncio.Lock()
        self._closing = False

    @property
    def loaded(self) -> bool:
        """Home Assistant has the integration, so the app must not show the same entities itself."""
        return self.status in ("add", "connected")

    # -------------------------------------------------------------- on, off

    async def apply_settings(self) -> None:
        """Make it as the settings say. Called again and again, so what fails now is done later."""
        async with self._lock:
            before = self.status
            try:
                if self.settings.integration:
                    await self._install()
                elif self._saved["installed"]:
                    await self._remove()
                self.problem = ""
            except PROBLEMS as err:
                before_that, self.problem = self.problem, str(err) or "Home Assistant does not answer."
                if self.problem != before_that:
                    _LOGGER.info("The integration is not ready: %s", self.problem)
            if self.status != before:
                self.on_change()

    @property
    def _target(self) -> Path:
        return self._config / "custom_components" / DOMAIN

    def _ours(self) -> bool:
        mine = manifest(self._source)["documentation"]
        return not self._target.is_symlink() and manifest(self._target).get("documentation") == mine

    def _copy(self) -> bool:
        """Put the files there. Whether anything was changed."""
        target = self._target
        if (target.is_symlink() or target.exists()) and not self._ours():
            raise ValueError(f"There is another integration in custom_components/{DOMAIN}. Remove that first.")
        if same_files(self._source, target):
            return False
        if not self._config.is_dir():
            raise ValueError("The app can't reach Home Assistant's configuration.")
        target.parent.mkdir(exist_ok=True)
        new = target.with_name(f".{DOMAIN}.new")
        shutil.rmtree(new, ignore_errors=True)
        shutil.copytree(self._source, new, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.rmtree(target, ignore_errors=True)
        new.rename(target)
        return True

    async def _install(self) -> None:
        if await asyncio.to_thread(self._copy):
            _LOGGER.info("The T3 Code integration is in Home Assistant's custom_components")
        if not self._saved["installed"] or not self._saved["key"]:
            self._saved.update(installed=True, key=self._saved["key"] or secrets.token_urlsafe(32))
            self._store.save(self._saved)
        if self._sockets and self._icon_seen:
            self.status = "connected"  # All below is done, and Home Assistant did not restart since.
            return
        running = (await self.ha.commands({"type": "manifest/get", "integration": DOMAIN}))[0]
        if not running or running.get("version") != manifest(self._source)["version"]:
            self.status = "restart"
            return
        slug = await self.ha.slug()
        if not self._announced_now:
            config = {"host": socket.gethostname(), "port": PORT, "key": self._saved["key"], "slug": slug}
            self._saved["announced"] = await self.ha.announce(DOMAIN, config)
            self._store.save(self._saved)
            self._announced_now = True
        added = (await self.ha.commands({"type": "config_entries/get", "domain": DOMAIN}))[0]
        self.status = "connected" if self._sockets or added else "add"
        if self._sockets and not self._icon_seen:
            await self._change_icon(slug, OLD_ICON, ICON)
            self._icon_seen = True

    async def _change_icon(self, slug: str, old: str, new: str | None) -> None:
        """Change the icon in the sidebar, unless the user chose one."""
        panels = (await self.ha.commands({"type": "get_panels"}))[0] or {}
        if (panels.get(slug) or {}).get("icon") == old:
            await self.ha.commands({"type": "frontend/update_panel", "url_path": slug, "icon": new})

    async def _remove(self) -> None:
        await self._change_icon(await self.ha.slug(), ICON, None)
        if self._saved["announced"]:
            # Home Assistant then removes the device too.
            await self.ha.withdraw(self._saved["announced"])
        if self._ours():
            await asyncio.to_thread(shutil.rmtree, self._target)
        self._saved = dict(NOT_INSTALLED)
        self._store.save(self._saved)
        self._announced_now = self._icon_seen = False
        self.status = ""
        await self._hang_up()
        _LOGGER.info("The T3 Code integration is removed from Home Assistant")

    async def _hang_up(self) -> None:
        await asyncio.gather(*(one.close() for one in list(self._sockets)), return_exceptions=True)

    async def close(self) -> None:
        """The app stops. Home Assistant connects again within a second, so refuse that."""
        self._closing = True
        await self._hang_up()

    # ----------------------------------------------------------------- feed

    async def show(self, state: dict[str, Any]) -> None:
        if state == self._state:
            return
        self._state = state
        for one in list(self._sockets):
            try:
                await one.send_json({"type": "state", "state": state})
            except (ConnectionError, RuntimeError):
                self._sockets.discard(one)

    async def handle(self, request: web.Request) -> web.StreamResponse:
        """Home Assistant's end of it is integration/t3_code/client.py."""
        key = self._saved["key"]
        given = request.headers.get("Authorization", "").encode()
        if not (self.settings.integration and key and hmac.compare_digest(given, f"Bearer {key}".encode())):
            return web.Response(status=401)
        if self._closing:
            return web.Response(status=503)
        socket_ = web.WebSocketResponse(timeout=2, heartbeat=30, max_msg_size=64 * 1024)
        await socket_.prepare(request)
        self._sockets.add(socket_)
        answers = Jobs()
        try:
            await socket_.send_json({"type": "state", "state": self._state})
            if self.status == "add":
                self.status = "connected"
                self.on_change()
            async for message in socket_:
                if message.type is WSMsgType.TEXT:
                    # Not waited for: a task can take a while, and a second question may come meanwhile.
                    answers.start(self._answer(socket_, message.json()))
        except (ConnectionError, ValueError) as err:
            _LOGGER.info("The connection with Home Assistant ended: %s", err)
        finally:
            self._sockets.discard(socket_)
        return socket_

    async def _answer(self, to: web.WebSocketResponse, asked: dict[str, Any]) -> None:
        try:
            ok, text = await self._command(asked)
        except Exception:
            _LOGGER.exception("Could not do what Home Assistant asked")
            ok, text = False, "Something went wrong in the app."
        try:
            await to.send_json({"type": "result", "id": asked.get("id"), "ok": ok, "text": text})
        except (ConnectionError, RuntimeError):
            _LOGGER.info("Home Assistant did not wait for the answer")
