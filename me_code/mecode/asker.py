"""Asks agents' open questions aloud: first whether it may, and again later when it may not.

Two kinds of questions come here. Those of tasks given by voice, which ``Tasks``
follows, and those of the user's own threads in the projects chosen on the page.

Every few seconds ``poll`` finds what is open, and ``ask_due`` asks what is due: one
conversation at one satellite at a time. A phone gets the same questions as a
notification, and ``phone`` takes what is pressed there. Who answers first, wins.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from collections.abc import Callable
from typing import Any

from . import understanding
from .background import cancel, wait_for_wake
from .client import T3_PROBLEMS, Client, NotSignedIn
from .ha import HA_PROBLEMS
from .news import News
from .questions import Request, answered, buttons, current_question, labels_of, question_text, take_answer
from .sentences import say
from .settings import Settings, Store
from .speech import listing, title_of
from .tasks import Task, Tasks
from .understanding import Verdict

_LOGGER = logging.getLogger(__name__)
PROBLEMS = (*T3_PROBLEMS, *HA_PROBLEMS)
EVERY = 10
"""Seconds between two looks at the threads."""
BUTTON = re.compile(r"MECODE_([0-9a-f]{16})_(\d+)_(\d+|say)")
"""A button from questions.py: the item's tag, how many questions were answered before, and the option."""


class Item(Request, total=False):
    """An open request, as kept in questions.json. ``questions`` and ``given`` are only used without ``voice``."""

    voice: bool
    """From a task given by voice. The request itself is then in ``Task.question``."""
    thread: str
    title: str
    due: float
    """When to ask."""
    dropped: bool
    """The user answers it on a screen, so it is not asked again."""
    notified: bool
    """The question that is open now is on the phones."""
    tag: str
    """A random name for its notification, so a button can be traced back to it."""

    asked: float
    """Only with ``voice``, like those below: ``Task.asked_at`` when it was last looked at."""
    satellite: str | None
    device: str | None
    language: str | None


Following = tuple[str, Request, str]
"""What to say next in the conversation, of which request, and that request's id."""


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
        self.items: dict[str, Item] = store.load_dict()
        """By T3 Code's request id."""
        self._old_tags: list[str] = []
        """Notifications to take off the phones."""
        self._answering: set[str] = set()
        """Requests a phone is answering right now."""
        self._store = store
        self._wake = asyncio.Event()
        self._job: asyncio.Task[None] | None = None
        tasks.on_question = self._wake.set

    def start(self) -> None:
        self._job = asyncio.create_task(self._run())

    async def close(self) -> None:
        await cancel(self._job)
        self._save()

    def forget_machine(self) -> None:
        """Another machine: its questions are gone."""
        for key in list(self.items):
            self._drop(key)
        self._save()

    def _drop(self, key: str) -> None:
        item = self.items.pop(key, None)
        if item and item.get("notified") and item.get("tag"):
            self._old_tags.append(item["tag"])

    async def _clear_phones(self) -> None:
        while self._old_tags:
            await self.news.clear(self._old_tags.pop())

    def _save(self) -> None:
        self._store.save(self.items)

    async def _run(self) -> None:
        while True:
            try:
                await self.poll()
                await self._clear_phones()
                await self.ask_due()
                await self._clear_phones()
            except PROBLEMS as err:
                _LOGGER.info("Can't ask questions right now: %s", err)
            except Exception:
                _LOGGER.exception("Something went wrong with a question")
            await wait_for_wake(self._wake, self.every)

    # ------------------------------------------------------------ what is open

    async def poll(self) -> None:
        before = {key: dict(item) for key, item in self.items.items()}
        self._poll_tasks()
        try:
            await self._poll_threads()
            self.problem = ""
        except PROBLEMS as err:
            self.problem = str(err)
            _LOGGER.info("Can't see the threads right now: %s", err)
        if self.items != before:
            self._save()

    def _drop_answered(self, voice: bool, still_open: set[str]) -> None:
        for key in [key for key, item in self.items.items() if item["voice"] == voice and key not in still_open]:
            self._drop(key)

    def _poll_tasks(self) -> None:
        """Questions of tasks given by voice."""
        still_open = {task.question["requestId"]: task for task in self.tasks.busy if task.question}
        self._drop_answered(True, set(still_open))
        for key, task in still_open.items():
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
                    "due": time.time(),
                    "asked": 0.0,
                }
            if task.asked_at != item["asked"]:
                # It was asked in the conversation itself, and not answered there.
                item["asked"] = task.asked_at
                item["due"] = task.asked_at + self.settings.ask_again * 60

    async def _poll_threads(self) -> None:
        """Questions of the user's own threads."""
        settings = self.settings
        if not (settings.ask_projects and (settings.ask_aloud or settings.ask_phone)):
            self._drop_answered(False, set())
            return
        machine = self.machine()
        if machine is None:
            self._drop_answered(False, set())
            raise NotSignedIn
        listed = await machine.call(
            "t3_thread_list", {"allProjects": True, "statuses": ["running", "waiting"], "limit": 100}
        )
        by_voice = {task.thread for task in self.tasks.busy}
        still_open: set[str] = set()
        for thread in listed["threads"]:
            if (
                not thread.get("waitingForInput")
                or thread.get("snoozed")
                or thread["projectId"] not in settings.ask_projects
                or thread["threadId"] in by_voice
            ):
                continue
            for key in await self._pending(machine, thread["threadId"]):
                still_open.add(key)
                if key not in self.items:
                    await self._add_from_thread(machine, key, thread)
        self._drop_answered(False, still_open)

    async def _add_from_thread(self, machine: Client, key: str, thread: dict[str, Any]) -> None:
        request = await machine.call(
            "t3_pending_request", {"action": "read", "threadId": thread["threadId"], "requestId": key}
        )
        if request.get("questions"):
            self.items[key] = {
                "voice": False,
                "thread": thread["threadId"],
                "title": title_of(thread["title"]),
                "questions": request["questions"],
                "due": time.time(),
            }

    @staticmethod
    async def _pending(machine: Client, thread: str) -> list[str]:
        """Questions only: an approval is never given by voice."""
        read = await machine.call("t3_thread_read", {"threadId": thread, "limit": 1})
        return read["thread"].get("pendingQuestionRequestIds") or []

    def _task(self, key: str, item: Item) -> Task | None:
        """The voice task the request is from."""
        if not item["voice"]:
            return None
        return next((t for t in self.tasks.busy if t.question and t.question["requestId"] == key), None)

    def _request(self, key: str, item: Item) -> Request | None:
        """The request itself, as far as the app knows. None: its task has none any more."""
        if not item["voice"]:
            return item
        task = self._task(key, item)
        return task.question if task else None

    async def _still_open(self, key: str, item: Item) -> Request | None:
        """The request, unless T3 Code has an answer by now."""
        if item["voice"]:
            return self._request(key, item)
        machine = self.machine()
        if machine is None:
            raise NotSignedIn
        return item if key in await self._pending(machine, item["thread"]) else None

    async def _language(self, item: Item) -> str | None:
        return item.get("language") or await self.news.language()

    def _ask_later(self, item: Item, minutes: int | None = None) -> None:
        item["due"] = time.time() + (minutes or self.settings.ask_again) * 60

    # --------------------------------------------------------------- on a phone

    async def _notify(self, items: dict[str, Item], aloud: bool = False) -> None:
        """One notification for each question, however often it is asked. ``aloud``: also say it on the speaker."""
        for key, item in items.items():
            if item.get("notified") or not (item["voice"] or self.settings.ask_phone):
                continue
            request = self._request(key, item)
            if request is None:
                continue
            item["notified"] = True
            item.setdefault("tag", secrets.token_hex(8))
            self._save()
            language = await self._language(item)
            question = current_question(request)
            heading = f"{say(language, 'title_question')}: {item['title']}"
            text = question_text(question, language)
            shown = buttons(question, item["tag"], answered(request), language)
            if aloud:
                await self.news.tell(heading, text, buttons=shown)
            else:
                await self.news.send(heading, text, shown)

    async def _notify_again(self, key: str, item: Item) -> None:
        item["notified"] = False
        await self._notify({key: item})

    async def phone(self, action: str, text: str) -> None:
        """A button on a phone was pressed. ``text``: what was typed."""
        pressed = BUTTON.fullmatch(action)
        if not pressed:
            return
        tag, number, choice = pressed.groups()
        key = next((key for key, item in self.items.items() if item.get("tag") == tag), None)
        if key is None or key in self._answering:
            return
        item = self.items[key]
        self._answering.add(key)
        try:
            await self._answer_from_phone(key, item, int(number), choice, text.strip())
        except PROBLEMS as err:
            _LOGGER.warning("The answer from a phone did not arrive: %s", err)
            if self.items.get(key) is item:
                await self.news.send(item["title"], say(await self._language(item), "not_sent_phone"))
                await self._notify_again(key, item)
        finally:
            self._answering.discard(key)
            self._save()
            await self._clear_phones()

    async def _answer_from_phone(self, key: str, item: Item, number: int, choice: str, text: str) -> None:
        request = await self._still_open(key, item)
        if request is None:
            self._drop(key)
            return
        if number != answered(request):
            return  # An old notification, about a question that is answered.
        if choice != "say":
            options = labels_of(current_question(request))
            text = options[int(choice)] if int(choice) < len(options) else ""
        if not text:
            await self._notify_again(key, item)
            return
        language = await self._language(item)
        if item["voice"]:
            task = self._task(key, item)
            following = await self.tasks.give_answer(task, text, language, typed=True) if task else None
        else:
            following = take_answer(item, text, language, typed=True)
            if following is None:
                await self._respond(key, item, item.pop("given"))
        if following is None:
            self._drop(key)
            return
        self._ask_later(item)  # Not aloud at the same time.
        await self._notify_again(key, item)

    # -------------------------------------------------------------------- aloud

    async def ask_due(self) -> None:
        """Ask what is due at one place. The rest comes at the next look."""
        due = self._due()
        if not self.settings.ask_aloud:
            silent = {key: item for key, item in due.items() if not item["voice"]}
            await self._notify(silent)
            due = {key: item for key, item in due.items() if key not in silent}
        if not due:
            return
        if not await self.news.may_speak():
            await self._notify(due)
            return
        place, group = await self._first_place(due)
        if place:
            try:
                await self._talk(place, group)
            except PROBLEMS as err:
                _LOGGER.warning("Could not go on with a question: %s", err)
                for item in group.values():
                    self._ask_later(item)
        self._save()
        if len(group) < len(due):
            self._wake.set()

    def _due(self) -> dict[str, Item]:
        now = time.time()
        due = {}
        for key, item in self.items.items():
            task = self._task(key, item)
            in_conversation = task is not None and self.tasks.listening(task)
            if item["due"] <= now and not item.get("dropped") and not in_conversation:
                due[key] = item
        return due

    async def _first_place(self, due: dict[str, Item]) -> tuple[str | None, dict[str, Item]]:
        """The first satellite something can be asked at, with all that is asked there."""
        chosen: str | None = None
        group: dict[str, Item] = {}
        for key, item in due.items():
            own = (item.get("satellite"), item.get("device")) if item["voice"] else ()
            place = await self.news.place(*own, self.settings.ask_satellite)
            if place is None:
                await self._notify({key: item}, aloud=True)
                self._ask_later(item)
            elif chosen in (None, place):
                chosen = place
                group[key] = item
        return chosen, group

    async def _talk(self, place: str, group: dict[str, Item]) -> None:
        """One conversation: may I ask, the questions, and when to come back for what is left."""
        language = await self._language(next(iter(group.values())))
        verdict, minutes, answer = await self._may_i(place, group, language)
        left = list(group.items())
        if verdict == "yes":
            stopped, left = await self._ask_all(place, left)
            if stopped is None:
                return
            minutes = stopped[1]
            # Someone who said nothing is probably gone, so don't talk to them.
            answer = minutes is not None
        elif verdict == "screen":
            for _, item in left:
                item["dropped"] = True
            await self.news.say(place, say(language, "on_screen"))
            return
        for _, item in left:
            self._ask_later(item, minutes)
        if answer:
            await self.news.say(place, say(language, "later", minutes=minutes or self.settings.ask_again))

    async def _may_i(self, place: str, group: dict[str, Item], language: str | None) -> tuple[str, int | None, bool]:
        """Ask whether it may ask, and send the questions to the phones meanwhile.

        Returns the two parts of the verdict, and whether anything was said at all.
        """
        titles = [item["title"] for item in group.values()]
        sentence = "may_i_one" if len(titles) == 1 else "may_i_more"
        named = listing(titles, say(language, "and"))
        said, _ = await asyncio.gather(
            self.news.ask(place, say(language, sentence, titles=named, count=len(titles))), self._notify(group)
        )
        return *understanding.permission(said or ""), bool(said)

    async def _ask_all(
        self, place: str, group: list[tuple[str, Item]]
    ) -> tuple[Verdict | None, list[tuple[str, Item]]]:
        """Go through the requests. Returns why it stopped, or None, and which ones are left."""
        for number, (key, item) in enumerate(group):
            verdict = await self._ask_one(place, key, item, named=len(group) > 1)
            if verdict is None:
                self._drop(key)
            elif verdict[0] == "screen":
                item["dropped"] = True
            else:
                return verdict, group[number:]
        return None, []

    async def _ask_one(self, place: str, key: str, item: Item, named: bool) -> Verdict | None:
        """Ask one request's questions. ``named``: say which thread it is about. None: that request is finished."""
        language = await self._language(item)
        first_key = key
        request = await self._still_open(key, item)
        if request is None:
            return None
        request.pop("heard", None)
        text = question_text(current_question(request), language)
        if named:
            text = say(language, "about", title=item["title"], question=text)
        while True:
            if task := self._task(key, item):
                task.asked_at = item["asked"] = time.time()
            number = answered(request)
            said = await self.news.ask(place, text)
            if self.items.get(key) is not item and key == first_key:
                return None  # Answered on a phone meanwhile.
            if answered(request) != number:
                # The phone answered this one, but not the next.
                text = question_text(current_question(request), language)
                continue
            if not said:
                return "no", None
            if understanding.option_for(current_question(request), said) is None:
                if later := understanding.postponed(said):
                    return later
            try:
                if item["voice"]:
                    following = await self._answer_task(place, key, item, said, language)
                else:
                    following = await self._answer_thread(place, key, item, said, language)
            except PROBLEMS as err:
                _LOGGER.warning("The answer did not arrive: %s", err)
                await self.news.say(place, say(language, "not_sent"))
                return "no", None
            if following is None:
                return None
            text, request, key = following

    async def _answer_task(self, place: str, key: str, item: Item, said: str, language: str | None) -> Following | None:
        task = self._task(key, item)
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
    ) -> Following | None:
        following = take_answer(item, said, language)
        if following is not None:
            return following, item, key
        answers = item.pop("given")
        if await self._still_open(key, item) is None:
            return None
        await self._respond(key, item, answers)
        await self.news.say(place, say(language, "answered"))
        return None

    async def _respond(self, key: str, item: Item, answers: dict[str, Any]) -> None:
        machine = self.machine()
        if machine is None:
            raise NotSignedIn
        await machine.call(
            "t3_pending_request",
            {"action": "respond", "threadId": item["thread"], "requestId": key, "answers": answers},
        )
