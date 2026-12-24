"""Talks to a T3 Code server over MCP: the one in this app, or the user's own machine.

The server in this app only trusts signed-in clients. This app owns the server, so it makes
its own one-time code and signs in with that: nobody has to do it by hand.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
from typing import Any

import aiohttp

from . import APP_NAME
from .environments import EnvironmentProblem, Environments
from .runtime import Runtime, RuntimeProblem

_LOGGER = logging.getLogger(__name__)

REDIRECT = "http://127.0.0.1:9/signed-in"
PROTOCOL = "2025-06-18"
"""The version of MCP."""


class ToolProblem(Exception):
    """T3 Code refused or failed a request."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


T3_PROBLEMS = (ToolProblem, RuntimeProblem)
"""What a call to T3 Code raises. The text is for the user."""


class NotSignedIn(ToolProblem):
    """The app has no sign-in of its own at the user's machine, only a link."""

    def __init__(self) -> None:
        super().__init__("The app is not signed in to your machine.")


class Client:
    """The T3 Code server in this app."""

    def __init__(self, runtime: Runtime, session: aiohttp.ClientSession, access: str = "auto") -> None:
        self.runtime = runtime
        self.access = access
        self._session = session
        self._token: str | None = None
        self._mcp_session: str | None = None
        self._ready = False
        self._id = 0
        self._lock = asyncio.Lock()

    @property
    def url(self) -> str:
        return self.runtime.url

    async def _code(self) -> str:
        """A one-time code to sign in with."""
        return await self.runtime.pairing_code()

    def forget(self) -> None:
        """Sign in again at the next request (the server or the access changed)."""
        self._token = self._mcp_session = None
        self._ready = False

    async def call(self, tool: str, arguments: dict[str, Any] | None = None, timeout: float = 60) -> Any:
        """Call one of T3 Code's tools and return its data. Raises one of T3_PROBLEMS."""
        for attempt in (1, 2):
            try:
                await self._connect()
                answer = await self._send("tools/call", {"name": tool, "arguments": arguments or {}}, timeout=timeout)
                break
            except _SignInAgain:
                self.forget()
                if attempt == 2:
                    raise ToolProblem("T3 Code did not accept the sign-in.") from None
        if error := answer.get("error"):
            raise ToolProblem(str(error.get("message", error)))
        result = answer.get("result", {})
        data = result.get("structuredContent")
        if data is None:
            data = "\n".join(part.get("text", "") for part in result.get("content", []))
            try:
                data = json.loads(data)
            except ValueError:
                pass
        if result.get("isError"):
            if isinstance(data, dict):
                raise ToolProblem(str(data.get("message", data)), str(data.get("code", "")))
            raise ToolProblem(str(data))
        return data

    # -------------------------------------------------------------- sign in

    async def _connect(self) -> None:
        async with self._lock:
            if self._ready:
                return
            try:
                if self._token is None:
                    self._token = await self._sign_in()
                await self._send(
                    "initialize",
                    {
                        "protocolVersion": PROTOCOL,
                        "capabilities": {},
                        "clientInfo": {"name": APP_NAME, "version": "1"},
                    },
                )
                await self._send("notifications/initialized", {}, notification=True)
            except (aiohttp.ClientError, TimeoutError, KeyError) as err:
                raise ToolProblem(f"T3 Code does not answer: {err}") from err
            self._ready = True

    async def _sign_in(self) -> str:
        """The OAuth sign-in of T3 Code's MCP server: register, approve with a code, get a token."""
        base = self.url
        registered = await self._post(
            f"{base}/oauth/mcp/register",
            json={"client_name": APP_NAME, "redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none"},
        )
        verifier = secrets.token_urlsafe(32)
        digest = hashlib.sha256(verifier.encode()).digest()
        request = {
            "response_type": "code",
            "client_id": registered["client_id"],
            "redirect_uri": REDIRECT,
            "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
            "code_challenge_method": "S256",
            "state": secrets.token_urlsafe(8),
            "resource": f"{base}/mcp",
        }
        code = await self._code()
        approved = await self._post(
            f"{base}/oauth/mcp/decision",
            json={
                "authorization": request,
                "decision": {"_tag": "pairing-code", "access": self.access, "code": code},
            },
        )
        back = re.search(r"[?&]code=([^&]+)", approved.get("redirectTo", ""))
        if back is None:
            raise ToolProblem("T3 Code did not approve this app.")
        token = await self._post(
            f"{base}/oauth/mcp/token",
            data={
                "grant_type": "authorization_code",
                "code": back[1],
                "redirect_uri": REDIRECT,
                "client_id": registered["client_id"],
                "code_verifier": verifier,
                "resource": f"{base}/mcp",
            },
        )
        _LOGGER.info("Signed in to T3 Code's tools")
        return token["access_token"]

    async def _post(self, url: str, **body: Any) -> dict[str, Any]:
        async with self._session.post(url, timeout=aiohttp.ClientTimeout(total=30), **body) as answer:
            if answer.status >= 400:
                raise ToolProblem(f"T3 Code refused the sign-in ({answer.status}).")
            return await answer.json(content_type=None)

    # ------------------------------------------------------------- requests

    async def _send(
        self, method: str, params: dict[str, Any], notification: bool = False, timeout: float = 60
    ) -> dict[str, Any]:
        self._id += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notification:
            message["id"] = self._id
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL,
        }
        if self._mcp_session:
            headers["Mcp-Session-Id"] = self._mcp_session
        try:
            async with self._session.post(
                f"{self.url}/mcp",
                json=message,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as answer:
                if answer.status == 401 or (answer.status == 404 and self._mcp_session):
                    raise _SignInAgain
                self._mcp_session = answer.headers.get("Mcp-Session-Id", self._mcp_session)
                text = await answer.text()
                if notification:
                    return {}
                if answer.status >= 400:
                    raise ToolProblem(f"T3 Code answered with an error ({answer.status}).")
        except (aiohttp.ClientError, TimeoutError) as err:
            self._ready = False
            self._mcp_session = None
            raise ToolProblem(f"T3 Code does not answer: {err or 'too slow'}") from err
        return read_answer(text, message["id"])


class MachineClient(Client):
    """The user's own machine, with the sign-in that also shows its threads. See environments.py.

    T3 Code lets a link answer only the threads that link started. The app uses this
    one just to find questions and to answer them.
    """

    def __init__(self, environments: Environments, machine: str, session: aiohttp.ClientSession) -> None:
        self.environments = environments
        self.machine = machine
        self.access = "full-access"
        self._session = session
        self._token = environments.known[machine].get("tools")
        self._mcp_session = None
        self._ready = False
        self._id = 0
        self._lock = asyncio.Lock()

    @property
    def url(self) -> str:
        if self.machine not in self.environments.known:
            raise NotSignedIn
        return self.environments.known[self.machine]["url"]

    async def _code(self) -> str:
        try:
            return await self.environments.code(self.machine)
        except (EnvironmentProblem, KeyError) as err:
            raise ToolProblem(f"Could not sign in to your machine: {err}") from err

    async def _sign_in(self) -> str:
        """Keep it, or that machine gets another client in its list at every start."""
        token = await super()._sign_in()
        self.environments.keep_tools(self.machine, token)
        return token


class _SignInAgain(Exception):
    pass


def read_answer(text: str, wanted: int) -> dict[str, Any]:
    """The JSON-RPC answer, sent as plain JSON or as an event stream."""
    if text.lstrip().startswith("{"):
        return json.loads(text)
    for block in re.split(r"\r?\n\r?\n", text):
        data = "\n".join(line[5:].lstrip() for line in block.splitlines() if line.startswith("data:"))
        if data:
            message = json.loads(data)
            if message.get("id") == wanted:
                return message
    raise ToolProblem("T3 Code gave an empty answer.")
