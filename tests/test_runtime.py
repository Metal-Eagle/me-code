"""Getting T3 Code, updating it, and going back when a version does not start."""

import asyncio
import hashlib
import io
import tarfile
import time
from itertools import pairwise

import pytest
from aiohttp import ClientSession, web
from conftest import until
from mecode import runtime
from mecode.app import App, read_pairing
from mecode.runtime import Runtime, RuntimeProblem, older, scrub

# Writes its version in its data, as the real one changes its database. 3.0.0 does not start.
FAKE = """#!/usr/bin/env python3
import sys, pathlib
from http.server import BaseHTTPRequestHandler, HTTPServer
VERSION = "{version}"
base = pathlib.Path(sys.argv[sys.argv.index("--base-dir") + 1])
(base / "used-by").write_text(VERSION)
if VERSION == "3.0.0":
    sys.exit("token=verysecret can not start")
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
"""


def release(version, extra=None):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name, text in {"top/t3": FAKE.format(version=version), **(extra or {})}.items():
            info = tarfile.TarInfo(name)
            info.size = len(text)
            tar.addfile(info, io.BytesIO(text.encode()))
    return raw.getvalue()


@pytest.fixture
async def host(aiohttp_server, monkeypatch):
    """The official places, as a small server here."""
    files = {v: release(v) for v in ("1.0.0", "2.0.0", "3.0.0")}
    files["4.0.0"] = release("4.0.0", {"../../escape": "x"})
    tags = {"latest": "1.0.0", "nightly": "2.0.0"}
    damaged, tested = set(), {}

    async def get_tags(_):
        return web.json_response(tags)

    async def get_tested(_):
        return web.json_response(tested) if tested else web.Response(status=404)

    async def sums(request):
        version = request.match_info["v"]
        good = hashlib.sha256(files[version]).hexdigest()
        return web.Response(text=f"{good}  t3-{version}-linux-x64.tar.gz\n")

    async def file(request):
        version = request.match_info["v"]
        return web.Response(body=files[version] + (b"x" if version in damaged else b""))

    made = web.Application()
    made.router.add_get("/tags", get_tags)
    made.router.add_get("/tested", get_tested)
    made.router.add_get("/r/v{v}/SHA256SUMS", sums)
    made.router.add_get("/r/v{v}/{name}", file)
    server = await aiohttp_server(made)
    monkeypatch.setattr(runtime, "TAGS_URL", str(server.make_url("/tags")))
    monkeypatch.setattr(runtime, "TESTED_URL", str(server.make_url("/tested")))
    monkeypatch.setattr(runtime, "RELEASE_URL", str(server.make_url("/r")))
    monkeypatch.setattr(runtime.platform, "machine", lambda: "x86_64")
    server.tags, server.damaged, server.tested = tags, damaged, tested
    return server


@pytest.fixture
async def session():
    async with ClientSession() as made:
        yield made


@pytest.fixture
async def t3(host, session, tmp_path, unused_tcp_port):
    made = Runtime(tmp_path, session, unused_tcp_port)
    yield made
    await made.stop()


async def test_refuses_a_version_that_is_a_path(t3, host):
    """The version comes from npm, and becomes part of a folder's name."""
    host.tags["latest"] = "../../x"
    with pytest.raises(RuntimeProblem, match="no stable release"):
        await t3.newest("stable")


async def test_holds_back_a_version_that_did_not_pass_the_test(t3, host):
    host.tags["latest"] = "2.0.0"
    host.tested.update(checked=time.time(), stable="1.0.0")
    assert await t3.newest("stable") == "1.0.0"
    assert await t3.newest("2.0.0") == "2.0.0", "the user can still choose exactly that version"


@pytest.mark.parametrize(
    "tested",
    [
        pytest.param({}, id="no list"),
        pytest.param({"checked": time.time() - 4 * 24 * 3600, "stable": "1.0.0"}, id="an old list"),
        pytest.param({"checked": time.time(), "nightly": "1.0.0"}, id="nothing for this channel"),
        pytest.param({"checked": time.time(), "stable": "../../x"}, id="a path"),
    ],
)
async def test_gets_updates_without_a_usable_list_of_tested_versions(t3, host, tested):
    host.tags["latest"] = "2.0.0"
    host.tested.update(tested)
    assert await t3.newest("stable") == "2.0.0"


async def test_stands_still_during_a_backup_and_goes_on(t3, monkeypatch):
    await t3.switch("1.0.0")
    process = t3._process.pid
    await t3.pause()
    assert runtime.stands_still(process), "its database can change while it is copied"
    t3.resume()
    assert await t3.answers()
    assert t3._process.pid == process, "it was started again"

    monkeypatch.setattr(runtime, "PAUSE_AT_MOST", 0.05)
    await t3.pause()
    await until(lambda: not runtime.stands_still(process), "going on when nobody says the backup is over")


async def test_stops_at_once_while_it_stands_still(t3):
    """Home Assistant kills the app when it takes too long."""
    await t3.switch("1.0.0")
    await t3.pause()
    async with asyncio.timeout(3):
        await t3.stop()


async def test_goes_back_with_the_old_data_when_a_version_does_not_start(t3):
    await t3.switch("2.0.0")
    with pytest.raises(RuntimeProblem, match=r"2\.0\.0 is running again"):
        await t3.switch("3.0.0")
    assert t3.running
    assert t3.version == "2.0.0"
    assert t3.installed() == "2.0.0", "the next start would try the broken version"
    assert (t3.base / "used-by").read_text() == "2.0.0", "the old version got the data of the new one"


async def test_refuses_a_damaged_download(t3, host):
    host.damaged.add("1.0.0")
    with pytest.raises(RuntimeProblem, match="checksum"):
        await t3.install("1.0.0")
    assert list(t3.versions.iterdir()) == []


async def test_refuses_a_download_that_writes_elsewhere(t3, tmp_path):
    with pytest.raises(RuntimeProblem):
        await t3.install("4.0.0")
    assert list(tmp_path.rglob("escape")) == []


def test_order_of_versions():
    order = ["0.1.17", "0.1.18-nightly.20260101.9", "0.1.18-nightly.20260102.10", "0.1.18", "0.2.0"]
    for before, after in pairwise(order):
        assert older(before, after), f"{before} came before {after}"
        assert not older(after, before), f"{after} came after {before}"


@pytest.mark.parametrize("line", ["http://x/pair#token=abc", "Authorization: Bearer abc"])
def test_no_secrets_in_the_log(line):
    assert "abc" not in scrub(line)


async def test_waits_for_a_channel_that_is_behind(host, session, tmp_path, unused_tcp_port):
    """T3 Code can't open data that a newer version has used."""
    app = App(tmp_path, session, unused_tcp_port)
    app.settings.channel = "nightly"
    await app.update()
    app.settings.channel = "stable"
    await app._update_if_idle()
    assert app.runtime.version == "2.0.0"
    with pytest.raises(RuntimeProblem, match="catches up"):
        await app.update()
    await app.close()


async def test_a_version_that_does_not_start_is_tried_once(host, session, tmp_path, unused_tcp_port):
    app = App(tmp_path, session, unused_tcp_port)
    await app.update()
    host.tags["latest"] = "3.0.0"
    with pytest.raises(RuntimeProblem, match=r"1\.0\.0 is running again"):
        await app._update_if_idle()
    await app._update_if_idle()  # Would raise again.
    assert app.runtime.version == "1.0.0"
    await app.close()


async def test_looks_without_updating_when_that_is_off(host, session, tmp_path, unused_tcp_port):
    app = App(tmp_path, session, unused_tcp_port)
    await app.update()
    app.settings.auto_update = False
    host.tags["latest"] = "2.0.0"
    await app._update_if_idle()
    assert app.newest == "2.0.0", "the page can't offer it"
    assert app.runtime.version == "1.0.0"
    await app.close()


async def test_takes_another_channel_at_once(host, session, tmp_path, unused_tcp_port, monkeypatch):
    """And not only when it is time for the next look, up to 12 hours later."""
    monkeypatch.setattr("mecode.app.CHECK_EVERY", 0.05)
    app = App(tmp_path, session, unused_tcp_port)

    async def no_link():
        pass

    monkeypatch.setattr(app, "refresh_link", no_link)
    app.start()
    await until(lambda: app.newest == app.runtime.version == "1.0.0", "the first start", 5)
    app.change_settings({"channel": "nightly"})
    await until(lambda: app.runtime.version == "2.0.0", "the update to the nightly", 5)
    await app.close()


@pytest.mark.parametrize(
    ("address", "code", "expected"),
    [
        ("192.0.2.5", "ABCD1234", ("http://192.0.2.5:3773", "ABCD1234")),
        ("https://t3.example.com", " ABCD ", ("https://t3.example.com", "ABCD")),
        ("http://192.0.2.5:3773/pair#token=ABCD1234", "", ("http://192.0.2.5:3773", "ABCD1234")),
    ],
)
def test_ways_to_give_a_pairing_code(address, code, expected):
    assert read_pairing(address, code) == expected


@pytest.mark.parametrize(
    ("address", "code"),
    [
        pytest.param("", "ABCD", id="no address"),
        pytest.param("host", "", id="no code"),
        pytest.param("host", "--help", id="an option for the command line"),
        pytest.param("file:///etc/passwd", "ABCD", id="a file"),
        pytest.param("http://a:b@host", "ABCD", id="a password in the address"),
    ],
)
def test_refuses_what_is_no_pairing_code(address, code):
    with pytest.raises(ValueError):
        read_pairing(address, code)
