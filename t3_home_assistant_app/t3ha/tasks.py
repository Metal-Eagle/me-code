"""Turns what was said into T3 Code threads, and follows them to the end.

A task goes like this: ``handle`` starts a thread (``_launch``) and gives it a moment (``_wait``).
Meanwhile ``_watch`` follows it in the background, and sets ``Task.status``. When it ends after
that moment, ``report`` tells the news.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from . import speech, understanding
from .background import Jobs, cancel
from .catalog import Catalog
from .client import T3_PROBLEMS, Client
from .news import News
from .questions import Request, current_question, question_text, take_answer
from .sentences import AGENT_NOTE, say
from .settings import Settings, Store

_LOGGER = logging.getLogger(__name__)

ENDED = {"completed", "failed", "interrupted", "cancelled", "rolled_back"}
"""How T3 Code says a run ended. The app adds "lost"."""
KEEP = 50
"""Finished tasks remembered, for "go on with the last one" and the page."""
GIVE_UP = 24 * 3600
"""Seconds a machine may be away before a task on it is given up."""
ANSWER_WINDOW = 180
"""Seconds after a question in which a new conversation can be its answer."""
AT_ONCE = 5
"""A run that ends this soon after its first message was read aloud had nothing more to say."""
LOOK_EARLY = 3
"""Seconds before the last moment to look for the agent's first message. Someone who set a long wait wants the answer."""


@dataclass
class Task:
    """A thread that was started by voice, by the action or on the page. Kept in tasks.json."""

    thread: str
    run: str
    machine: str
    title: str
    language: str | None = None
    conversation: str | None = None
    device: str | None = None
    satellite: str | None = None
    status: str = "running"
    """running, question, approval, or how it ended."""
    answer: str = ""
    opening: str = ""
    """The agent's first message, when that was said while it goes on."""
    opened_at: float = 0.0
    question: Request | None = None
    asked_at: float = 0.0
    """When its question was last asked aloud. 0: not yet."""
    told_approval: bool = False
    """The user knows that it waits for an approval."""
    started: float = field(default_factory=time.time)
    changed: float = field(default_factory=time.time)

    @property
    def open(self) -> bool:
        return self.status in ("running", "question", "approval")

    @property
    def where(self) -> dict[str, str]:
        """How T3 Code's tools are told which thread it is."""
        return {"environmentId": self.machine, "threadId": self.thread}


@dataclass(frozen=True)
class Origin:
    """Where something was said, as far as Home Assistant told."""

    conversation: str | None = None
    device: str | None = None
    satellite: str | None = None
    language: str | None = None


@dataclass
class Reply:
    text: str
    listen: bool = False
    """The user can say something back at once."""


class Tasks:
    def __init__(self, client: Client, settings: Settings, news: News, store: Store) -> None:
        self.client = client
        self.settings = settings
        self.news = news
        self.access = "auto"
        """What the link allows, set when the link is known."""
        self.catalog = Catalog(client, settings)
        self.tasks: list[Task] = []
        self._store = store
        self._followers: dict[str, asyncio.Task[None]] = {}
        self._events: dict[str, asyncio.Event] = {}
        """Set when a thread's task changed. Both by thread."""
        self._listening: set[str] = set()
        """Threads someone is waiting for at a satellite right now."""
        self.on_question: Callable[[], None] = lambda: None
        """Called when a task has a question and nobody is waiting for it."""
        self.missed: Callable[[str | None], Awaitable[str]] | None = None
        """What to say to "What did I miss?"."""
        self._news_jobs = Jobs()
        known = {f.name for f in fields(Task)}
        for saved in store.load([]):
            try:
                self.tasks.append(Task(**{k: v for k, v in saved.items() if k in known}))
            except TypeError:
                continue

    # ---------------------------------------------------------------- state

    def resume(self) -> None:
        """Follow what was still running when the app stopped."""
        for task in self.tasks:
            if task.open:
                self._follow(task)

    async def close(self) -> None:
        await cancel(*self._followers.values())
        await self._news_jobs.cancel()
        self._save()

    @property
    def busy(self) -> list[Task]:
        return [task for task in self.tasks if task.open]

    def listening(self, task: Task) -> bool:
        """Someone is waiting for this task at a satellite right now."""
        return task.thread in self._listening

    def forget_machine(self) -> None:
        """The link is gone: nothing on it can be followed any more."""
        for job in self._followers.values():
            job.cancel()
        self.tasks.clear()
        self.catalog.forget()
        self._save()

    def _save(self) -> None:
        ended = [task for task in self.tasks if not task.open]
        for old in sorted(ended, key=lambda task: task.changed)[: max(0, len(ended) - KEEP)]:
            self.tasks.remove(old)
        self._store.save([asdict(task) for task in self.tasks])

    # -------------------------------------------------------------- request

    async def handle(
        self,
        text: str,
        conversation: str | None = None,
        device: str | None = None,
        satellite: str | None = None,
        language: str | None = None,
    ) -> Reply:
        """Answer one sentence. Always gives something to say."""
        text = text.strip()
        origin = Origin(conversation, device, satellite, language)
        if not understanding.plain(text):
            return Reply(say(language, "nothing"))
        if not self.settings.machine:
            return Reply(say(language, "not_linked"))
        try:
            return await self._handle(text, origin)
        except T3_PROBLEMS as err:
            _LOGGER.warning("Request failed: %s", err)
            if not await self._reachable():
                return Reply(say(language, "unreachable"))
            return Reply(say(language, "refused", reason=speech.spoken(str(err))[:200]))

    async def _handle(self, text: str, origin: Origin) -> Reply:
        began, language = asyncio.get_running_loop().time(), origin.language
        task = self._in_conversation(origin.conversation)
        if understanding.is_stop(text):
            return await self._stop(task, language)
        if understanding.is_status(text):
            return self._status(language)
        if self.missed and understanding.is_missed(text):
            return Reply(await self.missed(language))
        asked = task if task and task.status == "question" else self._just_asked(origin)
        if asked is not None:
            asked.conversation = origin.conversation or asked.conversation
            return await self.answer(asked, text, language)
        if again := understanding.AGAIN.match(text):
            task = max(self.tasks, key=lambda one: one.changed, default=None)
            if task is None:
                return Reply(say(language, "nothing_before"))
            text = again[1].strip() or "Continue."
        if task is not None:
            await self._send(task, text)
        else:
            task = await self._launch(text)
        task.conversation, task.device, task.satellite = origin.conversation, origin.device, origin.satellite
        task.language = language
        self._save()
        return await self._wait(task, language, began)

    def _in_conversation(self, conversation: str | None) -> Task | None:
        if not conversation:
            return None
        return next((task for task in reversed(self.tasks) if task.conversation == conversation), None)

    def _just_asked(self, origin: Origin) -> Task | None:
        """A question asked a moment ago where this was said. Its answer is a new conversation."""
        if self._in_conversation(origin.conversation) is not None:
            return None
        for task in reversed(self.tasks):
            here = (origin.satellite and task.satellite == origin.satellite) or (
                origin.device and task.device == origin.device
            )
            if task.status == "question" and here and time.time() - task.asked_at < ANSWER_WINDOW:
                return task
        return None

    async def _launch(self, text: str) -> Task:
        machine = self.settings.machine
        projects, model = await asyncio.gather(self.catalog.projects(), self.catalog.model_selection())
        project, request = understanding.pick_project(text, projects)
        project = project or self.settings.project
        title = speech.title_of_request(request)
        arguments: dict[str, Any] = {
            "environmentId": machine,
            "title": title,
            "message": f"{AGENT_NOTE}\n\n{request}",
            "runtimeMode": self.access,
            "clientRequestId": str(uuid.uuid4()),
            "modelSelection": model,
        }
        arguments.update({"projectId": project} if project else {"scratch": True})
        started = await self.client.call("t3_thread_launch", arguments)
        task = Task(thread=started["threadId"], run=started["runId"] or "", machine=machine, title=title)
        self.tasks.append(task)
        self._save()
        self._follow(task)
        return task

    async def _send(self, task: Task, text: str) -> None:
        sent = await self.client.call("t3_thread_send", {**task.where, "message": f"{AGENT_NOTE}\n\n{text}"})
        task.run, task.status, task.answer, task.question = sent["runId"], "running", "", None
        task.told_approval, task.opening = False, ""
        task.changed = time.time()
        self._follow(task)

    async def _stop(self, task: Task | None, language: str | None) -> Reply:
        if task is None or not task.open:
            task = max(self.busy, key=lambda one: one.changed, default=None)
        if task is None:
            return Reply(say(language, "idle"))
        await self.client.call("t3_thread_interrupt", task.where)
        if job := self._followers.pop(task.thread, None):
            job.cancel()
        self._end(task, "interrupted")
        return Reply(say(language, "stopped", title=task.title))

    async def stop_last(self, language: str | None) -> tuple[bool, str]:
        """For a button: whether anything was stopped, and what to say."""
        if not self.busy:
            return False, say(language, "idle")
        try:
            return True, (await self._stop(None, language)).text
        except T3_PROBLEMS as err:
            _LOGGER.warning("Could not stop a task: %s", err)
            return False, say(language, "refused", reason=speech.spoken(str(err))[:200])

    def _status(self, language: str | None) -> Reply:
        titles = [task.title for task in self.busy]
        if not titles:
            return Reply(say(language, "idle"))
        key = "busy_one" if len(titles) == 1 else "busy_more"
        both = speech.listing(titles, say(language, "and"))
        return Reply(say(language, key, count=len(titles), titles=both))

    # ------------------------------------------------------------- question

    async def answer(self, task: Task, text: str, language: str | None) -> Reply:
        """Take an answer. T3 Code wants all questions of a request answered at once."""
        began = asyncio.get_running_loop().time()
        following = await self.give_answer(task, text, language)
        if following is not None:
            return Reply(following, listen=True)
        reply = await self._wait(task, language, began)
        if task.status == "running":
            return Reply(say(language, "answered"))
        return reply

    async def give_answer(self, task: Task, text: str, language: str | None, typed: bool = False) -> str | None:
        """Take an answer, and send it when it is the last one. Returns what to ask next, if anything."""
        assert task.question is not None
        following = take_answer(task.question, text, language, typed)
        if following is not None:
            task.asked_at = time.time()
            self._save()
            return following
        given = task.question["given"]
        try:
            await self.client.call(
                "t3_pending_request",
                {**task.where, "action": "respond", "requestId": task.question["requestId"], "answers": given},
            )
        except T3_PROBLEMS:
            given.clear()
            raise
        task.status, task.question, task.changed = "running", None, time.time()
        self._save()
        self._follow(task)
        return None

    # --------------------------------------------------------------- reply

    async def _wait(self, task: Task, language: str | None, began: float) -> Reply:
        """Give the task a moment, and say how far it is. ``began``: when the request came in."""
        self._listening.add(task.thread)
        try:
            opening = await self._wait_for_change(task, began)
        finally:
            self._listening.discard(task.thread)
        if task.status == "question" and task.question:
            task.asked_at = time.time()
            return Reply(question_text(current_question(task.question), language), listen=True)
        if task.status == "approval":
            task.told_approval = True
            return Reply(say(language, "needs_approval", title=task.title))
        if task.status == "running":
            if said := speech.spoken(opening, language):
                task.opening, task.opened_at = opening, time.time()
                self._save()
                return Reply(said)
            return Reply(say(language, "working"))
        text, _ = result_text(task, language)
        return Reply(text, listen=task.status == "completed" and text.endswith("?"))

    async def _wait_for_change(self, task: Task, began: float) -> str:
        """Until the task does not just run any more, or it is time to say something.

        Returns the agent's first message, when that is what there is to say.
        """
        loop, limit = asyncio.get_running_loop(), self.settings.reply_seconds
        event = self._events.setdefault(task.thread, asyncio.Event())
        last_look = began + limit * 0.8
        next_look = max(began + limit * 0.2, last_look - LOOK_EARLY)
        before = ""
        while task.status == "running":
            event.clear()
            try:
                async with asyncio.timeout_at(next_look):
                    await event.wait()
            except TimeoutError:
                found = await self._opening(task, began + limit)
                # Seen for the first time, it may be the whole answer. Then the run ends before the next look.
                if next_look >= last_look or (found and found == before):
                    return found
                before = found
                next_look = min(last_look, loop.time() + limit * 0.1)
        return ""

    async def _opening(self, task: Task, until: float) -> str:
        """What the agent says it is going to do, if it already did. Never keeps anyone waiting."""
        try:
            async with asyncio.timeout_at(until):
                items = await self._messages(task)
        except (TimeoutError, *T3_PROBLEMS):
            return ""
        asked = max((item["position"] for item in items if item.get("type") == "user_message"), default=-1)
        said = [
            item
            for item in items
            if item.get("type") == "assistant_message"
            and item.get("runId") == task.run
            and item.get("status") == "completed"
            and item["position"] > asked
        ]
        text = min(said, key=lambda item: item["position"]).get("text", "") if said else ""
        return text if len(text) <= speech.MAX_OPENING else ""

    # --------------------------------------------------------------- follow

    def _follow(self, task: Task) -> None:
        job = self._followers.get(task.thread)
        if job is not None and not job.done():
            job.cancel()
        self._events.setdefault(task.thread, asyncio.Event())
        self._followers[task.thread] = asyncio.create_task(self._watch(task))

    async def _watch(self, task: Task) -> None:
        """Until the run ends. Waiting alone does not show questions or approvals, so look for those too."""
        begun = last_seen = time.time()
        while True:
            fresh = time.time() - begun < 60
            wanted = {**task.where, "timeoutMs": 2000 if fresh else 10000}
            if task.run:
                wanted["runId"] = task.run
            try:
                waited = await self.client.call("t3_thread_wait", wanted)
                if waited["status"] in ENDED:
                    if waited["status"] == "completed":
                        task.answer = await self._last_message(task)
                    self._end(task, waited["status"])
                    self.report(task)
                    return
                if not waited.get("timedOut"):
                    await asyncio.sleep(1)
                await self._look_for_requests(task)
                last_seen = time.time()
            except T3_PROBLEMS as err:
                _LOGGER.info("Can't follow %r right now: %s", task.title, err)
                if time.time() - last_seen > GIVE_UP:
                    self._end(task, "lost")
                    self.report(task)
                    return
                await asyncio.sleep(2 if fresh else 30)

    async def _look_for_requests(self, task: Task) -> None:
        """Whether the agent waits for an answer or an approval."""
        thread = (await self.client.call("t3_thread_read", {**task.where, "limit": 1}))["thread"]
        if questions := thread.get("pendingQuestionRequestIds"):
            await self._found_question(task, questions[0])
        elif thread.get("pendingRequestCount"):
            self._found_approval(task)
        elif task.status != "running":
            # Answered or approved in T3 Code itself.
            task.question, task.told_approval = None, False
            self._change(task, "running")

    async def _found_question(self, task: Task, request_id: str) -> None:
        if task.question and task.question["requestId"] == request_id:
            return
        request = await self.client.call(
            "t3_pending_request", {**task.where, "action": "read", "requestId": request_id}
        )
        if not request.get("questions"):
            return
        task.question = {"requestId": request_id, "questions": request["questions"]}
        task.asked_at = 0.0
        self._change(task, "question")
        if not self.listening(task):
            self.on_question()

    def _found_approval(self, task: Task) -> None:
        if task.status == "approval":
            return
        self._change(task, "approval")
        if not self.listening(task) and not task.told_approval:
            task.told_approval = True
            self.tell(task, "title_approval", say(task.language, "needs_approval", title=task.title))

    async def _messages(self, task: Task) -> list[dict[str, Any]]:
        """The newest messages, of the last run."""
        read = await self.client.call("t3_thread_read", {**task.where, "limit": 20, "runLimit": 1})
        return read.get("items", [])

    async def _last_message(self, task: Task) -> str:
        said = [
            item for item in await self._messages(task) if item.get("type") == "assistant_message" and item.get("text")
        ]
        of_run = [item for item in said if item.get("runId") == task.run]
        return max(of_run or said, key=lambda item: item["position"])["text"] if said else ""

    def _change(self, task: Task, status: str) -> None:
        task.status, task.changed = status, time.time()
        self._save()
        self._events.setdefault(task.thread, asyncio.Event()).set()

    def _end(self, task: Task, status: str) -> None:
        task.question = None
        self._change(task, status)

    # --------------------------------------------------------------- report

    def report(self, task: Task) -> None:
        """Tell how a task ended, unless someone hears it already."""
        if self.listening(task):
            return
        if task.status == "completed" and task.opening and task.answer == task.opening:
            if task.changed - task.opened_at < AT_ONCE:
                return  # It was the answer, and it was just said.
            task.answer = ""
        text, title = result_text(task, task.language)
        if task.status == "completed":
            text = f"{say(task.language, 'done', title=task.title)} {text}" if task.answer else text
        self.tell(task, title, text)

    def tell(self, task: Task, title: str, text: str) -> None:
        """``title``: the key of a fixed sentence."""
        heading = f"{say(task.language, title)}: {task.title}"
        self._news_jobs.start(self.news.tell(heading, text, task.satellite))

    async def _reachable(self) -> bool:
        try:
            links = (await self.client.call("t3_environment_links"))["links"]
        except T3_PROBLEMS:
            return False
        return any(link["environmentId"] == self.settings.machine and link["status"] == "reachable" for link in links)


def result_text(task: Task, language: str | None) -> tuple[str, str]:
    """What to say about a task that ended, and the heading for a notification."""
    if task.status == "completed":
        return speech.spoken(task.answer, language) or say(language, "done", title=task.title), "title_done"
    key = {"interrupted": "was_stopped", "cancelled": "was_stopped", "lost": "lost"}.get(task.status, "failed")
    return say(language, key, title=task.title), "title_failed"
