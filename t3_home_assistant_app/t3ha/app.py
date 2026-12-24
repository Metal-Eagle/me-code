"""Puts the parts together: T3 Code, the link to a machine, and the tasks."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import aiohttp

from .client import Client, ToolProblem
from .ha import HomeAssistant
from .news import News
from .runtime import CHANNELS, Runtime, RuntimeProblem, older, scrub
from .settings import ACCESS, Settings, Store, load_settings
from .tasks import Tasks

_LOGGER = logging.getLogger(__name__)

CHECK_EVERY = 15
UPDATE_EVERY = 12 * 3600
LINK_USE_EVERY = 24 * 3600
"""A link ends after 30 days without use, so use it every day."""


class App:
    def __init__(
        self, data: Path, session: aiohttp.ClientSession, t3_port: int = 3773, ha: HomeAssistant | None = None
    ):
        self.store = Store(data / "settings.json")
        self.settings: Settings = load_settings(self.store)
        self.runtime = Runtime(data, session, t3_port)
        self.client = Client(self.runtime, session)
        self.ha = ha or HomeAssistant(session)
        self.tasks = Tasks(self.client, self.settings, News(self.ha, self.settings), Store(data / "tasks.json"))
        self.state = "starting"
        """starting, updating, running or problem."""
        self.problem = ""
        self.newest = ""
        self.link: dict[str, Any] | None = None
        self._bad = ""
        """A version that did not start here. It is not tried again by itself."""
        self._busy = asyncio.Lock()
        """Held while the server is started, updated or linked."""
        self._keeper: asyncio.Task[None] | None = None
        self._resumed = False

    def save(self) -> None:
        self.store.save(vars(self.settings))

    # --------------------------------------------------------------- server

    def start(self) -> None:
        self._keeper = asyncio.create_task(self._keep())

    async def close(self) -> None:
        if self._keeper:
            self._keeper.cancel()
            await asyncio.gather(self._keeper, return_exceptions=True)
        try:
            await self.tasks.close()
        finally:
            await self.runtime.stop()

    async def _keep(self) -> None:
        """Keep T3 Code running, up to date and linked."""
        loop = asyncio.get_running_loop()
        fails = 0
        next_update = next_link = 0.0
        while True:
            try:
                if not self.runtime.running:
                    await self._start()
                    next_link = 0.0
                if loop.time() >= next_update and (self.settings.auto_update or not self.newest):
                    if await self._update_if_idle():
                        next_update = loop.time() + UPDATE_EVERY
                if loop.time() >= next_link:
                    await self.look_at_link()
                    linked = self.link is not None and self.link["status"] == "reachable"
                    next_link = loop.time() + (LINK_USE_EVERY if linked else 60)
                fails = 0
            except (RuntimeProblem, ToolProblem) as err:
                fails += 1
                self.problem = scrub(str(err))
                self.state = "running" if self.runtime.running else "problem"
                _LOGGER.warning("%s", self.problem)
                next_update = max(next_update, loop.time() + 3600)
            except Exception:
                fails += 1
                _LOGGER.exception("Something went wrong")
            await asyncio.sleep(min(CHECK_EVERY * 2**fails, 600) if fails else CHECK_EVERY)

    async def _start(self) -> None:
        async with self._busy:
            self.state = "starting"
            self.client.forget()
            version = self.runtime.installed()
            if version is None:
                version = await self.runtime.newest(self.settings.channel)
                await self.runtime.switch(version)
            else:
                await self.runtime.start(version)
            self.state, self.problem = "running", ""
        if not self._resumed:
            self._resumed = True
            self.tasks.resume()

    async def _update_if_idle(self) -> bool:
        """Look for a new version, and take it unless a task is going on."""
        self.newest = await self.runtime.newest(self.settings.channel)
        if self.newest in (self.runtime.version, self._bad) or self.ahead or not self.settings.auto_update:
            return True
        if self.tasks.busy:
            return False
        await self.update()
        return True

    @property
    def ahead(self) -> bool:
        """Running something newer than the channel has, as after going from nightly to stable.

        T3 Code can't open data that a newer version has used, so wait until the channel catches up.
        """
        running = self.runtime.version
        return bool(self.settings.channel in CHANNELS and running and self.newest and older(self.newest, running))

    async def update(self) -> None:
        async with self._busy:
            self.newest = await self.runtime.newest(self.settings.channel)
            if self.newest == self.runtime.version:
                return
            if self.ahead:
                raise RuntimeProblem(
                    f"This app already has a newer T3 Code than {self.newest}. It switches when that channel catches up."
                )
            self.state = "updating"
            self.client.forget()
            try:
                await self.runtime.switch(self.newest)
                self.problem = self._bad = ""
            except RuntimeProblem:
                self._bad = self.newest
                raise
            finally:
                self.client.forget()
                self.state = "running" if self.runtime.running else "problem"

    # ----------------------------------------------------------------- link

    async def look_at_link(self) -> None:
        links = (await self.client.call("t3_environment_links"))["links"]
        self.link = next((link for link in links if link["environmentId"] == self.settings.machine), None)
        if self.link is None:
            return
        self._use_access(self.link["access"])

    def _use_access(self, access: str) -> None:
        self.tasks.access = access
        if self.client.access != access:
            self.client.access = access
            self.client.forget()

    async def connect(self, address: str, code: str, access: str) -> None:
        """Link the user's machine. The code works once and is not kept."""
        if access not in ACCESS:
            raise ValueError("Choose what the app may do.")
        url, code = read_pairing(address, code)
        async with self._busy:
            before = {link["environmentId"] for link in (await self.client.call("t3_environment_links"))["links"]}
            try:
                printed = await self.runtime.command(
                    "environment", "link", url, "--pairing-code", code, "--access", access
                )
            except RuntimeProblem as err:
                raise RuntimeProblem(str(err).replace(code, "***")) from None
            links = (await self.client.call("t3_environment_links"))["links"]
            new = [link for link in links if link["environmentId"] in printed] or [
                link for link in links if link["environmentId"] not in before
            ]
            if not new:
                raise RuntimeProblem("T3 Code did not make a link. Make a new code and try again.")
            if self.settings.machine != new[0]["environmentId"]:
                self.tasks.forget_machine()
                self.settings.machine = new[0]["environmentId"]
                self.settings.project = self.settings.provider = self.settings.model = self.settings.effort = ""
                self.save()
            for link in links:
                if link["environmentId"] != self.settings.machine:
                    await self._unlink(link["environmentId"])
            self.link = new[0]
            self._use_access(new[0]["access"])

    async def disconnect(self) -> None:
        async with self._busy:
            if self.settings.machine:
                self.tasks.forget_machine()
                await self._unlink(self.settings.machine)
            self.settings.machine, self.link = "", None
            self.save()

    async def _unlink(self, machine: str) -> None:
        try:
            await self.runtime.command("environment", "unlink", machine)
        except RuntimeProblem as err:
            _LOGGER.warning("Could not remove a link: %s", err)


def read_pairing(address: str, code: str) -> tuple[str, str]:
    """The machine's address and code, from two fields or from one pasted pairing link."""
    address, code = address.strip(), code.strip()
    if address and "://" not in address:
        address = f"http://{address}"
    parts = urlsplit(address)
    token = re.search(r"(?:^|[&?])token=([\w-]+)", parts.fragment) or re.search(r"(?:^|&)token=([\w-]+)", parts.query)
    if token:
        code = code or token[1]
    host = parse_qs(parts.query).get("host", [""])[0]
    if host:
        parts = urlsplit(host if "://" in host else f"https://{host}")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Fill in the address of your T3 Code machine.")
    if parts.username or parts.password:
        raise ValueError("The address can't have a name or password in it.")
    if not re.fullmatch(r"[\w-]{4,200}", code) or code.startswith("-"):
        raise ValueError("Fill in the pairing code.")
    netloc = parts.netloc
    if parts.scheme == "http" and parts.port is None:
        netloc += ":3773"
    return f"{parts.scheme}://{netloc}", code
