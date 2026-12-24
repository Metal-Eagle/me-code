from datetime import datetime, timedelta

import pytest
from t3ha import speech
from t3ha.board import ENTITIES, Board
from t3ha.settings import Store

NOW = datetime(2026, 1, 5, 9, 0).astimezone()


class FakeHA:
    available = True

    def __init__(self):
        self.shown, self.fired = {}, []

    async def show(self, entity, state, attributes):
        self.shown[entity] = (state, attributes)

    async def hide(self, entity):
        self.shown.pop(entity, None)

    async def fire(self, event, data):
        self.fired.append((event, data))


class Machine:
    def __init__(self):
        self.rows = {}

    def add(self, name, status, ago=60, **more):
        changed = (NOW - timedelta(seconds=ago)).isoformat()
        self.rows[name] = {"threadId": name, "title": name, "status": status, "updatedAt": changed, **more}

    async def call(self, tool, a=None, timeout=60):
        if tool == "t3_thread_read":
            return {"items": [{"type": "assistant_message", "text": "**Fixed** it.", "position": 1}]}
        rows = self.rows.values()
        return {"threads": [one for one in rows if "statuses" not in a or one["status"] in a["statuses"]]}


@pytest.fixture
def machine():
    return Machine()


@pytest.fixture
def ha():
    return FakeHA()


@pytest.fixture
def board(tasks, ha, machine, tmp_path):
    tasks.settings.change({"entities": True, "summary": True, "reply_seconds": 5})
    made = Board(ha, tasks, tasks.settings, Store(tmp_path / "b.json"), lambda: machine, lambda: made.time)
    made.time = NOW
    return made


async def test_entities_and_events(board, ha, machine):
    machine.add("Roof", "running")
    machine.add("Door", "waiting", waitingForInput=True)
    machine.add("Child", "running", parentThreadId="Roof")
    await board.look()
    assert ha.shown["sensor.t3_code_running"][0] == "1" and not ha.fired
    assert ha.shown["sensor.t3_code_waiting"][1]["threads"] == ["Door"]
    assert ha.shown["binary_sensor.t3_code_needs_you"][0] == "on"
    assert ha.shown["sensor.t3_code_last_result"][0] == "unknown"
    machine.add("Roof", "completed")
    machine.add("Door", "running")
    machine.add("Wall", "waiting", waitingForInput=True)
    await board.look()
    assert [event for event, _ in ha.fired] == ["t3_code_finished", "t3_code_needs_you"]
    assert ha.fired[0][1] == {"title": "Roof", "status": "completed", "text": "Fixed it.", "thread_id": "Roof"}
    assert ha.shown["sensor.t3_code_last_result"][1]["title"] == "Roof"
    board.settings.entities = False
    await board.look()
    assert not ha.shown and len(ENTITIES) == 4


async def test_missed(board, machine):
    machine.add("Roof", "completed")
    machine.add("Old", "completed", ago=3 * 86400)
    machine.add("Seen", "completed", settled=True)
    machine.add("Door", "waiting", ago=5 * 86400, waitingForInput=True)
    machine.add("Wall", "failed")
    told = await board.missed("en")
    assert told == ("This is done: Roof. Fixed it. This didn't work out: Wall. This is waiting for you: Door.")
    assert await board.missed("en") == told
    board.time += timedelta(hours=1)
    assert await board.missed("en") == "This is waiting for you: Door."
    del machine.rows["Door"]
    assert await board.missed("nl") == "Je hebt niets gemist."


async def test_missed_more(board, machine):
    for name in "ABCDE":
        machine.add(name, "completed")
    assert (await board.missed("en")).startswith("5 things are done: A, B, C and 2 more.")


async def test_missed_only_voice(board, machine, tasks):
    board.settings.summary = False
    machine.add("Secret", "completed")
    await tasks.handle("fix the clock")
    board.time = datetime.now().astimezone()
    reply = await tasks.handle("What did I miss?")
    assert "fix the clock" in reply.text and "Secret" not in reply.text and len(tasks.tasks) == 1


@pytest.mark.parametrize("text", ["What did I miss?", "what have I missed today", "Wat heb ik gemist?", "Any news?"])
def test_sentences(text):
    assert speech.is_missed(text)


def test_not_every_sentence():
    assert not speech.is_missed("What did I miss in the garden app code?")


async def test_the_integration_shows_it(board, ha, machine):
    fed, loaded = [], []

    async def feed(state):
        fed.append(state)

    board.feed, board.device = feed, lambda: bool(loaded)
    machine.add("Roof", "running")
    await board.look()
    assert ha.shown and fed[-1]["running"] == ["Roof"]
    board.settings.integration = True
    loaded.append(1)
    await board.look()
    assert not ha.shown and fed[-1]["known"]
    board.settings.entities = False
    await board.look()
    await board._unknown()
    assert not ha.shown and not fed[-1]["known"]
