"""What others can reach: the voice port, the page, and what the app sends to Home Assistant."""

from datetime import datetime

import pytest
from aiohttp import ClientSession
from t3ha import voice
from t3ha.app import App
from t3ha.ha import HomeAssistant
from t3ha.news import News
from t3ha.settings import Settings, Store, load_settings
from t3ha.web import make_web
from wyoming.asr import Transcript
from wyoming.client import AsyncTcpClient
from wyoming.handle import Handled
from wyoming.info import Describe, Info

MIDDAY, NIGHT = datetime(2026, 1, 1, 12), datetime(2026, 1, 1, 23)


async def test_voice(tasks, unused_tcp_port):
    server = await voice.serve(tasks, "1", unused_tcp_port)
    async with AsyncTcpClient("127.0.0.1", unused_tcp_port) as client:
        await client.write_event(Describe().event())
        assert Info.from_event(await client.read_event()).handle[0].name == voice.NAME
        await client.write_event(Transcript("Hello", context={"conversation_id": "c1"}, language="en").event())
        assert Handled.from_event(await client.read_event()).text == "Done t1."
    assert tasks.tasks[0].conversation == "c1"
    await server.stop()


async def test_voice_refuses_others(tasks, t3, unused_tcp_port):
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


async def test_page_only_through_home_assistant(app, aiohttp_client):
    client = await aiohttp_client(make_web(app, "1"))
    assert (await client.get("/health")).status == 200
    for path in ("/", "/api/state", "/static/page.js"):
        assert (await client.get(path)).status == 403


async def test_page(app, aiohttp_client):
    client = await aiohttp_client(make_web(app, "1", {"127.0.0.1"}))
    answer = await client.get("/")
    assert answer.status == 200 and "default-src 'none'" in answer.headers["Content-Security-Policy"]
    app.settings.machine = "secret-machine-id"
    assert "secret-machine-id" not in await (await client.get("/api/state")).text()
    assert (await client.post("/api/settings", json={"channel": "nightly"})).status == 200
    assert load_settings(app.store).channel == "nightly"
    for bad in (
        {"machine": "x"},
        {"reply_seconds": 500},
        {"notify": ["a b"]},
        {"channel": "../x"},
        {"ask_again": 0},
        {"ask_satellite": "x"},
        {"new": 1},
        [],
    ):
        assert (await client.post("/api/settings", json=bad)).status == 400
    assert (await client.post("/api/settings", data='{"channel":"stable"}')).status == 415
    assert (await client.post("/api/ask", json={"text": "hi"})).status == 400


def test_settings_file(tmp_path):
    store = Store(tmp_path / "s.json")
    store.save({"channel": "nightly", "from_a_newer_app": 1})
    assert load_settings(store).channel == "nightly" and store.path.stat().st_mode & 0o777 == 0o600
    store.path.write_text("{broken")
    assert load_settings(store) == Settings()


class FakeHA(HomeAssistant):
    def __init__(self, broken=(), states=None):
        self.done, self.broken, self.known = [], broken, states or {}

    async def act(self, action, data, answer=False, timeout=60):
        if action in self.broken:
            raise TimeoutError
        self.done.append(action)
        return {"sentence": "tea"} if answer else None

    async def state(self, entity):
        return self.known.get(entity)

    async def services(self):
        return {"voice_incubator": ["ask_question"]}


SPEAKER = {"speaker": "media_player.a", "tts": "tts.b"}


@pytest.mark.parametrize(
    ("settings", "now", "broken", "expected"),
    [
        ({}, MIDDAY, (), {"assist_satellite.announce", "persistent_notification.create"}),
        ({}, NIGHT, (), {"persistent_notification.create"}),
        ({"notify": ["notify.phone"]}, NIGHT, (), {"notify.phone"}),
        ({"notify": ["notify.phone"]}, NIGHT, ("notify.phone",), {"persistent_notification.create"}),
        (SPEAKER, MIDDAY, ("assist_satellite.announce",), {"tts.speak", "persistent_notification.create"}),
        ({"presence": "person.x"}, MIDDAY, (), {"persistent_notification.create"}),
    ],
)
async def test_news(settings, now, broken, expected):
    ha = FakeHA(broken, {"person.x": "not_home"})
    await News(ha, Settings(**settings), lambda: now).tell("Title", "Text", "assist_satellite.hall")
    assert set(ha.done) == expected and len(ha.done) == len(expected)


async def test_ask():
    ha = FakeHA()
    news = News(ha, Settings(), lambda: MIDDAY)
    assert await news.place("assist_satellite.hall", "d") == "assist_satellite.hall"
    assert await news.place(None, "d", "assist_satellite.hall") == "d"
    assert await news.place(None, "", None) is None
    assert await news.ask("assist_satellite.hall", "Q?") == await news.ask("d", "Q?") == "tea"
    assert ha.done == ["assist_satellite.ask_question", "voice_incubator.ask_question"]
    silent = News(FakeHA(("assist_satellite.ask_question",)), Settings())
    assert await silent.ask("assist_satellite.hall", "Q?") is None
