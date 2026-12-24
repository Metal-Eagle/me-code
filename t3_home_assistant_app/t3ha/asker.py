"""Asks agents' open questions aloud: first whether it may, and again later when it may not.

Two kinds of questions come here. Those of tasks given by voice, which ``Tasks``
follows, and those of the user's own threads in the projects chosen on the page.
"""

from __future__ import annotations

import asyncio
import logging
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
        self.items.clear()
        self._save()

    def _save(self) -> None:
        self._store.save(self.items)

    async def _run(self) -> None:
        while True:
            try:
                await self.look()
                await self.ask_due()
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
            del self.items[key]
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
                del self.items[key]

        if not (self.settings.ask_aloud and self.settings.ask_projects):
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
            if item.get("notified"):
                continue
            item["notified"] = True
            self._save()
            language = await self._language(item)
            questions = self._questions(key, item)
            if questions:
                heading = f"{speech.say(language, 'title_question')}: {item['title']}"
                await (self.news.tell if aloud else self.news.send)(heading, question_text(questions[0], language))

    def _questions(self, key: str, item: Item) -> list[dict[str, Any]]:
        if not item["voice"]:
            return item["questions"]
        task = self._task(key)
        return task.question["questions"] if task and task.question else []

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
                    self.items.pop(one, None)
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
            said = await self.news.ask(place, text)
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
        machine = self.machine()
        assert machine is not None
        await machine.call(
            "t3_pending_request",
            {"action": "respond", "threadId": item["thread"], "requestId": key, "answers": answers},
        )
        await self.news.say(place, speech.say(language, "answered"))
        return None
