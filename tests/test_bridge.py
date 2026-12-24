"""The integration that the app puts in Home Assistant, and the connection with it."""

import asyncio
import json

import aiohttp
import pytest
from aiohttp import web
from t3ha.bridge import DOMAIN, SOURCE, Bridge
from t3ha.settings import Settings, Store


class FakeHA:
    def __init__(self):
        self.version, self.icon, self.entries = None, "mdi:code-braces", []
        self.announced, self.withdrawn = [], []

    async def commands(self, *commands):
        return [self.answer(one) for one in commands]

    def answer(self, one):
        if one["type"] == "manifest/get":
            return self.version and {"version": self.version}
        if one["type"] == "get_panels":
            return {"local_app": {"icon": self.icon}}
        if one["type"] == "frontend/update_panel":
            self.icon = one["icon"] or "mdi:code-braces"
        return self.entries if one["type"] == "config_entries/get" else None

    async def slug(self):
        return "local_app"

    async def announce(self, service, config):
        self.announced.append((service, config))
        return "u1"

    async def withdraw(self, uuid):
        self.withdrawn.append(uuid)


VERSION = json.loads((SOURCE / "manifest.json").read_text())["version"]


@pytest.fixture
def folder(tmp_path):
    made = tmp_path / "config"
    made.mkdir()
    return made


@pytest.fixture
def bridge(tmp_path, folder):
    async def command(asked):
        return asked["type"] == "start", f"did {asked['type']}"

    return Bridge(FakeHA(), Settings(integration=True), Store(tmp_path / "b.json"), command, folder)


@pytest.fixture
def target(folder):
    return folder / "custom_components" / DOMAIN


@pytest.fixture
async def home_assistant(bridge, aiohttp_client):
    """Connects like the integration does."""
    app = web.Application()
    app.router.add_get("/integration", bridge.handle)
    client = await aiohttp_client(app)

    def connect(key, **more):
        return client.ws_connect("/integration", headers={"Authorization": f"Bearer {key}"}, **more)

    return connect


async def test_from_off_to_connected(bridge, target, home_assistant):
    await bridge.apply_settings()
    assert (target / "manifest.json").exists()
    assert bridge.status == "restart", "Home Assistant does not know it until it restarts"
    bridge.ha.version = VERSION
    await bridge.apply_settings()
    await bridge.apply_settings()
    assert bridge.status == "add"
    assert len(bridge.ha.announced) == 1, "every announcement is a new discovery in Home Assistant"
    await home_assistant(bridge.ha.announced[0][1]["key"])
    await bridge.apply_settings()
    assert bridge.status == "connected"
    assert bridge.ha.icon == "t3:house"


async def test_state_and_commands(bridge, home_assistant):
    bridge._saved["key"] = "k"
    socket = await home_assistant("k")
    assert (await socket.receive_json())["state"]["known"] is False
    await bridge.show({"known": True})
    assert await socket.receive_json() == {"type": "state", "state": {"known": True}}
    await socket.send_json({"id": 7, "type": "start"})
    assert await socket.receive_json() == {"type": "result", "id": 7, "ok": True, "text": "did start"}


async def test_refuses_another_key(bridge, home_assistant):
    bridge._saved["key"] = "k"
    with pytest.raises(aiohttp.WSServerHandshakeError, match="401"):
        await home_assistant("wrong")


async def test_turned_off_removes_everything(bridge, target, home_assistant):
    bridge.ha.version = VERSION
    await bridge.apply_settings()
    key = bridge.ha.announced[0][1]["key"]
    bridge.settings.integration = False
    await bridge.apply_settings()
    assert not target.exists()
    assert bridge.ha.withdrawn == ["u1"], "Home Assistant keeps the device"
    with pytest.raises(aiohttp.WSServerHandshakeError, match="401"):
        await home_assistant(key)


async def test_a_new_version_replaces_all_files(bridge, target):
    await bridge.apply_settings()
    manifest = target / "manifest.json"
    manifest.write_text(manifest.read_text().replace(VERSION, "0.0.1"))
    (target / "removed_since.py").touch()
    bridge.ha.version = "0.0.1"
    await bridge.apply_settings()
    assert VERSION in manifest.read_text()
    assert not (target / "removed_since.py").exists()
    assert bridge.status == "restart"


async def test_leaves_an_integration_of_someone_else(bridge, target):
    target.mkdir(parents=True)
    other = target / "manifest.json"
    other.write_text('{"documentation": "https://example.com"}')
    await bridge.apply_settings()
    assert "another integration" in bridge.problem
    bridge.settings.integration = False
    await bridge.apply_settings()
    assert "example.com" in other.read_text()


async def test_off_does_not_touch_the_configuration(bridge, folder):
    bridge.settings.integration = False
    await bridge.apply_settings()
    assert list(folder.iterdir()) == []


async def test_closes_in_time_for_a_backup(bridge, home_assistant):
    """Home Assistant kills an app that stops too slowly, and then does not start it again."""
    bridge._saved["key"] = "k"
    await home_assistant("k", autoclose=False)  # Never answers the goodbye.
    async with asyncio.timeout(4):
        await bridge.close()
    with pytest.raises(aiohttp.WSServerHandshakeError, match="503"):
        await home_assistant("k")
