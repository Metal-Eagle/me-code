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


async def test_install_restart_add_remove(bridge, folder, aiohttp_client):
    target = folder / "custom_components" / DOMAIN
    await bridge.look()
    assert bridge.status == "restart" and (target / "manifest.json").exists() and not bridge.ha.announced
    bridge.ha.version = VERSION
    await bridge.look()
    await bridge.look()
    assert bridge.status == "add" and bridge.loaded and len(bridge.ha.announced) == 1
    service, config = bridge.ha.announced[0]
    assert service == DOMAIN and config["slug"] == "local_app"

    app = web.Application()
    app.router.add_get("/integration", bridge.handle)
    client = await aiohttp_client(app)
    with pytest.raises(aiohttp.WSServerHandshakeError):
        await client.ws_connect("/integration", headers={"Authorization": "Bearer x"})
    socket = await client.ws_connect("/integration", headers={"Authorization": f"Bearer {config['key']}"})
    assert not (await socket.receive_json())["state"]["known"]
    await bridge.show({"known": True})
    assert (await socket.receive_json())["state"] == {"known": True}
    await socket.send_json({"id": 7, "type": "start"})
    assert await socket.receive_json() == {"type": "result", "id": 7, "ok": True, "text": "did start"}
    await bridge.look()
    assert bridge.status == "connected" and bridge.ha.icon == "t3:house"

    bridge.settings.integration = False
    await bridge.look()
    assert not target.exists() and bridge.ha.withdrawn == ["u1"] and bridge.ha.icon == "mdi:code-braces"
    assert not bridge.loaded and (await socket.receive()).type is aiohttp.WSMsgType.CLOSE
    with pytest.raises(aiohttp.WSServerHandshakeError):
        await client.ws_connect("/integration", headers={"Authorization": f"Bearer {config['key']}"})


async def test_update_of_the_integration(bridge, folder):
    bridge.ha.version = VERSION
    await bridge.look()
    old = folder / "custom_components" / DOMAIN / "manifest.json"
    old.write_text(old.read_text().replace(VERSION, "0.0.1"))
    (old.parent / "gone.py").touch()
    bridge.ha.version = "0.0.1"
    await bridge.look()
    assert bridge.status == "restart" and VERSION in old.read_text() and not (old.parent / "gone.py").exists()


async def test_leaves_what_is_not_ours(bridge, folder):
    target = folder / "custom_components" / DOMAIN
    target.mkdir(parents=True)
    (target / "manifest.json").write_text('{"documentation": "https://example.com"}')
    await bridge.look()
    assert "another integration" in bridge.problem and not bridge.loaded
    bridge.settings.integration = False
    await bridge.look()
    assert "example.com" in (target / "manifest.json").read_text()


async def test_own_icon_stays(bridge):
    bridge.ha.icon, bridge.ha.version = "my:own", VERSION
    bridge._sockets.add(object())
    await bridge.look()
    assert bridge.ha.icon == "my:own"
    bridge._sockets.clear()


async def test_off_touches_nothing(bridge, folder):
    bridge.settings.integration = False
    await bridge.look()
    assert not list(folder.iterdir()) and not bridge.ha.announced


async def test_closes_at_once_and_stays_closed(bridge, aiohttp_client):
    """Else the app does not stop in time for a backup."""
    bridge._saved["key"] = "k"
    app = web.Application()
    app.router.add_get("/integration", bridge.handle)
    client = await aiohttp_client(app)
    me = {"Authorization": "Bearer k"}
    await client.ws_connect("/integration", headers=me, autoclose=False)  # Never answers the goodbye.
    async with asyncio.timeout(4):
        await bridge.close()
    with pytest.raises(aiohttp.WSServerHandshakeError, match="503"):
        await client.ws_connect("/integration", headers=me)
