"""Shows T3 Code's own web interface inside Home Assistant.

T3 Code expects to be at the root of an address, but Home Assistant puts an app
under a long path. So the paths in its files are changed on the way, and
``static/t3.js`` does the same for what the page asks for while it runs.
Home Assistant has already checked who it is, so this also signs in.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web
from multidict import CIMultiDict
from yarl import URL

from .environments import Environments
from .runtime import Runtime, RuntimeProblem
from .settings import Store

_LOGGER = logging.getLogger(__name__)
SHIM = (Path(__file__).with_name("static") / "t3.js").read_text()
STAMP = hashlib.sha256(SHIM.encode() + Path(__file__).read_bytes()).hexdigest()[:8]
"""In the address, so a browser doesn't mix files that an older app has changed."""
MOUNT = f"/t3-{STAMP}"
PREFIX = re.compile(r"(/[\w.~-]+)*")
ELSEWHERE = re.compile(r"/~env/(\w+)(/.*)")
"""Another machine's T3 Code, see environments.py."""
SESSION = "t3_session"
KEEP = 48 << 20
"""Bytes of T3 Code's own files kept in memory, ready to send. A page needs about 5 MB of them."""
REWRITTEN = ("text/html", "text/css", "text/javascript", "application/javascript", "application/manifest+json")

# Headers that are not passed on. HOP: they are about one connection. NOT_ASKED: not to T3 Code, as they are about
# the browser or Home Assistant. NOT_ANSWERED: not to the browser, as the sign-in stays here and the length changes.
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer",
       "transfer-encoding", "upgrade"}  # fmt: skip
NOT_ASKED = HOP | {"host", "origin", "referer", "cookie", "accept-encoding", "content-length", "x-ingress-path",
                   "x-hass-source", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "forwarded"}  # fmt: skip
NOT_ANSWERED = HOP | {"set-cookie", "content-length", "content-encoding"}


class Proxy:
    def __init__(
        self, runtime: Runtime, session: aiohttp.ClientSession, store: Store, environments: Environments
    ) -> None:
        self.runtime = runtime
        self.environments = environments
        self._session = session
        self._store = store
        self._cookies: dict[str, str] = store.load_dict()
        self._checked = False
        self._lock = asyncio.Lock()
        self._files: dict[tuple[str, str], tuple[CIMultiDict[str], bytes]] = {}
        """Changed files by address and place. Their names have a hash in them, so they stay the same."""
        self._files_of: str | None = None
        """The version of T3 Code that these files are from."""
        self._files_size = 0

    async def handle(self, request: web.Request) -> web.StreamResponse:
        if not self.runtime.running:
            raise web.HTTPServiceUnavailable(text="T3 Code is not running yet.")
        prefix = request.headers.get("X-Ingress-Path", "")
        if not PREFIX.fullmatch(prefix):
            raise web.HTTPBadRequest(text="Bad path")
        base = prefix + MOUNT
        path = request.rel_url.raw_path.removeprefix(MOUNT) or "/"
        server, machine = self.runtime.url, None
        if elsewhere := ELSEWHERE.fullmatch(path):
            machine = self.environments.find(elsewhere[1])
            if machine is None:
                raise web.HTTPNotFound(text="That machine is not connected any more.")
            server, path = machine["url"], elsewhere[2]
        target = URL(
            server + path + (f"?{request.rel_url.raw_query_string}" if request.query_string else ""),
            encoded=True,
        )
        if machine is None and (kept := self._kept(request, path, base)):
            return kept
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return await self._socket(request, target, machine)
        if machine is None:
            await self._sign_in(again=path == "/")
        headers = self._headers(request, machine)
        version = self.runtime.version
        try:
            async with self._session.request(
                request.method,
                target,
                headers=headers,
                data=request.content if request.can_read_body else None,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=10),
            ) as answer:
                return await self._answer(request, answer, base, machine is None, version)
        except aiohttp.ClientError as err:
            raise web.HTTPBadGateway(text="T3 Code does not answer.") from err

    def _kept(self, request: web.Request, path: str, base: str) -> web.Response | None:
        if self._files_of != self.runtime.version:
            self._files, self._files_of, self._files_size = {}, self.runtime.version, 0
        if request.method != "GET" or "Range" in request.headers or (path, base) not in self._files:
            return None
        headers, body = self._files[path, base]
        return web.Response(headers=headers.copy(), body=body)

    def _keep(self, path: str, base: str, version: str | None, headers: CIMultiDict[str], body: bytes) -> None:
        # T3 Code may have been updated while this file was on its way.
        same = version is not None and version == self.runtime.version == self._files_of
        if same and (path, base) not in self._files and self._files_size + len(body) <= KEEP:
            self._files[path, base] = headers.copy(), body
            self._files_size += len(body)

    def _headers(self, request: web.Request, machine: dict[str, Any] | None) -> CIMultiDict[str]:
        listed = {name.strip().lower() for name in request.headers.get("Connection", "").split(",")}
        headers = CIMultiDict(
            (k, v) for k, v in request.headers.items() if k.lower() not in NOT_ASKED | listed and k.isascii()
        )
        for name in [k for k in headers if k.lower().startswith(("sec-websocket", "x-remote-user"))]:
            headers.popall(name, None)
        headers["Accept-Encoding"] = "identity"
        if machine is None:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self._cookies.items())
        else:
            headers.popall("DPoP", None)
            headers["Authorization"] = f"Bearer {machine['token']}"
        return headers

    async def _answer(
        self, request: web.Request, answer: aiohttp.ClientResponse, base: str, ours: bool, version: str | None
    ) -> web.StreamResponse:
        """``ours``: from the T3 Code in this app, not from another machine."""
        if ours:
            self._keep_cookies(answer)
        headers = self._answer_headers(answer, base)
        # Files that agents made come from /api/ and are not T3 Code's own, so they stay as they are.
        path = request.rel_url.raw_path.removeprefix(MOUNT)
        own = ours and not path.startswith("/api/") and answer.status == 200 and request.method == "GET"
        if own and answer.content_type in REWRITTEN:
            headers.popall("ETag", None)
            headers.popall("Last-Modified", None)
            text = rewrite(await answer.text("utf-8"), answer.content_type, base, self.environments.for_page())
            body = text.encode()
            if path.startswith("/assets/") and "immutable" in headers.get("Cache-Control", ""):
                self._keep(path, base, version, headers, body)
            return web.Response(status=200, headers=headers, body=body)
        if length := answer.headers.get("Content-Length"):
            headers["Content-Length"] = length
        response = web.StreamResponse(status=answer.status, reason=answer.reason, headers=headers)
        await response.prepare(request)
        async for chunk in answer.content.iter_any():
            await response.write(chunk)
        await response.write_eof()
        return response

    @staticmethod
    def _answer_headers(answer: aiohttp.ClientResponse, base: str) -> CIMultiDict[str]:
        headers = CIMultiDict((k, v) for k, v in answer.headers.items() if k.lower() not in NOT_ANSWERED)
        # Only Home Assistant's own page may show it, as T3 Code itself allows no page at all.
        if policy := headers.get("Content-Security-Policy"):
            headers["Content-Security-Policy"] = policy.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
        if headers.get("X-Frame-Options", "").upper() == "DENY":
            headers["X-Frame-Options"] = "SAMEORIGIN"
        where = headers.get("Location", "")
        if where.startswith("/") and not where.startswith("//"):
            headers["Location"] = base + where
        return headers

    async def _socket(self, request: web.Request, target: URL, machine: dict[str, Any] | None) -> web.StreamResponse:
        if machine is None:
            await self._sign_in()
        asked = [p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()]
        try:
            there = await self._session.ws_connect(
                target,
                protocols=asked,
                headers=self._headers(request, machine),
                max_msg_size=0,
                autoping=True,
                heartbeat=30,
            )
        except aiohttp.WSServerHandshakeError as err:
            raise web.HTTPBadGateway(text=f"T3 Code refused the connection ({err.status}).") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise web.HTTPBadGateway(text="T3 Code does not answer.") from err
        async with there:
            here = web.WebSocketResponse(
                protocols=[there.protocol] if there.protocol else (), max_msg_size=0, heartbeat=30
            )
            await here.prepare(request)
            ways = [asyncio.create_task(pass_on(here, there)), asyncio.create_task(pass_on(there, here))]
            try:
                await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for way in ways:
                    way.cancel()
                await asyncio.gather(*ways, return_exceptions=True)
                await here.close(code=closing_code(there.close_code))
        return here

    # -------------------------------------------------------------- sign in

    async def _sign_in(self, again: bool = False) -> None:
        """Be signed in as the owner of the T3 Code in this app. ``again``: look whether that still holds."""
        async with self._lock:
            if self._cookies and self._checked and not again:
                return
            try:
                if self._cookies and await self._signed_in():
                    self._checked = True
                    return
                code = await self.runtime.pairing_code()
                self._cookies = {}
                async with self._session.post(
                    f"{self.runtime.url}/api/auth/browser-session",
                    json={"credential": code},
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as answer:
                    self._keep_cookies(answer)
                    if answer.status != 200 or not self._cookies:
                        raise RuntimeProblem(f"T3 Code refused the sign-in ({answer.status}).")
                self._checked = True
                _LOGGER.info("Signed in to T3 Code's web interface")
            except (aiohttp.ClientError, TimeoutError) as err:
                raise web.HTTPBadGateway(text="T3 Code does not answer.") from err
            except RuntimeProblem as err:
                raise web.HTTPBadGateway(text=str(err)) from err

    async def _signed_in(self) -> bool:
        cookie = "; ".join(f"{k}={v}" for k, v in self._cookies.items())
        async with self._session.get(
            f"{self.runtime.url}/api/auth/session", headers={"Cookie": cookie}, timeout=aiohttp.ClientTimeout(total=10)
        ) as answer:
            self._keep_cookies(answer)
            return answer.status == 200 and bool((await answer.json(content_type=None)).get("authenticated"))

    def _keep_cookies(self, answer: aiohttp.ClientResponse) -> None:
        """The sign-in stays in the app. The browser never gets it."""
        before = dict(self._cookies)
        for line in answer.headers.getall("Set-Cookie", []):
            try:
                found = SimpleCookie(line)
            except CookieError:
                continue
            for name, one in found.items():
                if not name.startswith(SESSION):
                    continue
                if one.value and one["max-age"] != "0":
                    self._cookies[name] = one.value
                else:
                    self._cookies.pop(name, None)
        if self._cookies != before:
            self._store.save(self._cookies)


async def pass_on(source: Any, to: Any) -> None:
    """Send what comes from one websocket to the other, until it ends."""
    async for message in source:
        if message.type is aiohttp.WSMsgType.TEXT:
            await to.send_str(message.data)
        elif message.type is aiohttp.WSMsgType.BINARY:
            await to.send_bytes(message.data)


def closing_code(theirs: int | None) -> int:
    """The code to close a websocket with, as the other side did. Some codes only have a meaning inside a browser."""
    code = theirs or 1000
    may_be_sent = code < 1004 or 1007 <= code <= 1014 or code >= 3000
    return code if may_be_sent else 1001


def rewrite(text: str, kind: str, base: str, machines: list[dict[str, str]] | None = None) -> str:
    """Put ``base`` before the paths in one of T3 Code's own files.

    This knows how T3 Code's build tool, Vite, writes them. A new T3 Code that is built differently can need a change here.
    """
    if kind == "text/html":
        text = re.sub(r"""(\b(?:src|href)=["'])/(?!/)""", rf"\1{base}/", text)
        script = SHIM.replace('"%BASE%"', json.dumps(base), 1)
        script = script.replace('"%MACHINES%"', json.dumps(machines or []).replace("<", "\\u003c"), 1)
        return text.replace("<head>", f"<head>\n<script>{script}</script>", 1)
    if kind == "application/manifest+json":
        return re.sub(r'(":\s*")/(?!/)', rf"\1{base}/", text)
    # Most files have none of these, and looking for plain text is many times faster than a pattern.
    if "/assets/" in text:
        text = re.sub(r"""(["'`(])/assets/""", rf"\1{base}/assets/", text)
    if kind == "text/css":
        return text
    # Vite's own function that makes the address of a part that is loaded later.
    if any(root in text for root in ("`/`+", "'/'+", '"/"+')):
        text = re.sub(r"""(function\((\w+)\)\{return)\s*(["'`])/\3\+\2\}""", rf"\1`{base}/`+\2}}", text)
    if ".location.reload(" in text:
        text = re.sub(r"\b(?:window|document)\.location\.reload\(", "window.__t3.reload(", text)
    if "window.location." in text:
        text = re.sub(r"\bwindow\.location\.(assign|replace)\(", r"window.__t3.\1(", text)
    return text
