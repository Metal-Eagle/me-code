"""Puts the parts together: T3 Code, the link to a machine, and the tasks."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import aiohttp

from .asker import Asker
from .board import Board
from .bridge import Bridge
from .client import Client, MachineClient, ToolProblem
from .environments import Environments
from .ha import HomeAssistant
from .home import Home
from .news import News
from .proxy import Proxy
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
        self._session = session
        self.runtime = Runtime(data, session, t3_port)
        self.client = Client(self.runtime, session)
        self.environments = Environments(session, Store(data / "environments.json"))
        self.proxy = Proxy(self.runtime, session, Store(data / "web.json"), self.environments)
        self.ha = ha or HomeAssistant(session)
        self.news = news = News(self.ha, self.settings)
        self.tasks = Tasks(self.client, self.settings, news, Store(data / "tasks.json"))
        self._machine: MachineClient | None = None
        self.asker = Asker(self.tasks, news, self.settings, Store(data / "questions.json"), self.machine)
        self.board = Board(self.ha, self.tasks, self.settings, Store(data / "board.json"), self.machine)
        self.home = Home(self.ha, self.settings, Store(data / "home.json"), self._signed_in)
        self.bridge = Bridge(self.ha, self.settings, Store(data / "bridge.json"), self._asked)
        self.bridge.changed = self.board.wake
        self.board.device = lambda: self.bridge.loaded
        self.board.feed = self._feed
        self._ears: asyncio.Task[None] | None = None
        self._helpers: set[asyncio.Task[None]] = set()
        self.state = "starting"
        """starting, updating, running or problem."""
        self.problem = ""
        self.newest = ""
        self.link: dict[str, Any] | None = None
        self.links: list[dict[str, Any]] = []
        """Every machine linked to the T3 Code in this app. Voice uses one of them: ``link``."""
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
        self.asker.start()
        self.board.start()
        if self.ha.available:
            self._ears = asyncio.create_task(self._listen())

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
                        self._help(self.bridge.look())
                        self.board.wake()
                    else:
                        data = event.get("data") or {}
                        self._help(self.asker.phone(str(data.get("action", "")), str(data.get("reply_text") or "")))
            except (aiohttp.ClientError, TimeoutError, TypeError, ValueError) as err:
                _LOGGER.info("Can't listen to Home Assistant right now: %s", err)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)

    async def _feed(self, state: dict[str, Any]) -> None:
        await self.bridge.show({**state, "t3": self.runtime.version})

    async def _asked(self, asked: dict[str, Any]) -> tuple[bool, str]:
        """What the integration wants done."""
        if asked.get("type") == "stop":
            return await self.tasks.stop_last(await self.news.language())
        if asked.get("type") == "start" and isinstance(asked.get("text"), str):
            language = await self.news.language()
            return True, (await self.tasks.handle(asked["text"][:4000], language=language)).text
        return False, "The app does not know that. Is it up to date?"

    def _help(self, work: Any) -> None:
        async def safe() -> None:
            try:
                await work
            except (ToolProblem, RuntimeProblem, aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.warning("Could not do that: %s", err)
            except Exception:
                _LOGGER.exception("Something went wrong")

        job = asyncio.create_task(safe())
        self._helpers.add(job)
        job.add_done_callback(self._helpers.discard)

    def changed(self, new: dict[str, Any]) -> None:
        """Do at once what a changed setting asks for."""
        if "entities" in new:
            self.board.wake()
        if "integration" in new:
            self._help(self.bridge.look())
            self.board.wake()
        if {"control", "control_address"} & set(new):
            self._help(self.home.look())

    async def close(self) -> None:
        jobs = [job for job in (self._ears, *self._helpers) if job]
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await self.home.close()
        await self.board.close()
        await self.bridge.close()
        if self._keeper:
            self._keeper.cancel()
            await asyncio.gather(self._keeper, return_exceptions=True)
        await self.asker.close()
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
                    next_link = loop.time() + (LINK_USE_EVERY if linked else CHECK_EVERY)
                await self.environments.renew()
                await self.home.look()
                await self.bridge.look()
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
        self.links = (await self.client.call("t3_environment_links"))["links"]
        if not self.settings.machine and len(self.links) == 1:
            # Linked in T3 Code's own settings. With more than one, the user chooses.
            self._use(self.links[0]["environmentId"])
        self.link = next((link for link in self.links if link["environmentId"] == self.settings.machine), None)
        if self.link is None:
            return
        self._use_access(self.link["access"])

    async def choose(self, machine: str) -> None:
        """Give what is said to another linked machine."""
        async with self._busy:
            self.links = (await self.client.call("t3_environment_links"))["links"]
            if machine not in [link["environmentId"] for link in self.links]:
                raise ValueError("That machine is not linked any more.")
            self._use(machine)
            await self.look_at_link()

    def machine(self) -> MachineClient | None:
        """The user's own machine, when the app is signed in there."""
        machine = self.settings.machine
        if machine not in self.environments.known:
            self._machine = None
        elif self._machine is None or self._machine.machine != machine:
            self._machine = MachineClient(self.environments, machine, self._session)
        return self._machine

    def _signed_in(self, machine: str) -> MachineClient | None:
        if machine == self.settings.machine:
            return self.machine()
        return MachineClient(self.environments, machine, self._session) if machine in self.environments.known else None

    def _use(self, machine: str) -> None:
        if self.settings.machine != machine:
            self.tasks.forget_machine()
            self.asker.forget()
            self.board.forget()
            self.settings.control = False
            self.settings.ask_projects = []
            self.settings.machine = machine
            self.settings.project = self.settings.provider = self.settings.model = self.settings.effort = ""
            self.save()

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
                await self.look_at_link()
                linked = next((link for link in self.links if link["environmentId"] == machine), None)
                if linked and linked["status"] == "reachable" and linked["access"] == access:
                    self._use(machine)
                    self.link = linked
                    self._use_access(access)
                    return
                code = await self.environments.code(machine)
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
            self._use(new[0]["environmentId"])
            self.link, self.links = new[0], links
            self._use_access(new[0]["access"])

    async def disconnect(self) -> None:
        async with self._busy:
            if self.settings.machine:
                self.settings.control = False
                await self.home.look()  # While the app is still signed in there.
                self.tasks.forget_machine()
                self.asker.forget()
                self.board.forget()
                await self._unlink(self.settings.machine)
                self.environments.remove(self.settings.machine)
            self.links = [link for link in self.links if link["environmentId"] != self.settings.machine]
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
