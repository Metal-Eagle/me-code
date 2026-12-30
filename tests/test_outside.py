"""What others can reach: the voice port, the page, and what the app sends to Home Assistant."""

from datetime import datetime

import pytest
from aiohttp import ClientSession
from mecode import APP_NAME, voice
from mecode.app import App
from mecode.ha import HomeAssistant
from mecode.news import News
from mecode.proxy import MOUNT
from mecode.settings import Settings, Store, load_settings
from mecode.web import make_web
from wyoming.asr import Transcript
from wyoming.client import AsyncTcpClient
from wyoming.handle import Handled
from wyoming.info import Describe, Info

MIDDAY, NIGHT = datetime(2026, 1, 1, 12), datetime(2026, 1, 1, 23)


async def test_voice_gives_a_task_and_its_answer(tasks, unused_tcp_port):
    server = await voice.serve(tasks, "1", unused_tcp_port)
    async with AsyncTcpClient("127.0.0.1", unused_tcp_port) as client:
        await client.write_event(Describe().event())
        assert Info.from_event(await client.read_event()).handle[0].name == APP_NAME
        await client.write_event(Transcript("Hello", context={"conversation_id": "c1"}, language="en").event())
        assert Handled.from_event(await client.read_event()).text == "Done t1."
    assert tasks.tasks[0].conversation == "c1", "a next sentence would start another task"
    await server.stop()


async def test_voice_refuses_others(tasks, t3, unused_tcp_port):
    """Other apps are on the same network, and must not be able to give tasks."""
    server = await voice.serve(tasks, "1", unused_tcp_port, {"192.0.2.1"})
    async with AsyncTcpClient("127.0.0.1", unused_tcp_port) as client:
        await client.write_event(Transcript("Hello").event())
        assert await client.read_event() is None
    assert t3.calls == []
    await server.stop()


@pytest.fixture
async def app(tmp_path):
    async with ClientSession() as session:
        yield App(tmp_path, session, 1)


@pytest.fixture
async def page(app, aiohttp_client):
    return await aiohttp_client(make_web(app, "1", {"127.0.0.1"}))


@pytest.mark.parametrize("path", ["/", "/settings", "/api/state", "/static/shell.js", f"{MOUNT}/"])
async def test_only_home_assistant_gets_in(app, aiohttp_client, path):
    client = await aiohttp_client(make_web(app, "1"))
    assert (await client.get(path)).status == 403


async def test_the_page_does_not_give_away_the_machine(app, page):
    app.settings.machine = "secret-machine-id"
    for path in ("/settings", "/api/state"):
        assert "secret-machine-id" not in await (await page.get(path)).text()


async def test_a_setting_is_saved(app, page):
    answer = await page.post("/api/settings", json={"channel": "nightly"})
    assert answer.status == 200, await answer.text()
    assert load_settings(app.store).channel == "nightly"


@pytest.mark.parametrize(
    "wrong",
    [{"machine": "x"}, {"channel": "../x"}, {"unknown": 1}, []],
    ids=str,
)
async def test_refuses_a_wrong_setting(app, page, wrong):
    answer = await page.post("/api/settings", json=wrong)
    assert answer.status == 400
    assert load_settings(app.store) == Settings(), "it was saved all the same"


async def test_refuses_a_form_of_another_site(page):
    """A browser sends JSON to another site only when that allows it."""
    answer = await page.post("/api/settings", data='{"channel":"stable"}')
    assert answer.status == 415


def test_settings_survive_another_version_and_a_damaged_file(tmp_path):
    store = Store(tmp_path / "settings.json")
    store.save({"channel": "nightly", "from_a_newer_app": 1})
    assert load_settings(store).channel == "nightly"
    assert store.path.stat().st_mode & 0o777 == 0o600, "others on the machine can read it"
    store.path.write_text("{broken")
    assert load_settings(store) == Settings()


def test_settings_of_an_older_version_are_kept(tmp_path):
    store = Store(tmp_path / "settings.json")
    store.save({"machine": "m1", "presence": "person.x", "ask_again": "wrong"})
    settings = load_settings(store)
    assert settings.machine == "m1", "one wrong value reset the others"
    assert settings.speak_when == ["person.x"], "it would speak when nobody is home"


async def test_only_the_app_itself_can_pause_t3_code(app, aiohttp_client, monkeypatch):
    client = await aiohttp_client(make_web(app, "1"))
    assert (await client.post("/backup/pause")).status == 200
    monkeypatch.setattr("aiohttp.web.BaseRequest.remote", "172.30.32.2")
    assert (await client.post("/backup/pause")).status == 403


class FakeHA(HomeAssistant):
    """Remembers which actions ran. Those in ``broken`` do not work."""

    def __init__(self, broken):
        self.done, self.broken = [], broken

    async def act(self, action, data, answer=False, timeout=60):
        if action in self.broken:
            raise TimeoutError
        self.done.append(action)

    async def state(self, entity):
        return {"person.x": "not_home", "input_boolean.on": "on"}.get(entity)


SPEAKER = {"speaker": "media_player.a", "tts": "tts.b"}
SATELLITE_SAYS, IN_HOME_ASSISTANT = "assist_satellite.announce", "persistent_notification.create"


@pytest.mark.parametrize(
    ("settings", "now", "broken", "expected"),
    [
        pytest.param({}, MIDDAY, [], {SATELLITE_SAYS, IN_HOME_ASSISTANT}, id="nothing chosen"),
        pytest.param({}, NIGHT, [], {IN_HOME_ASSISTANT}, id="quiet time"),
        pytest.param({"speak_when": ["person.x", "sensor.y"]}, MIDDAY, [], {IN_HOME_ASSISTANT}, id="nobody home"),
        pytest.param(
            {"speak_when": ["person.x", "input_boolean.on"]},
            MIDDAY,
            [],
            {SATELLITE_SAYS, IN_HOME_ASSISTANT},
            id="one of them is on",
        ),
        pytest.param(
            {"speak_when": ["input_boolean.on"], "silent_when": ["person.x", "input_boolean.on"]},
            MIDDAY,
            [],
            {IN_HOME_ASSISTANT},
            id="somebody home but the baby sleeps",
        ),
        pytest.param(
            {"silent_when": ["person.x"]}, MIDDAY, [], {SATELLITE_SAYS, IN_HOME_ASSISTANT}, id="the baby is awake"
        ),
        pytest.param({"silent_when": ["sensor.y"]}, MIDDAY, [], {IN_HOME_ASSISTANT}, id="not known if the baby sleeps"),
        pytest.param({"notify": ["notify.phone"]}, NIGHT, [], {"notify.phone"}, id="phone"),
        pytest.param({"notify": ["notify.phone"]}, NIGHT, ["notify.phone"], {IN_HOME_ASSISTANT}, id="phone fails"),
        pytest.param(SPEAKER, MIDDAY, [SATELLITE_SAYS], {"tts.speak", IN_HOME_ASSISTANT}, id="satellite fails"),
    ],
)
async def test_how_news_reaches_the_user(settings, now, broken, expected):
    ha = FakeHA(broken)
    await News(ha, Settings(**settings), lambda: now).tell("Title", "Text", "assist_satellite.hall")
    assert sorted(ha.done) == sorted(expected)
