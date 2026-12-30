"""T3 Code's own page inside Home Assistant, with a stand-in for T3 Code."""

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from mecode.app import App
from mecode.proxy import MOUNT, rewrite
from mecode.web import make_web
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


async def test_the_page_works_under_a_long_path(t3):
    text = await (await t3.get(f"{MOUNT}/", headers=FROM_HA)).text()
    assert f'src="{BASE}{MOUNT}/assets/a.js"' in text
    assert f'const BASE = "{BASE}{MOUNT}"' in text, "t3.js is not in the page"


async def test_home_assistant_may_show_the_page(t3):
    headers = (await t3.get(f"{MOUNT}/", headers=FROM_HA)).headers
    assert headers["Content-Security-Policy"] == "frame-ancestors 'self'"
    assert headers["X-Frame-Options"] == "SAMEORIGIN"


async def test_the_sign_in_stays_in_the_app(t3):
    """The browser never gets T3 Code's cookie, and T3 Code never gets Home Assistant's."""
    path = URL(f"{MOUNT}/settings/x?a=%2F1", encoded=True)
    answer = await t3.get(path, headers={**FROM_HA, "Cookie": "ha=secret", "Origin": "http://ha"})
    assert "Set-Cookie" not in answer.headers
    asked = t3.t3[-1]
    assert dict(asked.cookies) == {"t3_session_1": "good"}
    assert "Origin" not in asked.headers
    assert asked.raw_path == "/settings/x?a=%2F1"


async def test_signs_in_again_only_when_it_has_ended(t3):
    await t3.get(f"{MOUNT}/", headers=FROM_HA)
    await t3.get(f"{MOUNT}/", headers=FROM_HA)
    assert len(t3.pairs) == 1
    t3.app_under_test.proxy._cookies = {"t3_session_1": "ended"}
    await t3.get(f"{MOUNT}/", headers=FROM_HA)
    assert len(t3.pairs) == 2
    assert dict(t3.t3[-1].cookies) == {"t3_session_1": "good"}


async def test_files_of_agents_are_not_changed(t3):
    answer = await t3.get(f"{MOUNT}/api/assets/agent.html", headers=FROM_HA)
    assert await answer.text() == '<a href="/assets/x">'


async def test_packed_data_arrives_as_it_was_sent(t3):
    raw = b"\x1f\x8b not really gzip"
    answer = await t3.post(f"{MOUNT}/api/echo", data=raw, headers={**FROM_HA, "Content-Encoding": "gzip"})
    assert await answer.read() == raw


async def test_websocket_both_ways(t3):
    async with t3.ws_connect(f"{MOUNT}/ws?x=1", protocols=["t3"], headers=FROM_HA) as socket:
        assert socket.protocol == "t3"
        await socket.send_str("hello")
        assert await socket.receive_str() == "hello"
        await socket.send_bytes(b"\0" * 3_000_000)
        assert len(await socket.receive_bytes()) == 3_000_000


async def test_refuses_a_path_with_a_script_in_it(t3):
    """It is put in the page."""
    answer = await t3.get(f"{MOUNT}/", headers={"X-Ingress-Path": '/x"><script>'})
    assert answer.status == 400


@pytest.mark.parametrize(
    ("kind", "before", "after"),
    [
        ("text/javascript", "m=function(e){return`/`+e}", "m=function(e){return`/b/`+e}"),
        ("text/javascript", "new Worker(`/assets/w.js`)", "new Worker(`/b/assets/w.js`)"),
        ("text/javascript", "window.location.reload()", "window.__t3.reload()"),
        ("text/javascript", 'fetch("/api/z")', 'fetch("/api/z")'),
        ("text/css", "a{src:url(/assets/f.woff2)}", "a{src:url(/b/assets/f.woff2)}"),
        ("application/manifest+json", '{"src": "/i.png"}', '{"src": "/b/i.png"}'),
    ],
)
def test_paths_in_t3_codes_files(kind, before, after):
    """What t3.js can't do in the browser. The fetch is one that it can."""
    assert rewrite(before, kind, "/b") == after


async def test_files_are_kept_until_t3_code_changes(t3):
    runtime = t3.app_under_test.runtime

    async def times_asked(path, prefix=BASE):
        """How often T3 Code is asked when the browser asks twice."""
        before = len(t3.t3)
        for _ in range(2):
            text = await (await t3.get(f"{MOUNT}{path}", headers={"X-Ingress-Path": prefix})).text()
        assert "/assets/" not in path or f'"{prefix}{MOUNT}/assets/b.js"' in text
        return len(t3.t3) - before

    runtime.version = "1"
    assert await times_asked("/assets/a.js") == 1
    assert await times_asked("/assets/a.js", "/other") == 1, "another path needs another file"
    assert await times_asked("/") == 2, "only files with a hash in their name may be kept"
    runtime.version = "2"
    assert await times_asked("/assets/a.js") == 1, "the file of the old version was used"


async def test_which_linked_machine_gets_what_is_said(tmp_path):
    links = [{"environmentId": "m1", "status": "reachable", "access": "auto"}]

    async def call(tool, arguments=None, timeout=60):
        return {"links": list(links)}

    async with aiohttp.ClientSession() as http:
        app = App(tmp_path, http)
        app.client.call = call
        await app.refresh_link()
        assert app.settings.machine == "m1", "the only one"
        links.append({"environmentId": "m2", "status": "reachable", "access": "read-only"})
        await app.refresh_link()
        assert app.settings.machine == "m1", "a new one must not take over"
        await app.choose("m2")
        assert app.settings.machine == "m2"
        assert app.client.access == "read-only"
        app.settings.machine = ""
        await app.refresh_link()
        assert app.settings.machine == "", "with two, the user chooses"
