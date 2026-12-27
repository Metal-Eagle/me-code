"""Puts the parts together, keeps T3 Code running and up to date, and links it to the user's machine.

What each part does is at the top of its own file. AGENTS.md has the map.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Coroutine
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import aiohttp

from .agents import Agents
from .asker import Asker
from .background import Jobs, cancel
from .board import Board
from .bridge import Bridge
from .client import T3_PROBLEMS, Client, MachineClient
from .environments import Environments
from .ha import HA_PROBLEMS, HomeAssistant
from .home import Home
from .news import News
from .proxy import Proxy
from .runtime import CHANNELS, Runtime, RuntimeProblem, older, scrub
from .settings import ACCESS, Settings, Store, load_settings
from .tasks import Tasks

_LOGGER = logging.getLogger(__name__)

CHECK_EVERY = 15
"""Seconds between two looks at whether all is as it should be."""
UPDATE_EVERY = 12 * 3600
LINK_USE_EVERY = 24 * 3600
"""A link ends after 30 days without use, so use it every day."""


class App:
    def __init__(
        self, data: Path, session: aiohttp.ClientSession, t3_port: int = 3773, ha: HomeAssistant | None = None
    ):
        self._session = session
        self.store = Store(data / "settings.json")
        self.settings: Settings = load_settings(self.store)

        # T3 Code in this app, and the machines it knows.
        self.runtime = Runtime(data, session, t3_port)
        self.agents = Agents(self.runtime)
        self.client = Client(self.runtime, session)
        self.environments = Environments(session, Store(data / "environments.json"))
        self.proxy = Proxy(self.runtime, session, Store(data / "web.json"), self.environments)
        self._machine: MachineClient | None = None

        # What the app does with them in Home Assistant.
        self.ha = ha or HomeAssistant(session)
        self.news = News(self.ha, self.settings)
        self.tasks = Tasks(self.client, self.settings, self.news, Store(data / "tasks.json"))
        self.asker = Asker(self.tasks, self.news, self.settings, Store(data / "questions.json"), self.machine)
        self.board = Board(self.ha, self.tasks, self.settings, Store(data / "board.json"), self.machine)
        self.home = Home(self.ha, self.settings, Store(data / "home.json"), self._client_of)
        self.bridge = Bridge(self.ha, self.settings, Store(data / "bridge.json"), self._from_integration)
        self.bridge.on_change = self.board.wake
        self.board.has_device = lambda: self.bridge.loaded
        self.board.on_state = self._to_integration

        self.state = "starting"
        """starting, updating, running or problem."""
        self.problem = ""
        self.newest = ""
        """The newest version of the channel. Empty: not looked up yet."""
        self.checked = 0.0
        """When that was looked up."""
        self.link: dict[str, Any] | None = None
        self.links: list[dict[str, Any]] = []
        """Every machine linked to the T3 Code in this app. Voice uses one of them: ``link``."""
        self._bad = ""
        """A version that did not start here. It is not tried again by itself."""
        self._next_update = 0.0
        """When to look for a new version, in the event loop's time."""
        self._busy = asyncio.Lock()
        """Held while the server is started, updated or linked."""
        self._resumed = False
        self._keeper: asyncio.Task[None] | None = None
        self._listener: asyncio.Task[None] | None = None
        self._jobs = Jobs()

    def save(self) -> None:
        self.store.save(vars(self.settings))

    def start(self) -> None:
        self._keeper = asyncio.create_task(self._keep())
        self.asker.start()
        self.board.start()
        if self.ha.available:
            self._listener = asyncio.create_task(self._listen())

    async def close(self) -> None:
        await cancel(self._listener)
        await self._jobs.cancel()
        await self.agents.close()
        await self.home.close()
        await self.board.close()
        await self.bridge.close()
        await cancel(self._keeper)
        await self.asker.close()
        try:
            await self.tasks.close()
        finally:
            await self.runtime.stop()

    def _in_background(self, work: Coroutine[Any, Any, Any]) -> None:
        async def safe() -> None:
            try:
                await work
            except (*T3_PROBLEMS, *HA_PROBLEMS) as err:
                _LOGGER.warning("Could not do that: %s", err)
            except Exception:
                _LOGGER.exception("Something went wrong")

        self._jobs.start(safe())

    def change_settings(self, new: dict[str, Any]) -> None:
        """Take over settings from the page, and do at once what they ask for. Raises ValueError when one is wrong."""
        channel = self.settings.channel
        self.settings.change(new)
        self.save()
        if self.settings.channel != channel:
            self.newest = ""
            self._next_update = 0.0
        if "entities" in new:
            self.board.wake()
        if "integration" in new:
            self._in_background(self.bridge.apply_settings())
            self.board.wake()
        if {"control", "control_address"} & set(new):
            self._in_background(self.home.apply_settings())

    # ------------------------------------------------------- Home Assistant

    async def _listen(self) -> None:
        """Hear from Home Assistant what is pressed on a phone."""
        wanted = {"type": "subscribe_events", "event_type": "mobile_app_notification_action"}
        wait = 5
        while True:
            try:
                async for number, event in self.ha.events(wanted):
                    if number < 0:
                        wait = 5
                        # Home Assistant may have restarted.
                        self._in_background(self.bridge.apply_settings())
                        self.board.wake()
                    else:
                        data = event.get("data") or {}
                        pressed, typed = str(data.get("action", "")), str(data.get("reply_text") or "")
                        self._in_background(self.asker.phone(pressed, typed))
            except (*HA_PROBLEMS, TypeError, ValueError) as err:
                _LOGGER.info("Can't listen to Home Assistant right now: %s", err)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)

    async def _to_integration(self, state: dict[str, Any]) -> None:
        await self.bridge.show({**state, "t3": self.runtime.version})

    async def _from_integration(self, asked: dict[str, Any]) -> tuple[bool, str]:
        """What the integration wants done."""
        if asked.get("type") == "stop":
            return await self.tasks.stop_last(await self.news.language())
        if asked.get("type") == "start" and isinstance(asked.get("text"), str):
            language = await self.news.language()
            return True, (await self.tasks.handle(asked["text"][:4000], language=language)).text
        return False, "The app does not know that. Is it up to date?"

    # -------------------------------------------------------------- T3 Code

    async def _keep(self) -> None:
        """Keep T3 Code running, up to date and linked."""
        loop = asyncio.get_running_loop()
        fails = 0
        next_link = 0.0
        while True:
            try:
                if not self.runtime.running:
                    await self._start()
                    next_link = 0.0
                if loop.time() >= self._next_update:
                    if await self._update_if_idle():
                        self._next_update = loop.time() + UPDATE_EVERY
                if loop.time() >= next_link:
                    await self.refresh_link()
                    linked = self.link is not None and self.link["status"] == "reachable"
                    next_link = loop.time() + (LINK_USE_EVERY if linked else CHECK_EVERY)
                await self.environments.renew()
                await self.home.apply_settings()
                await self.bridge.apply_settings()
                fails = 0
                if not self._bad:
                    self.problem = ""
            except T3_PROBLEMS as err:
                fails += 1
                self.problem = scrub(str(err))
                self.state = "running" if self.runtime.running else "problem"
                _LOGGER.warning("%s", self.problem)
                self._next_update = max(self._next_update, loop.time() + 3600)
            except Exception:
                fails += 1
                _LOGGER.exception("Something went wrong")
            await asyncio.sleep(min(CHECK_EVERY * 2**fails, 600) if fails else CHECK_EVERY)

    async def _start(self) -> None:
        """Start the version used last. The very first time, get the newest one."""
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
        """Look for a new version, and take it unless a task is going on. Returns whether that is dealt with."""
        if self.newest and self.settings.auto_update and (self.tasks.busy or self.runtime.paused):
            return False  # Tried again every few seconds, so don't ask npm each time.
        await self.check()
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

    async def check(self) -> None:
        """Look up the newest version, without taking it."""
        while True:
            channel = self.settings.channel
            newest = await self.runtime.newest(channel)
            if channel == self.settings.channel:  # Or the user chose another one meanwhile.
                break
        self.newest, self.checked = newest, time.time()

    async def update(self) -> None:
        """Take the newest version now, also when tasks are running."""
        async with self._busy:
            await self.check()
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

    async def _fetch_links(self) -> list[dict[str, Any]]:
        return (await self.client.call("t3_environment_links"))["links"]

    async def refresh_link(self) -> None:
        self.links = await self._fetch_links()
        if not self.settings.machine and len(self.links) == 1:
            # Linked in T3 Code's own settings. With more than one, the user chooses.
            self._use(self.links[0]["environmentId"])
        self.link = self._link_of(self.settings.machine)
        if self.link is not None:
            self._use_access(self.link["access"])

    def _link_of(self, machine: str) -> dict[str, Any] | None:
        return next((link for link in self.links if link["environmentId"] == machine), None)

    async def choose(self, machine: str) -> None:
        """Give what is said to another linked machine."""
        async with self._busy:
            self.links = await self._fetch_links()
            if self._link_of(machine) is None:
                raise ValueError("That machine is not linked any more.")
            self._use(machine)
            await self.refresh_link()

    def machine(self) -> MachineClient | None:
        """The user's own machine, when the app is signed in there."""
        machine = self.settings.machine
        if machine not in self.environments.known:
            self._machine = None
        elif self._machine is None or self._machine.machine != machine:
            self._machine = MachineClient(self.environments, machine, self._session)
        return self._machine

    def _client_of(self, machine: str) -> MachineClient | None:
        """Any machine the app is signed in to, also one that is not used any more."""
        if machine == self.settings.machine:
            return self.machine()
        return MachineClient(self.environments, machine, self._session) if machine in self.environments.known else None

    def _use(self, machine: str) -> None:
        """Make this the machine for voice. What was chosen from the old one is not there any more."""
        if self.settings.machine == machine:
            return
        self._forget_machine()
        self.settings.control = False
        self.settings.ask_projects = []
        self.settings.machine = machine
        self.settings.project = self.settings.provider = self.settings.model = self.settings.effort = ""
        self.save()

    def _forget_machine(self) -> None:
        self.tasks.forget_machine()
        self.asker.forget_machine()
        self.board.forget_machine()

    def _use_access(self, access: str) -> None:
        self.tasks.access = access
        if self.client.access != access:
            self.client.access = access
            self.client.forget()

    async def connect(self, address: str, code: str, access: str, show: bool = False) -> None:
        """Link the user's machine. The code works once and is not kept.

        ``show``: also show its projects and threads in T3 Code's page. That needs
        a full sign-in, which can then make the code for the link itself.
        """
        if access not in ACCESS:
            raise ValueError("Choose what the app may do.")
        url, code = read_pairing(address, code)
        async with self._busy:
            if show:
                machine = await self.environments.add(url, code)
                await self.refresh_link()
                known = self._link_of(machine)
                if known and known["status"] == "reachable" and known["access"] == access:
                    self._use_link(known)
                    return
                code = await self.environments.code(machine)
            self._use_link(await self._make_link(url, code, access))

    async def _make_link(self, url: str, code: str, access: str) -> dict[str, Any]:
        before = {link["environmentId"] for link in await self._fetch_links()}
        try:
            printed = await self.runtime.command("environment", "link", url, "--pairing-code", code, "--access", access)
        except RuntimeProblem as err:
            raise RuntimeProblem(str(err).replace(code, "***")) from None
        self.links = await self._fetch_links()
        # A machine that was linked before is not new, but T3 Code then prints its id.
        named = [link for link in self.links if link["environmentId"] in printed]
        new = named or [link for link in self.links if link["environmentId"] not in before]
        if not new:
            raise RuntimeProblem("T3 Code did not make a link. Make a new code and try again.")
        return new[0]

    def _use_link(self, link: dict[str, Any]) -> None:
        self._use(link["environmentId"])
        self.link = link
        self._use_access(link["access"])

    async def disconnect(self) -> None:
        async with self._busy:
            machine = self.settings.machine
            if machine:
                self.settings.control = False
                await self.home.apply_settings()  # While the app is still signed in there.
                self._forget_machine()
                await self._unlink(machine)
                self.environments.remove(machine)
            self.links = [link for link in self.links if link["environmentId"] != machine]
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
