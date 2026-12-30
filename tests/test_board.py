"""What agents are doing, as entities and events, and "What did I miss?"."""

import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from mecode.board import ENTITIES, Board
from mecode.settings import Store

NOW = datetime(2026, 1, 5, 9, 0).astimezone()
DAY = 86400


class FakeHA:
    available = True

    def __init__(self):
        self.states, self.attributes, self.fired = {}, {}, []

    async def show(self, entity, state, attributes):
        self.states[entity], self.attributes[entity] = state, attributes

    async def hide(self, entity):
        self.states.pop(entity, None)

    async def fire(self, event, data):
        self.fired.append((event, data))


class Machine:
    """The user's machine, with threads. All of them ended with "Fixed it."."""

    def __init__(self):
        self.threads = {}

    def add(self, name, status, ago=60, **more):
        changed = (NOW - timedelta(seconds=ago)).isoformat()
        self.threads[name] = {"threadId": name, "title": name, "status": status, "updatedAt": changed, **more}

    async def call(self, tool, arguments=None, timeout=60):
        if tool == "t3_thread_read":
            return {"items": [{"type": "assistant_message", "text": "**Fixed** it.", "position": 1}]}
        wanted = arguments.get("statuses")
        return {"threads": [one for one in self.threads.values() if not wanted or one["status"] in wanted]}


@pytest.fixture
def machine():
    return Machine()


@pytest.fixture
def ha():
    return FakeHA()


@pytest.fixture
def board(tasks, ha, machine, tmp_path):
    tasks.settings.change({"entities": True, "summary": True, "reply_seconds": 5})
    made = Board(ha, tasks, tasks.settings, Store(tmp_path / "board.json"), lambda: machine, lambda: made.time)
    made.time = NOW
    return made


async def test_entities_show_what_runs_and_waits(board, ha, machine):
    machine.add("Roof", "running")
    machine.add("Door", "waiting", waitingForInput=True)
    machine.add("Subagent", "running", parentThreadId="Roof")
    await board.poll()
    assert ha.states == {
        "sensor.me_code_running": "1",
        "sensor.me_code_waiting": "1",
        "binary_sensor.me_code_needs_you": "on",
        "sensor.me_code_last_result": "unknown",
    }
    assert ha.attributes["sensor.me_code_running"]["threads"] == ["Roof"]
    assert ha.attributes["sensor.me_code_waiting"]["threads"] == ["Door"]


async def test_events_only_for_what_changed(board, ha, machine):
    machine.add("Roof", "running")
    machine.add("Door", "waiting", waitingForInput=True)
    await board.poll()
    assert ha.fired == [], "after a start, nothing has changed yet"
    machine.add("Roof", "completed")
    machine.add("Wall", "waiting", waitingForInput=True)
    await board.poll()
    assert ha.fired == [
        ("me_code_finished", {"title": "Roof", "status": "completed", "text": "Fixed it.", "thread_id": "Roof"}),
        ("me_code_needs_you", {"title": "Wall", "thread_id": "Wall"}),
    ]


async def test_entities_go_away_when_turned_off(board, ha, machine):
    machine.add("Roof", "running")
    await board.poll()
    assert len(ha.states) == 4
    board.settings.change({"entities": False})
    await board.poll()
    assert ha.states == {}


async def test_what_did_i_miss(board, machine):
    machine.add("Roof", "completed")
    machine.add("Wall", "failed")
    machine.add("Door", "waiting", ago=5 * DAY, waitingForInput=True)
    machine.add("Too long ago", "completed", ago=3 * DAY)
    machine.add("Seen in T3 Code", "completed", settled=True)
    told = await board.missed("en")
    assert told == "This is done: Roof. Fixed it. This didn't work out: Wall. This is waiting for you: Door."
    assert await board.missed("en") == told, "asked again at once, it tells the same"
    board.time += timedelta(hours=1)
    assert await board.missed("en") == "This is waiting for you: Door.", "later, only what is new or still waits"


async def test_what_did_i_miss_keeps_own_threads_private(board, machine, tasks):
    """Anyone near a satellite can ask, so without ``summary`` it only tells about voice tasks."""
    board.settings.summary = False
    machine.add("Secret", "completed")
    await tasks.handle("fix the clock")
    board.time = datetime.now().astimezone()
    told = await board.missed("en")
    assert "fix the clock" in told
    assert "Secret" not in told


def test_example_dashboard_uses_the_entities_there_are():
    text = (Path(__file__).parents[1] / "examples/dashboard.yaml").read_text()
    assert set(re.findall(r"\b(?:binary_)?sensor\.\w+", text)) == set(ENTITIES)
