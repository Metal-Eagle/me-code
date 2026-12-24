"""T3 Code's own page inside Home Assistant, with a stand-in for T3 Code."""

import html
import json
import re

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from t3ha.app import App
from t3ha.proxy import MOUNT, change
from t3ha.web import make_web
from yarl import URL

PAGE = '<html><head><link href="/favicon.ico"><script src="/assets/a.js"></script></head></html>'
BASE = "/api/hassio_ingress/abc_1-2"
FROM_HA = {"X-Ingress-Path": BASE}


@pytest.fixture
async def raw_server():
    """Servers that leave what they get packed, as the app does."""
    made = []

    async def start(app):
        made.append(TestServer(app))
        await made[-1].start_server(auto_decompress=False)
        return made[-1]

    yield start
    for server in made:
        await server.close()


@pytest.fixture
async def t3(tmp_path, raw_server, aiohttp_client, monkeypatch):
    seen = []
    signed_in = {"t3_session_1": "good"}

    async def session(request):
        return web.json_response({"authenticated": dict(request.cookies) == signed_in})

    async def sign_in(request):
        assert (await request.json())["credential"] == "ONCE"
        answer = web.json_response({})
        answer.set_cookie("t3_session_1", "good")
        return answer

    async def socket(request):
        seen.append(request)
        made = web.WebSocketResponse(protocols=["t3"])
        await made.prepare(request)
        async for message in made:
            await (made.send_str if message.type is aiohttp.WSMsgType.TEXT else made.send_bytes)(message.data)
        return made

    async def rest(request):
        seen.append(request)
        if request.path == "/api/assets/agent.html":
            return web.Response(text='<a href="/assets/x">', content_type="text/html", headers={"ETag": '"1"'})
        if request.path == "/api/echo":
            return web.Response(body=await request.read())
        if request.path.startswith("/assets/"):
            forever = {"Cache-Control": "public, max-age=31536000, immutable"}
            return web.Response(text='import("/assets/b.js")', content_type="text/javascript", headers=forever)
        headers = {"Content-Security-Policy": "frame-ancestors 'none'", "X-Frame-Options": "DENY"}
        return web.Response(text=PAGE, content_type="text/html", headers=headers)

    fake = web.Application()
    fake.router.add_get("/api/auth/session", session)
    fake.router.add_post("/api/auth/browser-session", sign_in)
    fake.router.add_get("/ws", socket)
    fake.router.add_route("*", "/{path:.*}", rest)
    server = await raw_server(fake)
    async with aiohttp.ClientSession() as http:
        app = App(tmp_path, http, server.port)
        pairs = []

        async def command(*args, timeout=60):
            pairs.append(args)
            return "http://127.0.0.1/pair#token=ONCE"

        monkeypatch.setattr(app.runtime, "command", command)
        monkeypatch.setattr(type(app.runtime), "running", True)
        client = await aiohttp_client(await raw_server(make_web(app, "1", {"127.0.0.1"})))
        client.t3, client.pairs, client.app_under_test = seen, pairs, app
        yield client


async def test_page_is_moved_and_signed_in(t3):
    answer = await t3.get(
        URL(f"{MOUNT}/settings/x?a=%2F1", encoded=True),
        headers={**FROM_HA, "Cookie": "ha=secret", "Origin": "http://ha"},
    )
    text = await answer.text()
    assert f'src="{BASE}{MOUNT}/assets/a.js"' in text and f'const BASE = "{BASE}{MOUNT}"' in text
    assert answer.headers["Content-Security-Policy"] == "frame-ancestors 'self'"
    assert answer.headers["X-Frame-Options"] == "SAMEORIGIN" and "Set-Cookie" not in answer.headers
    asked = t3.t3[-1]
    assert asked.raw_path == "/settings/x?a=%2F1" and dict(asked.cookies) == {"t3_session_1": "good"}
    assert "Origin" not in asked.headers
    await t3.get(f"{MOUNT}/", headers=FROM_HA)
    assert len(t3.pairs) == 1


async def test_ended_sign_in_is_made_again(t3):
    t3.app_under_test.proxy._cookies = {"t3_session_1": "ended"}
    assert (await t3.get(f"{MOUNT}/", headers=FROM_HA)).status == 200
    assert len(t3.pairs) == 1 and dict(t3.t3[-1].cookies) == {"t3_session_1": "good"}


async def test_what_agents_made_is_not_changed(t3):
    answer = await t3.get(f"{MOUNT}/api/assets/agent.html", headers=FROM_HA)
    assert await answer.text() == '<a href="/assets/x">' and answer.headers["ETag"] == '"1"'


async def test_sent_data_arrives_as_it_was(t3):
    raw = b"\x1f\x8b not really gzip"
    answer = await t3.post(f"{MOUNT}/api/echo", data=raw, headers={**FROM_HA, "Content-Encoding": "gzip"})
    assert await answer.read() == raw


async def test_socket(t3):
    async with t3.ws_connect(f"{MOUNT}/ws?x=1", protocols=["t3"], headers=FROM_HA) as socket:
        await socket.send_str("hello")
        assert await socket.receive_str() == "hello" and socket.protocol == "t3"
        await socket.send_bytes(b"\0" * 3_000_000)
        assert len(await socket.receive_bytes()) == 3_000_000


async def test_refuses(t3, monkeypatch):
    bad = {"X-Ingress-Path": '/x"><script>'}
    assert (await t3.get(f"{MOUNT}/", headers=bad)).status == 400
    monkeypatch.setattr(type(t3.app_under_test.runtime), "running", False)
    assert (await t3.get(f"{MOUNT}/", headers=FROM_HA)).status == 503


async def test_page_only_for_home_assistant(t3, aiohttp_client):
    others = await aiohttp_client(make_web(t3.app_under_test, "1"))
    assert (await others.get(f"{MOUNT}/", headers=FROM_HA)).status == 403


async def test_settings_page(t3):
    answer = await t3.get("/settings")
    assert answer.status == 200 and "frame-ancestors 'self'" in answer.headers["Content-Security-Policy"]


def test_change():
    script = 'm=function(e){return`/`+e};new Worker(`/assets/w.js`);x=()=>window.location.reload();y="/api/z"'
    assert change(script, "text/javascript", "/b") == (
        'm=function(e){return`/b/`+e};new Worker(`/b/assets/w.js`);x=()=>window.__t3.reload();y="/api/z"'
    )
    assert change("a{src:url(/assets/f.woff2)}", "text/css", "/b") == "a{src:url(/b/assets/f.woff2)}"
    icon = json.dumps({"start_url": "/", "icons": [{"src": "/i.png"}]})
    assert json.loads(change(icon, "application/manifest+json", "/b"))["icons"] == [{"src": "/b/i.png"}]


async def test_links_made_in_t3_code(tmp_path):
    async with aiohttp.ClientSession() as http:
        app = App(tmp_path, http)
        links = [{"environmentId": "m1", "status": "reachable", "access": "auto"}]

        async def call(tool, arguments=None, timeout=60):
            return {"links": list(links)}

        app.client.call = call
        await app.look_at_link()
        assert app.settings.machine == "m1" and app.link == links[0]
        links.append({"environmentId": "m2", "status": "reachable", "access": "read-only"})
        await app.look_at_link()
        assert app.settings.machine == "m1"
        await app.choose("m2")
        assert app.settings.machine == "m2" and app.client.access == "read-only"
        with pytest.raises(ValueError):
            await app.choose("m3")
        app.settings.machine = ""
        await app.look_at_link()
        assert app.settings.machine == "" and app.link is None, "with two machines the user chooses"


async def test_files_are_kept_until_t3_code_changes(t3, monkeypatch):
    runtime = t3.app_under_test.runtime
    runtime.version = "1"
    path = f"{MOUNT}/assets/a.js"

    async def get(**more):
        answer = await t3.get(path, headers={**FROM_HA, **more})
        return await answer.text(), answer.headers["Content-Type"], answer.headers["Cache-Control"]

    first = await get()
    asked = len(t3.t3)
    assert await get() == first == await get() and len(t3.t3) == asked
    assert f'"{BASE}{MOUNT}/assets/b.js"' in first[0]
    other = await t3.get(path, headers={"X-Ingress-Path": "/other"})
    assert f'"/other{MOUNT}/assets/b.js"' in await other.text()
    runtime.version = "2"
    asked = len(t3.t3)
    await get()
    assert len(t3.t3) == asked + 1
    for name in ("/", "/api/assets/agent.html"):
        asked = len(t3.t3)
        await t3.get(f"{MOUNT}{name}", headers=FROM_HA)
        await t3.get(f"{MOUNT}{name}", headers=FROM_HA)
        assert len(t3.t3) == asked + 2, "only files with a hash in their name are kept"


async def test_pages_bring_their_state(t3):
    for page in ("/", "/settings"):
        text = await (await t3.get(page)).text()
        state = json.loads(html.unescape(re.search(r'data-state="([^"]*)"', text)[1]))
        assert state == await (await t3.get("/api/state")).json() and state["version"] == "1"
        files = re.findall(r'"(static/[^"]+)"', text)
        assert files and all("?v=" in one for one in files)
        for one in files:
            answer = await t3.get(f"/{one}")
            assert answer.status == 200 and "immutable" in answer.headers["Cache-Control"]
            assert (await t3.get(f"/{one}x")).headers["Cache-Control"] == "no-store"
