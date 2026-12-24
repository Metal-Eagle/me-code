import aiohttp
import pytest
from t3ha.client import ToolProblem
from t3ha.home import NAME, Home
from t3ha.settings import Settings, Store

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

    monkeypatch.setattr("t3ha.home.asyncio.sleep", no_wait)
    machines = {"m1": Machine(), "m2": Machine()}
    settings = Settings(machine="m1", control=True)
    made = Home(
        FakeHA(unused_tcp_port), settings, Store(tmp_path / "h.json"), machines.get, unused_tcp_port, "127.0.0.1"
    )
    made.machines = machines
    yield made
    await made.close()


async def ask(server, method, params=None, **more):
    async with aiohttp.ClientSession() as session:
        message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        async with session.post(server["url"], json=message, headers=server["headers"], **more) as answer:
            return answer.status, await answer.json(content_type=None) if answer.status == 200 else None


async def test_on_and_off(home):
    await home.look()
    server = home.machines["m1"].servers[NAME]
    assert not home.problem and (await ask(server, "initialize"))[1]["result"]["protocolVersion"]
    assert len((await ask(server, "tools/list"))[1]["result"]["tools"]) == 3
    assert (await ask({**server, "headers": {"Authorization": "Bearer x"}}, "tools/list"))[0] == 401
    assert (await ask({**server, "headers": {}}, "tools/list"))[0] == 401
    status, answer = await ask(server, "tools/call", {"name": "home_find", "arguments": {"search": "downstairs"}})
    assert status == 200 and "light.hall" in answer["result"]["content"][0]["text"]
    home.settings.control = False
    assert (await ask(server, "tools/list"))[0] == 401
    await home.look()
    assert home.machines["m1"].servers == {NAME: None}
    with pytest.raises(aiohttp.ClientError):
        await ask(server, "tools/list")


async def test_another_machine_gets_another_key(home):
    await home.look()
    first = home.machines["m1"].servers[NAME]
    home.machines["m1"].down = True
    home.settings.machine = "m2"
    await home.look()
    assert (await ask(first, "tools/list"))[0] == 401
    assert (await ask(home.machines["m2"].servers[NAME], "tools/list"))[0] == 200
    home.machines["m1"].down = False
    await home.look()
    assert home.machines["m1"].servers == {NAME: None}


async def test_port_off(home):
    home.ha.open = None
    await home.look()
    assert "port is off" in home.problem and not home.machines["m1"].servers


async def test_only_exposed(home):
    found = await home._call("home_find", {})
    assert "lock.front" not in found["content"][0]["text"]
    good = {"action": "light.turn_on", "entities": ["light.hall"], "data": {"brightness_pct": 40}}
    assert not (await home._call("home_act", good)).get("isError")
    assert home.ha.acted == [("light.turn_on", {"brightness_pct": 40, "entity_id": ["light.hall"]})]


@pytest.mark.parametrize(
    ("action", "entities", "data"),
    [
        ("lock.unlock", ["lock.front"], None),
        ("lock.unlock", ["light.hall"], None),
        ("light.turn_on", [], None),
        ("light.turn_on", "all", None),
        ("light.turn_on", ["light.hall"], {"entity_id": "lock.front"}),
        ("light.turn_on", ["light.hall"], {"area_id": "hall"}),
        ("light.turn_on", ["light.hall"], [1]),
        ("scene.apply", ["scene.night"], {"entities": {"lock.front": "unlocked"}}),
        ("homeassistant.restart", ["light.hall"], None),
        ("media_player.join", ["media_player.tv"], {"group_members": ["\nLOCK.front"]}),
        ("../../x", ["light.hall"], None),
    ],
)
async def test_refuses(home, action, entities, data):
    answer = await home._call("home_act", {"action": action, "entities": entities, "data": data})
    assert answer["isError"] and not home.ha.acted


async def test_state_needs_exposure(home):
    assert (await home._call("home_state", {"entities": ["lock.front"]}))["isError"]
    assert not (await home._call("home_state", {"entities": ["light.hall"]})).get("isError")
