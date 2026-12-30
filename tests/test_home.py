"""Agents that control the home: who gets in, and what they can reach."""

import aiohttp
import pytest
from mecode.client import ToolProblem
from mecode.home import NAME, Home
from mecode.settings import Settings, Store

STATES = [
    {"entity_id": "light.hall", "state": "off", "attributes": {"friendly_name": "Hall lamp"}},
    {"entity_id": "media_player.tv", "state": "off", "attributes": {}},
    {"entity_id": "scene.night", "state": "x", "attributes": {}},
    {"entity_id": "lock.front", "state": "locked", "attributes": {}},
]


class FakeHA:
    def __init__(self, port):
        self.acted, self.open = [], port

    async def exposed(self):
        return {"light.hall", "media_player.tv", "scene.night"}

    async def areas(self):
        return {"light.hall": "Downstairs"}

    async def states(self):
        return STATES

    async def act(self, action, data):
        self.acted.append((action, data))

    async def port(self, inside):
        return self.open

    async def address(self):
        return "127.0.0.1"


class Machine:
    def __init__(self):
        self.servers, self.down = {}, False

    async def call(self, tool, a=None, timeout=60):
        if self.down:
            raise ToolProblem("away")
        assert tool == "t3_mcp_server_update"
        self.servers[a["name"]] = a["server"]


@pytest.fixture
async def home(tmp_path, unused_tcp_port, monkeypatch):
    async def no_wait(_):
        pass

    monkeypatch.setattr("mecode.home.asyncio.sleep", no_wait)
    machines = {"m1": Machine(), "m2": Machine()}
    settings = Settings(machine="m1", control=True)
    made = Home(
        FakeHA(unused_tcp_port), settings, Store(tmp_path / "h.json"), machines.get, unused_tcp_port, "127.0.0.1"
    )
    made.machines = machines
    yield made
    await made.close()


async def ask(server, method, params=None):
    """What an agent's request gives: the HTTP status, and the result if there is one."""
    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    async with (
        aiohttp.ClientSession() as session,
        session.post(server["url"], json=message, headers=server["headers"]) as answer,
    ):
        return answer.status, (await answer.json())["result"] if answer.status == 200 else None


async def test_an_agent_finds_an_entity(home):
    await home.apply_settings()
    assert home.problem == ""
    server = home.machines["m1"].servers[NAME]
    status, result = await ask(server, "tools/call", {"name": "home_find", "arguments": {"search": "downstairs"}})
    assert status == 200
    assert "light.hall" in result["content"][0]["text"]


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
async def test_refuses_without_the_right_key(home, headers):
    await home.apply_settings()
    server = {**home.machines["m1"].servers[NAME], "headers": headers}
    assert await ask(server, "tools/list") == (401, None)


async def test_turned_off_ends_it_at_once(home):
    await home.apply_settings()
    server = home.machines["m1"].servers[NAME]
    home.settings.control = False
    assert (await ask(server, "tools/list"))[0] == 401
    await home.apply_settings()
    assert home.machines["m1"].servers == {NAME: None}, "T3 Code on the machine still has it"


async def test_another_machine_gets_another_key(home):
    await home.apply_settings()
    old = home.machines["m1"].servers[NAME]
    home.machines["m1"].down = True
    home.settings.machine = "m2"
    await home.apply_settings()
    assert (await ask(old, "tools/list"))[0] == 401, "the old machine can still control the home"
    assert (await ask(home.machines["m2"].servers[NAME], "tools/list"))[0] == 200
    home.machines["m1"].down = False
    await home.apply_settings()
    assert home.machines["m1"].servers == {NAME: None}, "it was away, so it has to be told later"


async def test_runs_an_action_on_an_exposed_entity(home):
    wanted = {"action": "light.turn_on", "entities": ["light.hall"], "data": {"brightness_pct": 40}}
    answer = await home._call("home_act", wanted)
    assert "isError" not in answer, answer["content"][0]["text"]
    assert home.ha.acted == [("light.turn_on", {"brightness_pct": 40, "entity_id": ["light.hall"]})]


async def test_does_not_show_what_is_not_exposed(home):
    found = await home._call("home_find", {})
    assert "lock.front" not in found["content"][0]["text"]
    assert (await home._call("home_state", {"entities": ["lock.front"]}))["isError"]


@pytest.mark.parametrize(
    ("action", "entities", "data"),
    [
        pytest.param("lock.unlock", ["lock.front"], None, id="not exposed"),
        pytest.param("lock.unlock", ["light.hall"], None, id="action of another domain"),
        pytest.param("light.turn_on", [], None, id="no entity"),
        pytest.param("light.turn_on", "all", None, id="all entities"),
        pytest.param("light.turn_on", ["light.hall"], {"entity_id": "lock.front"}, id="other entity in data"),
        pytest.param("light.turn_on", ["light.hall"], {"area_id": "hall"}, id="whole area in data"),
        pytest.param("scene.apply", ["scene.night"], {"entities": {"lock.front": "unlocked"}}, id="scene with a lock"),
        pytest.param("homeassistant.restart", ["light.hall"], None, id="restart"),
        pytest.param(
            "media_player.join", ["media_player.tv"], {"group_members": ["\nLOCK.front"]}, id="hidden in a list"
        ),
        pytest.param("../../x", ["light.hall"], None, id="path instead of an action"),
    ],
)
async def test_refuses_ways_around_what_is_exposed(home, action, entities, data):
    answer = await home._call("home_act", {"action": action, "entities": entities, "data": data})
    assert home.ha.acted == [], "this reached Home Assistant"
    assert answer.get("isError")
