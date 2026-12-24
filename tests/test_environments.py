"""Machines the app stays signed in to, with a stand-in for their T3 Code."""

import json
import time

import aiohttp
import pytest
from aiohttp import web
from t3ha.app import App
from t3ha.environments import RENEW_AFTER, EnvironmentProblem, short
from t3ha.proxy import MOUNT, change
from t3ha.web import make_web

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


async def test_sign_in_stays_in_the_app(app, machine, aiohttp_client):
    await app.environments.add(str(machine.make_url("/")), "FIRST")
    client = await aiohttp_client(make_web(app, "1", {"127.0.0.1"}))
    path = f"{MOUNT}/~env/{short('m1')}/api/thing?x=1"
    mine = {**FROM_HA, "Authorization": "Bearer kept-in-the-app", "DPoP": "x", "Cookie": "ha=secret"}
    assert (await client.get(path, headers=mine)).status == 200
    asked = machine.seen[-1]
    assert asked.path_qs == "/api/thing?x=1" and asked.headers["Authorization"] == "Bearer token0"
    assert "Cookie" not in asked.headers and "DPoP" not in asked.headers
    assert (await client.get(f"{MOUNT}/~env/000000000000/api/thing", headers=FROM_HA)).status == 404
    page = change("<html><head></head></html>", "text/html", "/b", app.environments.for_page())
    assert short("m1") in page and "token0" not in page and page.count("</script>") == 1
    assert "token0" not in await (await client.get("/api/state")).text()


async def test_wrong_code(app, machine):
    with pytest.raises(EnvironmentProblem, match="did not accept"):
        await app.environments.add(str(machine.make_url("/")), "WRONG")
    assert not app.environments.known


async def test_renewed_before_it_ends(app, machine):
    await app.environments.add(str(machine.make_url("/")), "FIRST")
    one = app.environments.known["m1"]
    await app.environments.renew()
    assert one["token"] == "token0"
    one["made"] -= RENEW_AFTER + 1
    await app.environments.renew()
    assert one["token"] == "token1" and time.time() - one["made"] < 60
    assert json.loads((app.environments._store.path).read_text())["m1"]["token"] == "token1"
    ended = machine.seen[-1]
    assert ended.path == "/api/auth/clients/revoke" and ended.headers["Authorization"] == "Bearer token1"
    one["made"] = 0
    machine.tokens.clear()
    await app.environments.renew()
    assert one["token"] == "token1", "a machine that refuses now is tried again later"


async def test_one_code_shows_and_links(app, machine, monkeypatch):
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
    assert app.settings.machine == "m1" and ran[0][-3:] == ("code1", "--access", "auto")
    machine.codes.append("AGAIN")
    await app.connect(url, "AGAIN", "auto", show=True)
    assert len(ran) == 1, "the link was there already"
    await app.disconnect()
    assert not app.environments.known
