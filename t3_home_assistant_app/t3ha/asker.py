"""Asks agents' open questions aloud: first whether it may, and again later when it may not.

Two kinds of questions come here. Those of tasks given by voice, which ``Tasks``
follows, and those of the user's own threads in the projects chosen on the page.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from collections.abc import Callable
from typing import Any

import aiohttp

from . import speech
from .client import Client, ToolProblem
from .news import News
from .runtime import RuntimeProblem
from .settings import Settings, Store
from .tasks import Task, Tasks, question_text, take

_LOGGER = logging.getLogger(__name__)
PROBLEMS = (ToolProblem, RuntimeProblem, aiohttp.ClientError, TimeoutError)
EVERY = 10
"""Seconds between two looks at the threads."""
BUTTON = re.compile(r"T3HA_([0-9a-f]{16})_(\d+)_(\d+|say)")
"""Which question it belongs to: a random number, how many were answered before, and the option."""

Item = dict[str, Any]
Later = tuple[str, int | None]
"""no, with the minutes that were said, or screen."""


class Asker:
    def __init__(
        self,
        tasks: Tasks,
        news: News,
        settings: Settings,
        store: Store,
        machine: Callable[[], Client | None],
        every: float = EVERY,
    ) -> None:
        self.tasks = tasks
        self.news = news
        self.settings = settings
        self.machine = machine
        """T3 Code on the user's machine, signed in as the user. A link may only answer threads it started."""
        self.every = every
        self.problem = ""
        saved = store.load({})
        self.items: dict[str, Item] = saved if isinstance(saved, dict) else {}
        """T3 Code's request id -> what is known, and ``due``: when to ask."""
        self._gone: list[str] = []
        """Notifications to take off the phones."""
        self._answering: set[str] = set()
        self._store = store
        self._wake = asyncio.Event()
        self._job: asyncio.Task[None] | None = None
        tasks.on_question = self._wake.set

    def start(self) -> None:
        self._job = asyncio.create_task(self._run())

    async def close(self) -> None:
        if self._job:
            self._job.cancel()
            await asyncio.gather(self._job, return_exceptions=True)
        self._save()

    def forget(self) -> None:
        """Another machine: its questions are gone."""
        for key in list(self.items):
            self._drop(key)
        self._save()

    def _drop(self, key: str) -> None:
        item = self.items.pop(key, None)
        if item and item.get("notified") and item.get("tag"):
            self._gone.append(item["tag"])

    async def _clear(self) -> None:
        while self._gone:
            await self.news.clear(self._gone.pop())

    def _save(self) -> None:
        self._store.save(self.items)

    async def _run(self) -> None:
        while True:
            try:
                await self.look()
                await self._clear()
                await self.ask_due()
                await self._clear()
            except PROBLEMS as err:
                _LOGGER.info("Can't ask questions right now: %s", err)
            except Exception:
                _LOGGER.exception("Something went wrong with a question")
            try:
                async with asyncio.timeout(self.every):
                    await self._wake.wait()
            except TimeoutError:
                pass
            self._wake.clear()

    # ----------------------------------------------------------------- look

    async def look(self) -> None:
        before = {key: dict(item) for key, item in self.items.items()}
        self._look_at_tasks()
        try:
            await self._look_at_threads()
            self.problem = ""
        except PROBLEMS as err:
            self.problem = str(err)
            _LOGGER.info("Can't see the threads right now: %s", err)
        if self.items != before:
            self._save()

    def _look_at_tasks(self) -> None:
        now, wait = time.time(), self.settings.ask_again * 60
        live = {task.question["requestId"]: task for task in self.tasks.busy if task.question}
        for key in [key for key, item in self.items.items() if item["voice"] and key not in live]:
            self._drop(key)
        for key, task in live.items():
            if self.tasks.listening(task):
                continue
            item = self.items.get(key)
            if item is None:
                item = self.items[key] = {
                    "voice": True,
                    "thread": task.thread,
                    "title": task.title,
                    "satellite": task.satellite,
                    "device": task.device,
                    "language": task.language,
                    "due": now,
                    "asked": 0.0,
                }
            if task.asked_at != item["asked"]:
                # It was asked in the conversation itself, and not answered there.
                item["asked"], item["due"] = task.asked_at, task.asked_at + wait

    async def _look_at_threads(self) -> None:
        def forget(live: set[str]) -> None:
            for key in [key for key, item in self.items.items() if not item["voice"] and key not in live]:
                self._drop(key)

        if not ((self.settings.ask_aloud or self.settings.ask_phone) and self.settings.ask_projects):
            return forget(set())
        machine = self.machine()
        if machine is None:
            forget(set())
            raise ToolProblem("The app is not signed in to your machine.")
        listed = await machine.call(
            "t3_thread_list", {"allProjects": True, "statuses": ["running", "waiting"], "limit": 100}
        )
        by_voice = {task.thread for task in self.tasks.busy}
        live: set[str] = set()
        for thread in listed["threads"]:
            if (
                not thread.get("waitingForInput")
                or thread.get("snoozed")
                or thread["projectId"] not in self.settings.ask_projects
                or thread["threadId"] in by_voice
            ):
                continue
            for key in await self._pending(machine, thread["threadId"]):
                live.add(key)
                if key in self.items:
                    continue
                request = await machine.call(
                    "t3_pending_request", {"action": "read", "threadId": thread["threadId"], "requestId": key}
                )
                if request.get("questions"):
                    self.items[key] = {
                        "voice": False,
                        "thread": thread["threadId"],
                        "title": speech.title_of(thread["title"]),
                        "questions": request["questions"],
                        "due": time.time(),
                    }
        forget(live)

    @staticmethod
    async def _pending(machine: Client, thread: str) -> list[str]:
        """Questions only: an approval is never given by voice."""
        read = await machine.call("t3_thread_read", {"threadId": thread, "limit": 1})
        return read["thread"].get("pendingQuestionRequestIds") or []

    def _task(self, key: str) -> Task | None:
        return next((t for t in self.tasks.busy if t.question and t.question["requestId"] == key), None)

    # ------------------------------------------------------------------ ask

    async def ask_due(self) -> None:
        """Ask what is due at one place. The rest comes at the next look."""
        now = time.time()
        due = {}
        for key, item in self.items.items():
            task = self._task(key) if item["voice"] else None
            if not item.get("dropped") and item["due"] <= now and not (task and self.tasks.listening(task)):
                due[key] = item
        if not self.settings.ask_aloud:
            silent = {key: item for key, item in due.items() if not item["voice"]}
            await self._notify(silent)
            due = {key: item for key, item in due.items() if key not in silent}
        if not due:
            return
        if not await self.news.may_speak():
            await self._notify(due)
            return
        group: dict[str, Item] = {}
        chosen = None
        for key, item in due.items():
            own = (item.get("satellite"), item.get("device")) if item["voice"] else ()
            place = await self.news.place(*own, self.settings.ask_satellite)
            if place is None:
                await self._notify({key: item}, aloud=True)
                self._later(item)
            elif chosen in (None, place):
                chosen = place
                group[key] = item
        if chosen:
            try:
                await self._talk(chosen, group)
            except PROBLEMS as err:
                _LOGGER.warning("Could not go on with a question: %s", err)
                for item in group.values():
                    self._later(item)
        self._save()
        if len(group) < len(due):
            self._wake.set()

    async def _notify(self, items: dict[str, Item], aloud: bool = False) -> None:
        """One notification for each question, however often it is asked."""
        for key, item in items.items():
            if item.get("notified") or not (item["voice"] or self.settings.ask_phone):
                continue
            task = self._task(key) if item["voice"] else None
            request = item if not item["voice"] else task.question if task else None
            if request is None:
                continue
            item["notified"] = True
            item.setdefault("tag", secrets.token_hex(8))
            self._save()
            language = await self._language(item)
            number = len(request.get("given", {}))
            question = request["questions"][number]
            heading = f"{speech.say(language, 'title_question')}: {item['title']}"
            text = question_text(question, language)
            shown = buttons(question, item["tag"], number, language)
            if aloud:
                await self.news.tell(heading, text, buttons=shown)
            else:
                await self.news.send(heading, text, shown)

    async def phone(self, action: str, text: str) -> None:
        """A button on a phone was pressed. ``text``: what was typed."""
        pressed = BUTTON.fullmatch(action)
        found = pressed and next((k for k, item in self.items.items() if item.get("tag") == pressed[1]), None)
        if not pressed or not found or found in self._answering:
            return
        key, item = found, self.items[found]
        self._answering.add(key)
        try:
            await self._phone(key, item, int(pressed[2]), pressed[3], text.strip())
        except PROBLEMS as err:
            _LOGGER.warning("The answer from a phone did not arrive: %s", err)
            if self.items.get(key) is item:
                language = await self._language(item)
                await self.news.send(item["title"], speech.say(language, "not_sent_phone"))
                item["notified"] = False
                await self._notify({key: item})
        finally:
            self._answering.discard(key)
            self._save()
            await self._clear()

    async def _phone(self, key: str, item: Item, number: int, choice: str, text: str) -> None:
        request = await self._still_open(key, item)
        if request is None:
            return self._drop(key)
        if number != len(request.get("given", {})):
            return  # An old notification, about a question that is answered.
        if choice != "say":
            options = labels_of(request["questions"][number])
            text = options[int(choice)] if int(choice) < len(options) else ""
        if not text:
            item["notified"] = False
            return await self._notify({key: item})
        language = await self._language(item)
        if item["voice"]:
            task = self._task(key)
            following = await self.tasks.give(task, text, language, typed=True) if task else None
        else:
            following = take(item, text, language, typed=True)
            if following is None:
                await self._respond(key, item, item.pop("given"))
        if following is None:
            return self._drop(key)
        item["notified"] = False
        self._later(item)  # Not aloud at the same time.
        await self._notify({key: item})

    async def _language(self, item: Item) -> str | None:
        return item.get("language") or await self.news.language()

    def _later(self, item: Item, minutes: int | None = None) -> None:
        item["due"] = time.time() + (minutes or self.settings.ask_again) * 60

    async def _talk(self, place: str, group: dict[str, Item]) -> None:
        first = next(iter(group.values()))
        language = await self._language(first)
        titles = [item["title"] for item in group.values()]
        key = "may_i_one" if len(titles) == 1 else "may_i_more"
        named = speech.listing(titles, speech.say(language, "and"))
        said, _ = await asyncio.gather(
            self.news.ask(place, speech.say(language, key, titles=named, count=len(titles))), self._notify(group)
        )
        verdict, minutes = speech.permission(said or "")
        waiting = list(group.items())
        if verdict == "yes":
            while waiting:
                one, item = waiting[0]
                answer = await self._one(place, one, item, len(group) > 1)
                if answer is None:
                    self._drop(one)
                elif answer[0] == "screen":
                    item["dropped"] = True
                else:
                    minutes = answer[1]
                    break
                waiting.pop(0)
            else:
                return
            said = None if minutes is None else "later"
        elif verdict == "screen":
            for _, item in waiting:
                item["dropped"] = True
            await self.news.say(place, speech.say(language, "on_screen"))
            return
        for _, item in waiting:
            self._later(item, minutes)
        if said:
            await self.news.say(place, speech.say(language, "later", minutes=minutes or self.settings.ask_again))

    async def _one(self, place: str, key: str, item: Item, named: bool) -> Later | None:
        """Ask one request's questions. None: that request is finished."""
        language = await self._language(item)
        asked_for = key
        request = await self._still_open(key, item)
        if request is None:
            return None
        request.pop("heard", None)
        text = question_text(request["questions"][len(request.get("given", {}))], language)
        if named:
            text = speech.say(language, "about", title=item["title"], question=text)
        while True:
            task = self._task(key) if item["voice"] else None
            if task:
                task.asked_at = item["asked"] = time.time()
            number = len(request.get("given", {}))
            said = await self.news.ask(place, text)
            if self.items.get(key) is not item and key == asked_for:
                return None  # Answered on a phone meanwhile.
            if len(request.get("given", {})) != number:
                text = question_text(request["questions"][len(request["given"])], language)
                continue
            if not said:
                return "no", None
            current = request["questions"][len(request.get("given", {}))]
            if speech.option_for(current, said) is None and (later := speech.postponed(said)):
                return later
            try:
                following = await (
                    self._answer_task(place, key, request, said, language)
                    if item["voice"]
                    else self._answer_thread(place, key, item, said, language)
                )
            except PROBLEMS as err:
                _LOGGER.warning("The answer did not arrive: %s", err)
                await self.news.say(place, speech.say(language, "not_sent"))
                return "no", None
            if following is None:
                return None
            text, request, key = following

    async def _still_open(self, key: str, item: Item) -> dict[str, Any] | None:
        if item["voice"]:
            task = self._task(key)
            return task.question if task else None
        machine = self.machine()
        if machine is None:
            raise ToolProblem("The app is not signed in to your machine.")
        return item if key in await self._pending(machine, item["thread"]) else None

    async def _answer_task(
        self, place: str, key: str, request: dict[str, Any], said: str, language: str | None
    ) -> tuple[str, dict[str, Any], str] | None:
        task = self._task(key)
        if task is None:
            return None  # Answered in T3 Code meanwhile.
        reply = await self.tasks.answer(task, said, language)
        if reply.listen and task.question:
            return reply.text, task.question, task.question["requestId"]
        if not task.open:
            self.tasks.report(task)
        elif task.status == "approval":
            self.tasks.tell(task, "title_approval", reply.text)
        else:
            await self.news.say(place, reply.text)
        return None

    async def _answer_thread(
        self, place: str, key: str, item: Item, said: str, language: str | None
    ) -> tuple[str, dict[str, Any], str] | None:
        following = take(item, said, language)
        if following is not None:
            return following, item, key
        answers = item.pop("given")
        if await self._still_open(key, item) is None:
            return None
        await self._respond(key, item, answers)
        await self.news.say(place, speech.say(language, "answered"))
        return None

    async def _respond(self, key: str, item: Item, answers: dict[str, Any]) -> None:
        machine = self.machine()
        if machine is None:
            raise ToolProblem("The app is not signed in to your machine.")
        await machine.call(
            "t3_pending_request",
            {"action": "respond", "threadId": item["thread"], "requestId": key, "answers": answers},
        )


def labels_of(question: dict[str, Any]) -> list[str]:
    return [str(option["label"]) for option in question.get("options") or [] if option.get("label")]


def buttons(question: dict[str, Any], tag: str, number: int, language: str | None) -> dict[str, Any]:
    """For Home Assistant's phone app. Android shows three, so typing an answer has to be one of those."""
    name = f"T3HA_{tag}_{number}"
    # A button is one answer, so more than one has to be typed.
    options = [] if question.get("multiSelect") else labels_of(question)
    shown = [
        {"action": f"{name}_{place}", "title": speech.short_label(label)[:60]} for place, label in enumerate(options)
    ]
    typed = {"action": f"{name}_say", "title": speech.say(language, "reply"), "behavior": "textInput"}
    shown.insert(2 if len(shown) > 3 else len(shown), typed)
    return {"tag": tag, "actions": shown, "ttl": 0, "priority": "high"}
