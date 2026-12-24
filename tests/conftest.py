"""Stand-ins for T3 Code and Home Assistant, shared by the tests."""

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "t3_home_assistant_app"))

from t3ha.asker import Asker  # noqa: E402
from t3ha.client import ToolProblem  # noqa: E402
from t3ha.settings import Settings, Store  # noqa: E402
from t3ha.tasks import Tasks  # noqa: E402

TEA = [{"id": "drink", "question": "Tea or coffee?", "options": [{"label": "Tea (Recommended)"}, {"label": "Coffee"}]}]
"""A request with one question."""
TEA_AND_MILK = [*TEA, {"id": "milk", "question": "With what?"}]


class FakeT3:
    """T3 Code's tools as far as the app uses them.

    ``script``: a word in a request -> the steps of its run, such as ("running", first message),
    ("question", questions), ("approval", "") and ("completed", last message). ``next_step`` goes to the next one.
    """

    access = "auto"

    def __init__(self):
        self.calls = []
        self.threads = {}
        self.script = {}
        self.down = False

    def forget(self):
        pass

    def of(self, tool):
        return [arguments for name, arguments in self.calls if name == tool]

    def answers(self):
        """The answers to questions that T3 Code got."""
        return [arguments["answers"] for arguments in self.of("t3_pending_request") if arguments["action"] == "respond"]

    def next_step(self, thread="t1"):
        self.threads[thread]["steps"].pop(0)

    def add_own_thread(self, name, project="p1", step="question", value=TEA):
        """A thread the user started in T3 Code itself."""
        self.threads[name] = {"run": "r", "steps": [(step, value), ("completed", "Ok.")], "project": project}

    def begin(self, thread, message):
        run = f"run{len(self.calls)}"
        steps = next((s for word, s in self.script.items() if word in message), [("completed", f"Done {thread}")])
        self.threads[thread] = {"run": run, "steps": list(steps)}
        return run

    async def call(self, tool, a=None, timeout=60):
        await asyncio.sleep(0)
        self.calls.append((tool, a))
        if self.down:
            raise ToolProblem("no answer")
        if tool == "t3_environment_links":
            return {"links": [{"environmentId": "m1", "status": "reachable", "access": "auto"}]}
        if tool == "t3_project_list":
            return {"projects": [{"id": "p1", "title": "garden-app"}], "nextCursor": None}
        if tool == "orchestrator_capabilities":
            effort = [{"id": "effort", "values": ["low", "high"]}]
            models = [{"id": "big-opus", "options": effort}, {"id": "a-sonnet", "options": effort}]
            return {"providers": [{"providerInstanceId": "agent", "canRunChildTask": True, "models": models}]}
        if tool == "t3_thread_launch":
            thread = f"t{len(self.threads) + 1}"
            return {"threadId": thread, "runId": self.begin(thread, a["message"])}
        if tool == "t3_thread_list":
            found = [
                {
                    "threadId": name,
                    "title": f"Thread {name}",
                    "projectId": one.get("project", "p0"),
                    "waitingForInput": one["steps"][0][0] in ("question", "approval"),
                }
                for name, one in self.threads.items()
            ]
            return {"threads": found}
        thread = self.threads[a["threadId"]]
        step, value = thread["steps"][0]
        if tool == "t3_thread_send":
            return {"runId": self.begin(a["threadId"], a["message"])}
        if tool == "t3_thread_wait":
            if step in ("completed", "failed"):
                return {"status": step}
            await asyncio.sleep(0.01)
            return {"status": "running", "timedOut": True}
        if tool == "t3_thread_read":
            read = {"pendingQuestionRequestIds": [f"q-{a['threadId']}"] if step == "question" else []}
            read["pendingRequestCount"] = int(step in ("question", "approval"))
            text = value if step in ("completed", "running") else ""
            message = {"type": "assistant_message", "runId": thread["run"], "status": "completed"}
            items = [{"type": "user_message", "position": 0}, {**message, "text": text, "position": 1}]
            return {"thread": read, "items": items}
        if tool == "t3_pending_request":
            if a["action"] == "respond":
                if step != "question":
                    raise ToolProblem("already answered")
                self.next_step(a["threadId"])
                return {}
            return {"questions": value}
        return {}


class FakeNews:
    """Keeps what is said (``told``, ``said``, ``asked``) and sent (``sent``). ``replies``: what the user says back."""

    def __init__(self):
        self.told, self.sent, self.said, self.asked = [], [], [], []
        self.buttons, self.cleared = [], []
        self.replies = []
        self.loud = True

    async def tell(self, title, text, satellite=None, buttons=None):
        self.told.append((title, text, satellite))

    async def send(self, title, text, buttons=None):
        self.sent.append((title, text))
        self.buttons.append(buttons)

    async def clear(self, tag):
        self.cleared.append(tag)

    async def may_speak(self):
        return self.loud

    async def place(self, *wanted):
        return next(filter(None, wanted), None)

    async def ask(self, place, text):
        self.asked.append((place, text))
        reply = self.replies.pop(0) if self.replies else None
        return reply() if callable(reply) else reply

    async def say(self, place, text):
        self.said.append(text)
        return True

    async def language(self):
        return "en"


@pytest.fixture
def t3():
    return FakeT3()


@pytest.fixture
def news():
    return FakeNews()


@pytest.fixture
async def tasks(t3, news, tmp_path):
    settings = Settings(machine="m1")
    settings.reply_seconds = 0.2
    made = Tasks(t3, settings, news, Store(tmp_path / "tasks.json"))
    yield made
    await made.close()


@pytest.fixture
def asker(tasks, t3, news, tmp_path):
    """It only looks when a test calls ``look``. The project p1 is chosen."""
    tasks.settings.change({"ask_projects": ["p1"], "ask_satellite": "assist_satellite.hall", "reply_seconds": 5})
    return Asker(tasks, news, tasks.settings, Store(tmp_path / "questions.json"), lambda: t3)


async def look(asker):
    """One round of what the asker does every few seconds."""
    await asker.poll()
    await asker.ask_due()
    await asker._clear_phones()


async def until(check, what, seconds=3):
    """Wait for something that happens in the background. ``what`` tells in a failure what never came."""
    __tracebackhide__ = True
    end = time.monotonic() + seconds
    while not check():
        if time.monotonic() > end:
            pytest.fail(f"Waited {seconds} seconds, but this did not happen: {what}")
        await asyncio.sleep(0.01)
