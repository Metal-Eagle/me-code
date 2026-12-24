"""Turns what was said into T3 Code threads, and follows them to the end."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from . import speech
from .client import Client, ToolProblem
from .news import News
from .runtime import RuntimeProblem
from .settings import Settings, Store

_LOGGER = logging.getLogger(__name__)

ENDED = {"completed", "failed", "interrupted", "cancelled", "rolled_back"}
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
PROBLEMS = (ToolProblem, RuntimeProblem)


@dataclass
class Task:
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
    question: dict[str, Any] | None = None
    """T3 Code's request: requestId and questions. ``given`` collects the answers."""
    asked_at: float = 0.0
    told_approval: bool = False
    started: float = field(default_factory=time.time)
    changed: float = field(default_factory=time.time)

    @property
    def open(self) -> bool:
        return self.status in ("running", "question", "approval")


@dataclass
class Reply:
    text: str
    listen: bool = False


class Tasks:
    def __init__(self, client: Client, settings: Settings, news: News, store: Store) -> None:
        self.client = client
        self.settings = settings
        self.news = news
        self.access = "auto"
        """What the link allows, set when the link is known."""
        self.tasks: list[Task] = []
        self._store = store
        self._followers: dict[str, asyncio.Task[None]] = {}
        self._events: dict[str, asyncio.Event] = {}
        self._listening: set[str] = set()
        """Threads someone is waiting for at a satellite right now."""
        self.on_question: Callable[[], None] = lambda: None
        """Called when a task has a question and nobody is waiting for it."""
        self.missed: Callable[[str | None], Awaitable[str]] | None = None
        """What to say to "What did I miss?"."""
        self._background: set[asyncio.Task[Any]] = set()
        self._projects: tuple[float, str, dict[str, str]] = (0.0, "", {})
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
        jobs = [*self._followers.values(), *self._background]
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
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
        self._projects = (0.0, "", {})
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
        if not speech.plain(text):
            return Reply(speech.say(language, "nothing"))
        if not self.settings.machine:
            return Reply(speech.say(language, "not_linked"))
        try:
            return await self._handle(text, conversation, device, satellite, language)
        except PROBLEMS as err:
            _LOGGER.warning("Request failed: %s", err)
            if not await self._reachable():
                return Reply(speech.say(language, "unreachable"))
            return Reply(speech.say(language, "refused", reason=speech.spoken(str(err))[:200]))

    async def _handle(
        self, text: str, conversation: str | None, device: str | None, satellite: str | None, language: str | None
    ) -> Reply:
        began = asyncio.get_running_loop().time()
        task = self._in_conversation(conversation)
        if speech.is_stop(text):
            return await self._stop(task, language)
        if speech.is_status(text):
            return self._status(language)
        if self.missed and speech.is_missed(text):
            return Reply(await self.missed(language))
        asked = task if task and task.status == "question" else self._just_asked(conversation, device, satellite)
        if asked is not None:
            asked.conversation = conversation or asked.conversation
            return await self.answer(asked, text, language)
        if again := speech.AGAIN.match(text):
            task = max(self.tasks, key=lambda one: one.changed, default=None)
            if task is None:
                return Reply(speech.say(language, "nothing_before"))
            text = again[1].strip() or "Continue."
        if task is not None:
            await self._send(task, text)
        else:
            task = await self._launch(text)
        task.conversation, task.device, task.satellite = conversation, device, satellite
        task.language = language
        self._save()
        return await self._wait(task, language, began)

    def _in_conversation(self, conversation: str | None) -> Task | None:
        if not conversation:
            return None
        return next((task for task in reversed(self.tasks) if task.conversation == conversation), None)

    def _just_asked(self, conversation: str | None, device: str | None, satellite: str | None) -> Task | None:
        """A question asked a moment ago where this was said. Its answer is a new conversation."""
        if self._in_conversation(conversation) is not None or not (device or satellite):
            return None
        for task in reversed(self.tasks):
            here = (satellite and task.satellite == satellite) or (device and task.device == device)
            if task.status == "question" and here and time.time() - task.asked_at < ANSWER_WINDOW:
                return task
        return None

    async def _launch(self, text: str) -> Task:
        machine = self.settings.machine
        projects, model = await asyncio.gather(self.projects(), self.model())
        project, request = speech.pick_project(text, projects)
        project = project or self.settings.project
        title = speech.title_of(request)
        arguments: dict[str, Any] = {
            "environmentId": machine,
            "title": title,
            "message": f"{speech.NOTE}\n\n{request}",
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
        sent = await self.client.call(
            "t3_thread_send",
            {"environmentId": task.machine, "threadId": task.thread, "message": f"{speech.NOTE}\n\n{text}"},
        )
        task.run, task.status, task.answer, task.question = sent["runId"], "running", "", None
        task.told_approval, task.opening = False, ""
        task.changed = time.time()
        self._follow(task)

    async def _stop(self, task: Task | None, language: str | None) -> Reply:
        if task is None or not task.open:
            task = max(self.busy, key=lambda one: one.changed, default=None)
        if task is None:
            return Reply(speech.say(language, "idle"))
        await self.client.call("t3_thread_interrupt", {"environmentId": task.machine, "threadId": task.thread})
        if job := self._followers.pop(task.thread, None):
            job.cancel()
        self._end(task, "interrupted")
        return Reply(speech.say(language, "stopped", title=task.title))

    async def stop_last(self, language: str | None) -> tuple[bool, str]:
        """For a button: whether anything was stopped, and what to say."""
        if not self.busy:
            return False, speech.say(language, "idle")
        try:
            return True, (await self._stop(None, language)).text
        except PROBLEMS as err:
            _LOGGER.warning("Could not stop a task: %s", err)
            return False, speech.say(language, "refused", reason=speech.spoken(str(err))[:200])

    def _status(self, language: str | None) -> Reply:
        titles = [task.title for task in self.busy]
        if not titles:
            return Reply(speech.say(language, "idle"))
        key = "busy_one" if len(titles) == 1 else "busy_more"
        both = speech.listing(titles, speech.say(language, "and"))
        return Reply(speech.say(language, key, count=len(titles), titles=both))

    # ------------------------------------------------------------- question

    async def answer(self, task: Task, text: str, language: str | None) -> Reply:
        """Take an answer. T3 Code wants all questions of a request answered at once."""
        began = asyncio.get_running_loop().time()
        following = await self.give(task, text, language)
        if following is not None:
            return Reply(following, listen=True)
        reply = await self._wait(task, language, began)
        if task.status == "running":
            return Reply(speech.say(language, "answered"))
        return reply

    async def give(self, task: Task, text: str, language: str | None, typed: bool = False) -> str | None:
        """Take an answer, and send it when it is the last one. Returns what to ask next, if anything."""
        assert task.question is not None
        following = take(task.question, text, language, typed)
        if following is not None:
            task.asked_at = time.time()
            self._save()
            return following
        given = task.question["given"]
        try:
            await self.client.call(
                "t3_pending_request",
                {
                    "action": "respond",
                    "environmentId": task.machine,
                    "threadId": task.thread,
                    "requestId": task.question["requestId"],
                    "answers": given,
                },
            )
        except PROBLEMS:
            given.clear()
            raise
        task.status, task.question, task.changed = "running", None, time.time()
        self._save()
        self._follow(task)
        return None

    async def _wait(self, task: Task, language: str | None, began: float) -> Reply:
        """Give the task a moment, and say how far it is. ``began``: when the request came in."""
        limit = self.settings.reply_seconds
        opening = before = ""
        event = self._events.setdefault(task.thread, asyncio.Event())
        self._listening.add(task.thread)
        try:
            # Still listening here, so a task that ends meanwhile is answered below.
            last = began + limit * 0.8
            look_at = max(began + limit * 0.2, last - LOOK_EARLY)
            while task.status == "running":
                event.clear()
                try:
                    async with asyncio.timeout_at(look_at):
                        await event.wait()
                except TimeoutError:
                    found = await self._opening(task, began + limit)
                    # Seen for the first time, it may be the whole answer. Then the run ends before the next look.
                    if look_at >= last or (found and found == before):
                        opening = found
                        break
                    before = found
                    look_at = min(last, asyncio.get_running_loop().time() + limit * 0.1)
        finally:
            self._listening.discard(task.thread)
        if task.status == "question" and task.question:
            task.asked_at = time.time()
            return Reply(question_text(task.question["questions"][0], language), listen=True)
        if task.status == "approval":
            task.told_approval = True
            return Reply(speech.say(language, "needs_approval", title=task.title))
        if task.status == "running":
            if said := speech.spoken(opening, language):
                task.opening, task.opened_at = opening, time.time()
                self._save()
                return Reply(said)
            return Reply(speech.say(language, "working"))
        text, _ = result_text(task, language)
        return Reply(text, listen=task.status == "completed" and text.endswith("?"))

    async def _opening(self, task: Task, until: float) -> str:
        """What the agent says it is going to do, if it already did. Never keeps anyone waiting."""
        try:
            async with asyncio.timeout_at(until):
                items = await self._messages(task)
        except (TimeoutError, *PROBLEMS):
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
        """Until the run ends. Waiting alone does not show questions or approvals, so look too."""
        begun = last_seen = time.time()
        where = {"environmentId": task.machine, "threadId": task.thread}
        while True:
            fresh = time.time() - begun < 60
            try:
                waited = await self.client.call(
                    "t3_thread_wait",
                    {**where, **({"runId": task.run} if task.run else {}), "timeoutMs": 2000 if fresh else 10000},
                )
                if waited["status"] in ENDED:
                    if waited["status"] == "completed":
                        task.answer = await self._last_message(task)
                    self._end(task, waited["status"])
                    self.report(task)
                    return
                if not waited.get("timedOut"):
                    await asyncio.sleep(1)
                await self._look(task, where)
                last_seen = time.time()
            except PROBLEMS as err:
                _LOGGER.info("Can't follow %r right now: %s", task.title, err)
                if time.time() - last_seen > GIVE_UP:
                    self._end(task, "lost")
                    self.report(task)
                    return
                await asyncio.sleep(2 if fresh else 30)

    async def _look(self, task: Task, where: dict[str, str]) -> None:
        thread = (await self.client.call("t3_thread_read", {**where, "limit": 1}))["thread"]
        questions = thread.get("pendingQuestionRequestIds") or []
        if questions:
            if task.question and task.question["requestId"] == questions[0]:
                return
            request = await self.client.call(
                "t3_pending_request", {**where, "action": "read", "requestId": questions[0]}
            )
            if request.get("questions"):
                task.question = {"requestId": questions[0], "questions": request["questions"]}
                task.asked_at = 0.0
                self._change(task, "question")
                if task.thread not in self._listening:
                    self.on_question()
        elif thread.get("pendingRequestCount"):
            if task.status != "approval":
                self._change(task, "approval")
                if task.thread not in self._listening and not task.told_approval:
                    task.told_approval = True
                    self.tell(task, "title_approval", speech.say(task.language, "needs_approval", title=task.title))
        elif task.status != "running":
            # Answered or approved in T3 Code itself.
            task.question, task.told_approval = None, False
            self._change(task, "running")

    async def _messages(self, task: Task) -> list[dict[str, Any]]:
        read = await self.client.call(
            "t3_thread_read", {"environmentId": task.machine, "threadId": task.thread, "limit": 20, "runLimit": 1}
        )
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

    def report(self, task: Task) -> None:
        if task.thread in self._listening:
            return
        if task.status == "completed" and task.opening and task.answer == task.opening:
            if task.changed - task.opened_at < AT_ONCE:
                return  # It was the answer, and it was just said.
            task.answer = ""
        text, title = result_text(task, task.language)
        if task.status == "completed":
            text = f"{speech.say(task.language, 'done', title=task.title)} {text}" if task.answer else text
        self.tell(task, title, text)

    def tell(self, task: Task, title: str, text: str) -> None:
        heading = f"{speech.say(task.language, title)}: {task.title}"
        self._spawn(self.news.tell(heading, text, task.satellite))

    def _spawn(self, work: Any) -> None:
        job = asyncio.create_task(work)
        self._background.add(job)
        job.add_done_callback(self._background.discard)

    # -------------------------------------------------------------- choices

    async def _reachable(self) -> bool:
        try:
            links = (await self.client.call("t3_environment_links"))["links"]
        except PROBLEMS:
            return False
        return any(link["environmentId"] == self.settings.machine and link["status"] == "reachable" for link in links)

    async def projects(self) -> dict[str, str]:
        """The machine's projects, id -> title. Kept for a minute."""
        at, machine, known = self._projects
        if machine == self.settings.machine and time.time() - at < 60:
            return known
        found: dict[str, str] = {}
        cursor: int | None = None
        for _ in range(20):
            page = await self.client.call(
                "t3_project_list",
                {
                    "environmentId": self.settings.machine,
                    "limit": 100,
                    **({} if cursor is None else {"cursor": cursor}),
                },
            )
            found.update({p["id"]: p["title"] for p in page["projects"] if not p.get("archivedAt")})
            cursor = page.get("nextCursor")
            if cursor is None:
                break
        self._projects = (time.time(), self.settings.machine, found)
        return found

    async def models(self) -> list[dict[str, Any]]:
        """The providers on the machine that can take work, with their models."""
        found = await self.client.call("orchestrator_capabilities", {"environmentId": self.settings.machine})
        return [
            {
                "id": provider["providerInstanceId"],
                "name": provider.get("displayName") or provider["providerInstanceId"],
                "models": [
                    {
                        "id": model["id"],
                        "name": model.get("label") or model["id"],
                        "efforts": next(
                            (
                                o["values"]
                                for o in model.get("options") or []
                                if o["id"] in ("effort", "reasoningEffort")
                            ),
                            [],
                        ),
                        "effort_id": next(
                            (o["id"] for o in model.get("options") or [] if o["id"] in ("effort", "reasoningEffort")),
                            "",
                        ),
                    }
                    for model in provider["models"]
                ],
            }
            for provider in found["providers"]
            if provider.get("canRunChildTask") and provider["models"]
        ]

    async def model(self) -> dict[str, Any]:
        """The chosen model; without a choice the first Sonnet, else the first model there is."""
        providers = await self.models()
        everything = [(provider, model) for provider in providers for model in provider["models"]]
        chosen = [(p, m) for p, m in everything if p["id"] == self.settings.provider and m["id"] == self.settings.model]
        usual = [(p, m) for p, m in everything if re.search("sonnet", m["id"])]
        if not everything:
            raise ToolProblem("No signed-in agent on that machine.")
        provider, model = (chosen or usual or everything)[0]
        selection: dict[str, Any] = {"instanceId": provider["id"], "model": model["id"]}
        if self.settings.effort in model["efforts"]:
            selection["options"] = {model["effort_id"]: self.settings.effort}
        return selection


def take(request: dict[str, Any], text: str, language: str | None, typed: bool = False) -> str | None:
    """Put what was said in ``request["given"]``. Returns what to ask next, or None when all is answered.

    Words that are none of the options are said back once, as they may have been misheard. ``typed`` ones are not.
    """
    questions, given = request["questions"], request.setdefault("given", {})
    current = questions[len(given)]
    heard = request.pop("heard", None)
    answer = speech.option_for(current, text)
    if typed:
        pass
    elif heard is not None:
        verdict = speech.agreed(text)
        rest = re.sub(r"^\W*(no|nee)\b[\s,.]*", "", text, flags=re.I)
        if verdict is True:
            answer = speech.own_words(current, heard)
        elif verdict is False:
            answer = speech.option_for(current, rest) if rest else None
            if answer is None:
                return question_text(current, language)
    elif answer is None and current.get("options"):
        request["heard"] = text
        return speech.say(language, "heard", answer=text.strip(" .!?"))
    given[current["id"]] = speech.own_words(current, text) if answer is None else answer
    return question_text(questions[len(given)], language) if len(given) < len(questions) else None


def question_text(question: dict[str, Any], language: str | None) -> str:
    text = speech.spoken(question.get("question") or question.get("header") or "", language)
    labels = [speech.short_label(option["label"]) for option in question.get("options") or [] if option.get("label")]
    if labels:
        options = speech.listing(labels, speech.say(language, "or"))
        text = f"{text} {speech.say(language, 'options', options=options)}"
    return text


def result_text(task: Task, language: str | None) -> tuple[str, str]:
    """What to say about a task that ended, and the heading for a notification."""
    if task.status == "completed":
        return speech.spoken(task.answer, language) or speech.say(language, "done", title=task.title), "title_done"
    key = {"interrupted": "was_stopped", "cancelled": "was_stopped", "lost": "lost"}.get(task.status, "failed")
    return speech.say(language, key, title=task.title), "title_failed"
