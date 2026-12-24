import hashlib
import io
import tarfile

import pytest
from aiohttp import ClientSession, web
from t3ha import runtime
from t3ha.app import App, read_pairing
from t3ha.runtime import Runtime, RuntimeProblem, older, scrub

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
    damaged = set()

    async def get_tags(_):
        return web.json_response(tags)

    async def sums(request):
        version = request.match_info["v"]
        good = hashlib.sha256(files[version]).hexdigest()
        return web.Response(text=f"{good}  t3-{version}-linux-x64.tar.gz\n")

    async def file(request):
        version = request.match_info["v"]
        return web.Response(body=files[version] + (b"x" if version in damaged else b""))

    made = web.Application()
    made.router.add_get("/tags", get_tags)
    made.router.add_get("/r/v{v}/SHA256SUMS", sums)
    made.router.add_get("/r/v{v}/{name}", file)
    server = await aiohttp_server(made)
    monkeypatch.setattr(runtime, "TAGS_URL", str(server.make_url("/tags")))
    monkeypatch.setattr(runtime, "RELEASE_URL", str(server.make_url("/r")))
    monkeypatch.setattr(runtime.platform, "machine", lambda: "x86_64")
    server.tags, server.damaged = tags, damaged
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


async def test_channels(t3, host):
    assert await t3.newest("stable") == "1.0.0"
    assert await t3.newest("nightly") == "2.0.0"
    assert await t3.newest("0.9.1") == "0.9.1"
    with pytest.raises(RuntimeProblem):
        await t3.newest("../x")
    host.tags["latest"] = "../../x"
    with pytest.raises(RuntimeProblem):
        await t3.newest("stable")


async def test_switch_and_roll_back(t3):
    await t3.switch("1.0.0")
    await t3.switch("2.0.0")
    assert t3.running and t3.version == t3.installed() == "2.0.0"
    with pytest.raises(RuntimeProblem, match=r"2\.0\.0 is running again"):
        await t3.switch("3.0.0")
    assert t3.running and t3.version == t3.installed() == "2.0.0"
    assert (t3.base / "used-by").read_text() == "2.0.0"


async def test_damaged_and_unsafe_downloads(t3, host, tmp_path):
    host.damaged.add("1.0.0")
    with pytest.raises(RuntimeProblem, match="checksum"):
        await t3.install("1.0.0")
    with pytest.raises(RuntimeProblem):
        await t3.install("4.0.0")
    assert not list(t3.versions.iterdir()) and not list(tmp_path.rglob("escape"))


def test_older():
    order = ["0.1.17", "0.1.18-nightly.20260101.9", "0.1.18-nightly.20260102.10", "0.1.18", "0.1.19", "0.2.0"]
    for before, after in zip(order, order[1:], strict=False):
        assert older(before, after) and not older(after, before)


def test_scrub():
    assert "abc" not in scrub("http://x/pair#token=abc") + scrub("Authorization: Bearer abc")


async def test_channel_that_is_behind(host, session, tmp_path, unused_tcp_port):
    app = App(tmp_path, session, unused_tcp_port)
    app.settings.channel = "nightly"
    await app.update()
    app.settings.channel = "stable"
    assert await app._update_if_idle() and app.runtime.version == "2.0.0" and app.ahead
    with pytest.raises(RuntimeProblem, match="catches up"):
        await app.update()
    host.tags["latest"] = "3.0.0"
    with pytest.raises(RuntimeProblem):
        await app._update_if_idle()
    assert app.state == "running" and app.runtime.version == "2.0.0"
    assert await app._update_if_idle(), "a version that does not start is not tried again by itself"
    await app.close()


@pytest.mark.parametrize(
    ("address", "code", "expected"),
    [
        ("192.0.2.5", "ABCD1234", ("http://192.0.2.5:3773", "ABCD1234")),
        ("https://t3.example.com", " ABCD ", ("https://t3.example.com", "ABCD")),
        ("http://192.0.2.5:3773/pair#token=ABCD1234", "", ("http://192.0.2.5:3773", "ABCD1234")),
    ],
)
def test_read_pairing(address, code, expected):
    assert read_pairing(address, code) == expected


@pytest.mark.parametrize(
    ("address", "code"),
    [("", "ABCD"), ("host", ""), ("host", "--help"), ("file:///etc/passwd", "ABCD"), ("http://a:b@host", "ABCD")],
)
def test_read_pairing_refuses(address, code):
    with pytest.raises(ValueError):
        read_pairing(address, code)
