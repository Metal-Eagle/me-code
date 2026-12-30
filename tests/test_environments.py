"""Machines the app stays signed in to, with a stand-in for their T3 Code."""

import aiohttp
import pytest
from aiohttp import web
from mecode.app import App
from mecode.environments import RENEW_AFTER, short
from mecode.proxy import MOUNT, rewrite
from mecode.web import make_web

FROM_HA = {"X-Ingress-Path": "/api/hassio_ingress/abc"}


@pytest.fixture
async def machine(aiohttp_server):
    """A T3 Code where a code works once and the newest sign-in is the last in ``tokens``."""
    seen, codes, tokens = [], ["FIRST"], []

    def signed_in(request):
        return request.headers.get("Authorization") in [f"Bearer {token}" for token in tokens]

    async def about(_):
        return web.json_response({"environmentId": "m1", "label": "Big </script> box"})

    async def token(request):
        code = (await request.post())["subject_token"]
        if code not in codes:
            return web.json_response({}, status=401)
        codes.remove(code)
        tokens.append(f"token{len(tokens)}")
        return web.json_response({"access_token": tokens[-1], "expires_in": 30 * 24 * 3600})

    async def pair(request):
        if not signed_in(request):
            return web.json_response({}, status=401)
        codes.append(f"code{len(tokens)}")
        return web.json_response({"credential": codes[-1]})

    async def rest(request):
        seen.append(request)
        return web.json_response({"sessionId": "s1"}, status=200 if signed_in(request) else 401)

    fake = web.Application()
    fake.router.add_get("/.well-known/t3/environment", about)
    fake.router.add_post("/oauth/token", token)
    fake.router.add_post("/api/auth/pairing-token", pair)
    fake.router.add_route("*", "/{path:.*}", rest)
    server = await aiohttp_server(fake)
    server.seen, server.tokens, server.codes = seen, tokens, codes
    return server


@pytest.fixture
async def app(tmp_path, monkeypatch):
    async with aiohttp.ClientSession() as http:
        made = App(tmp_path, http)
        monkeypatch.setattr(type(made.runtime), "running", True)
        yield made


async def test_the_sign_in_stays_in_the_app(app, machine, aiohttp_client):
    """The browser sends something that is worth nothing, and the app puts the real sign-in in its place."""
    await app.environments.add(str(machine.make_url("/")), "FIRST")
    client = await aiohttp_client(make_web(app, "1", {"127.0.0.1"}))
    from_browser = {"Authorization": "Bearer kept-in-the-app", "DPoP": "x", "Cookie": "ha=secret"}
    await client.get(f"{MOUNT}/~env/{short('m1')}/api/thing?x=1", headers={**FROM_HA, **from_browser})
    asked = machine.seen[-1]
    assert asked.path_qs == "/api/thing?x=1"
    assert asked.headers["Authorization"] == "Bearer token0"
    assert "Cookie" not in asked.headers
    assert "DPoP" not in asked.headers
    assert "token0" not in await (await client.get("/api/state")).text()


async def test_what_t3_codes_page_knows_of_a_machine(app, machine):
    await app.environments.add(str(machine.make_url("/")), "FIRST")
    page = rewrite("<html><head></head></html>", "text/html", "/b", app.environments.for_page())
    assert short("m1") in page
    assert "token0" not in page
    assert page.count("</script>") == 1, "the machine's name ended the script"


async def test_the_sign_in_is_renewed_before_it_ends(app, machine):
    await app.environments.add(str(machine.make_url("/")), "FIRST")
    known = app.environments.known["m1"]
    await app.environments.renew()
    assert known["token"] == "token0", "it was renewed too early"
    known["made"] -= RENEW_AFTER + 1
    await app.environments.renew()
    assert known["token"] == "token1"
    assert app.environments._store.load({})["m1"]["token"] == "token1", "it is lost after a restart"
    assert machine.seen[-1].path == "/api/auth/clients/revoke", "the old sign-in still works"


async def test_the_sign_in_is_kept_when_renewing_fails(app, machine):
    await app.environments.add(str(machine.make_url("/")), "FIRST")
    app.environments.known["m1"]["made"] = 0
    machine.tokens.clear()
    await app.environments.renew()
    assert app.environments.known["m1"]["token"] == "token0"


async def test_one_code_shows_and_links_a_machine(app, machine, monkeypatch):
    links, ran = [], []

    async def call(tool, arguments=None, timeout=60):
        return {"links": list(links)}

    async def command(*args, timeout=60):
        ran.append(args)
        links.append({"environmentId": "m1", "status": "reachable", "access": args[-1]})
        return "linked m1"

    app.client.call = call
    monkeypatch.setattr(app.runtime, "command", command)
    url = str(machine.make_url("/"))
    await app.connect(url, "FIRST", "auto", show=True)
    assert app.settings.machine == "m1"
    assert ran[0][-3:] == ("code1", "--access", "auto"), "a code works once, so the link needs its own"
    machine.codes.append("AGAIN")
    await app.connect(url, "AGAIN", "auto", show=True)
    assert len(ran) == 1, "it was linked again, while the link was there already"
    await app.disconnect()
    assert app.environments.known == {}
