import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "t3_home_assistant_app"))

from t3ha.asker import Asker  # noqa: E402
from t3ha.client import ToolProblem  # noqa: E402
from t3ha.settings import Settings, Store  # noqa: E402
from t3ha.tasks import Tasks  # noqa: E402


class FakeT3:
    """T3 Code's tools as far as the app uses them. ``script``: text in a request -> what the run does."""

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
                thread["steps"].pop(0)
                return {}
            return {"questions": value}
        return {}


class FakeNews:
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
async def asker(tasks, t3, news, tmp_path):
    made = Asker(tasks, news, tasks.settings, Store(tmp_path / "questions.json"), lambda: t3, every=0.05)
    made.start()
    yield made
    await made.close()


async def until(check, seconds=3):
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.01)


@pytest.fixture(name="until")
def until_fixture():
    return until
