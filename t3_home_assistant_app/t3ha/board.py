"""What the agents are doing, for Home Assistant's dashboards and automations, and for "What did I miss?".

``poll`` looks every few seconds which threads are live, and compares that with the time before: a thread that is
not live any more has ended, and one that waits now needs the user. Those become events. The state itself goes
to the integration (``on_state``, see bridge.py), or without that to entities the app makes itself.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import aiohttp

from .background import cancel, wait_for_wake
from .client import T3_PROBLEMS, Client
from .ha import HA_PROBLEMS, HomeAssistant
from .sentences import say
from .settings import Settings, Store
from .speech import listing, spoken, title_of
from .tasks import Tasks

_LOGGER = logging.getLogger(__name__)
PROBLEMS = (*T3_PROBLEMS, *HA_PROBLEMS)
EVERY = 15
"""Seconds between two looks at the threads."""
DAY = 24 * 3600
AGAIN = 300
"""Asked again this soon, it tells the same once more."""
NAMED = 3
"""Titles said of each kind."""
UNKNOWN_AFTER = 3
"""Looks that fail in a row."""
LIVE = ["preparing", "queued", "starting", "running", "waiting"]
"""T3 Code's statuses of a thread that is not finished."""
FAILED = ("failed", "lost")
ENDED = ("completed", "interrupted", "cancelled", *FAILED)
ENTITIES = {
    "sensor.t3_code_running": ("T3 Code running", "mdi:robot"),
    "sensor.t3_code_waiting": ("T3 Code waiting for you", "mdi:account-question"),
    "binary_sensor.t3_code_needs_you": ("T3 Code needs you", "mdi:hand-wave"),
    "sensor.t3_code_last_result": ("T3 Code last result", "mdi:flag-checkered"),
}


@dataclass
class Row:
    """A thread, or a voice task when that is all the app knows."""

    id: str
    title: str
    status: str
    waiting: bool
    changed: float
    settled: bool = False
    """The user has seen how it ended, in T3 Code."""

    @property
    def live(self) -> bool:
        return self.waiting or self.status in LIVE


class Board:
    def __init__(
        self,
        ha: HomeAssistant,
        tasks: Tasks,
        settings: Settings,
        store: Store,
        machine: Callable[[], Client | None],
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.ha = ha
        self.tasks = tasks
        self.settings = settings
        self.machine = machine
        """T3 Code on the user's machine, signed in as the user. Without it only voice tasks are known."""
        self._now = now
        self._store = store
        self._saved = store.load_dict(since=0.0, told=0.0, last=None)
        """``told``: when it was last told what was missed. ``since``: from when that was. ``last``: the last result."""
        self.has_device: Callable[[], bool] = lambda: False
        """Whether the integration shows the entities, so this must not."""
        self.on_state: Callable[[dict[str, Any]], Awaitable[None]] | None = None
        """Gives the integration what it shows."""
        self._live: dict[str, Row] | None = None
        """The live threads at the last look. None: there was none yet."""
        self._shown = True
        """Entities of an earlier run may still be there."""
        self._fails = 0
        self._wake = asyncio.Event()
        self._job: asyncio.Task[None] | None = None
        tasks.missed = self.missed

    def start(self) -> None:
        self._job = asyncio.create_task(self._run())

    async def close(self) -> None:
        await cancel(self._job)

    def wake(self) -> None:
        self._wake.set()

    def forget_machine(self) -> None:
        """Another machine."""
        self._live = None
        self._saved["last"] = None
        self._store.save(self._saved)

    async def _run(self) -> None:
        while True:
            try:
                await self.poll()
                self._fails = 0
            except PROBLEMS as err:
                self._fails += 1
                _LOGGER.info("Can't show the threads right now: %s", err)
                if self._fails == UNKNOWN_AFTER:
                    await self._unknown()
            except Exception:
                _LOGGER.exception("Something went wrong with the entities")
            await wait_for_wake(self._wake, EVERY)

    # ---------------------------------------------------------------- threads

    async def _rows(self, *, own: bool, statuses: list[str] | None = None) -> list[Row]:
        """The newest threads. ``own``: also those that were not started by voice."""
        machine = self.machine() if own else None
        if machine is None:
            return [
                Row(t.thread, t.title, t.status, t.status in ("question", "approval"), t.changed)
                for t in self.tasks.tasks
                if statuses is None or t.open
            ]
        wanted = {"allProjects": True, "limit": 100, **({"statuses": statuses} if statuses else {})}
        found = (await machine.call("t3_thread_list", wanted))["threads"]
        return [
            Row(
                one["threadId"],
                title_of(one["title"]),
                one["status"],
                bool(one.get("waitingForInput")),
                datetime.fromisoformat(one["updatedAt"]).timestamp(),
                bool(one.get("settled")),
            )
            for one in found
            if not one.get("parentThreadId") and not one.get("snoozed")
        ]

    async def _result(self, row: Row) -> str:
        """An agent's last words in a thread."""
        for task in self.tasks.tasks:
            if task.thread == row.id and task.answer:
                return spoken(task.answer, task.language)
        machine = self.machine()
        if machine is None:
            return ""
        read = await machine.call("t3_thread_read", {"threadId": row.id, "limit": 20, "runLimit": 1})
        said = [i for i in read.get("items", []) if i.get("type") == "assistant_message" and i.get("text")]
        return spoken(max(said, key=lambda i: i["position"])["text"]) if said else ""

    # --------------------------------------------------------------- entities

    @property
    def _own_entities(self) -> bool:
        """The app makes the entities itself, without the integration."""
        return self.settings.entities and not self.has_device()

    async def poll(self) -> None:
        if self._shown and not self._own_entities:
            await self._hide()
        if not (self.settings.entities or self.settings.integration):
            self._live = None
            return
        if not self.ha.available or not self.settings.machine:
            return
        rows = {row.id: row for row in await self._rows(own=True, statuses=LIVE) if row.live}
        before, self._live = self._live, rows
        if before is not None:
            await self._fire_changes(before, rows)
        await self._show(rows)

    async def _fire_changes(self, before: dict[str, Row], now: dict[str, Row]) -> None:
        if gone := before.keys() - now.keys():
            await self._ended([row for row in await self._rows(own=True) if row.id in gone and row.status in ENDED])
        for row in now.values():
            if row.waiting and not (row.id in before and before[row.id].waiting):
                await self.ha.fire("t3_code_needs_you", {"title": row.title, "thread_id": row.id})

    async def _ended(self, rows: list[Row]) -> None:
        for row in sorted(rows, key=lambda one: one.changed):
            try:
                text = await self._result(row) if row.status == "completed" else ""
            except PROBLEMS:
                text = ""
            result = {"title": row.title, "status": row.status, "text": text, "thread_id": row.id}
            self._saved["last"] = {**result, "ended": datetime.fromtimestamp(row.changed).astimezone().isoformat()}
            self._store.save(self._saved)
            await self.ha.fire("t3_code_finished", result)

    async def _show(self, rows: dict[str, Row]) -> None:
        """Every time, as Home Assistant forgets these when it restarts. The same again changes nothing there."""
        waiting = sorted(row.title for row in rows.values() if row.waiting)
        running = sorted(row.title for row in rows.values() if not row.waiting)
        last = self._saved["last"] or {}
        if self.on_state:
            await self.on_state({"known": True, "running": running, "waiting": waiting, "last": self._saved["last"]})
        if not self._own_entities:
            return
        self._shown = True
        states = [
            (str(len(running)), {"threads": running, "state_class": "measurement"}),
            (str(len(waiting)), {"threads": waiting, "state_class": "measurement"}),
            ("on" if waiting else "off", {"threads": waiting}),
            (last.get("status", "unknown"), {k: v for k, v in last.items() if k != "status"}),
        ]
        for (entity, (name, icon)), (state, more) in zip(ENTITIES.items(), states, strict=True):
            await self.ha.show(entity, state, {"friendly_name": name, "icon": icon, **more})

    async def _unknown(self) -> None:
        """The threads can't be read, so nobody knows."""
        if self.on_state:
            await self.on_state({"known": False, "running": [], "waiting": [], "last": self._saved["last"]})
        if not self._own_entities:
            return
        for entity, (name, icon) in ENTITIES.items():
            try:
                await self.ha.show(entity, "unavailable", {"friendly_name": name, "icon": icon})
            except PROBLEMS:
                return

    async def _hide(self) -> None:
        if not self.ha.available:
            return
        for entity in ENTITIES:
            try:
                await self.ha.hide(entity)
            except aiohttp.ClientResponseError as err:
                if err.status != 404:
                    raise
        self._shown = False

    # ----------------------------------------------------------------- missed

    async def missed(self, language: str | None) -> str:
        """The answer to "What did I miss?"."""
        now = self._now().timestamp()
        told, since = self._saved["told"], self._saved["since"]
        if now - told >= AGAIN:
            since = max(told, now - 7 * DAY) if told else now - DAY
        rows = await self._rows(own=self.settings.summary)
        if self.settings.summary:
            # A thread can wait for longer than the newest hundred go back.
            known = {row.id for row in rows}
            rows += [row for row in await self._rows(own=True, statuses=LIVE) if row.id not in known]
        rows.sort(key=lambda row: -row.changed)
        # What is settled in T3 Code was seen there.
        recent = [row for row in rows if row.changed > since and not row.settled and not row.live]
        done = [row for row in recent if row.status == "completed"]
        failed = [row for row in recent if row.status in FAILED]
        waiting = [row for row in rows if row.waiting]
        parts = [
            self._sentence(language, kind, found)
            for kind, found in (("done", done), ("failed", failed), ("waiting", waiting))
            if found
        ]
        if len(done) == 1:
            # Right after the sentence about it, tell how it went.
            try:
                async with asyncio.timeout(2):
                    parts.insert(1, await self._result(done[0]))
            except PROBLEMS:
                pass
        self._saved.update(told=now, since=since)
        self._store.save(self._saved)
        return " ".join(filter(None, parts)) or say(language, "missed_nothing")

    @staticmethod
    def _sentence(language: str | None, kind: str, rows: list[Row]) -> str:
        titles = [row.title for row in rows[:NAMED]]
        if len(rows) > NAMED:
            titles.append(say(language, "more", count=len(rows) - NAMED))
        named = listing(titles, say(language, "and"))
        key = f"missed_{kind}_{'one' if len(rows) == 1 else 'more'}"
        return say(language, key, count=len(rows), titles=named)
