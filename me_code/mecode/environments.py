"""Machines whose projects and threads show in T3 Code's own page, in every browser.

T3 Code keeps such a connection per browser. Here the app signs in once, keeps
that to itself, and passes everything on, so it also works over https and from
outside. ``static/t3.js`` tells T3 Code's page about them.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import Any

import aiohttp

from . import APP_NAME
from .settings import Store

_LOGGER = logging.getLogger(__name__)
DAY = 24 * 3600
RENEW_AFTER = 7 * DAY
"""A sign-in ends after 30 days, however much it is used. So take a new one well before."""
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"  # noqa: S105 a kind of token, not a token


class EnvironmentProblem(ValueError):
    """The machine did not accept the app. The text is for the user."""


def short(machine: str) -> str:
    """A name for a machine that says nothing about it. Its real id stays in the app."""
    return hashlib.sha256(machine.encode()).hexdigest()[:12] if machine else ""


class Environments:
    def __init__(self, session: aiohttp.ClientSession, store: Store) -> None:
        self._session = session
        self._store = store
        self.known: dict[str, dict[str, Any]] = store.load_dict()
        """Id -> url, label, token, when it was made and when it ends."""

    def find(self, name: str) -> dict[str, Any] | None:
        return next((one for machine, one in self.known.items() if short(machine) == name), None)

    def for_page(self) -> list[dict[str, str]]:
        """What T3 Code's page has to know. The sign-in is not in it."""
        return [{"id": machine, "name": short(machine), "label": one["label"]} for machine, one in self.known.items()]

    async def add(self, url: str, code: str) -> str:
        """Sign in with a pairing code. It works once and is not kept."""
        url = url.rstrip("/")
        found = await self._ask("GET", f"{url}/.well-known/t3/environment")
        machine = str(found.get("environmentId", ""))
        if not re.fullmatch(r"[\w.-]{1,128}", machine):
            raise EnvironmentProblem("There is no T3 Code at that address.")
        self.known[machine] = {"url": url, "label": str(found.get("label") or machine), **await self._trade(url, code)}
        self._store.save(self.known)
        return machine

    async def code(self, machine: str) -> str:
        """A new pairing code for a machine the app is signed in to."""
        one = self.known[machine]
        made = await self._ask(
            "POST",
            f"{one['url']}/api/auth/pairing-token",
            json={"label": APP_NAME},
            headers={"Authorization": f"Bearer {one['token']}"},
        )
        return str(made["credential"])

    async def renew(self) -> None:
        for machine, one in list(self.known.items()):
            if time.time() - one["made"] < RENEW_AFTER:
                continue
            try:
                fresh = await self._trade(one["url"], await self.code(machine))
            except (EnvironmentProblem, KeyError) as err:
                _LOGGER.warning("Could not renew the sign-in at %s: %s", one["label"], err)
                continue
            if self.known.get(machine) is one:
                old = one["token"]
                one.update(fresh)
                self._store.save(self.known)
                await self._end(one["url"], old, one["token"])

    async def _end(self, url: str, old: str, new: str) -> None:
        """End the sign-in that was replaced. T3 Code lets no one end their own, so the new one does it."""
        try:
            session = await self._ask("GET", f"{url}/api/auth/session", headers={"Authorization": f"Bearer {old}"})
            await self._ask(
                "POST",
                f"{url}/api/auth/clients/revoke",
                json={"sessionId": session["sessionId"]},
                headers={"Authorization": f"Bearer {new}"},
            )
        except (EnvironmentProblem, KeyError):
            _LOGGER.info("The replaced sign-in could not be ended. It ends by itself within 30 days.")

    def keep_tools(self, machine: str, token: str) -> None:
        """The sign-in for T3 Code's tools there, see client.py."""
        if one := self.known.get(machine):
            one["tools"] = token
            self._store.save(self.known)

    def remove(self, machine: str) -> None:
        """Forget the sign-in. The user ends it on the machine itself."""
        self.known.pop(machine, None)
        self._store.save(self.known)

    async def _trade(self, url: str, code: str) -> dict[str, Any]:
        got = await self._ask(
            "POST",
            f"{url}/oauth/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "subject_token": code,
                "subject_token_type": "urn:t3:params:oauth:token-type:environment-bootstrap",
                "requested_token_type": ACCESS_TOKEN,
                "client_label": APP_NAME,
            },
        )
        now = time.time()
        return {"token": got["access_token"], "made": now, "ends": now + float(got["expires_in"])}

    async def _ask(self, method: str, url: str, **more: Any) -> dict[str, Any]:
        try:
            async with self._session.request(
                method, url, timeout=aiohttp.ClientTimeout(total=20), allow_redirects=False, **more
            ) as answer:
                if answer.status in (400, 401, 403):
                    raise EnvironmentProblem("That machine did not accept the code. Make a new one with t3 pair.")
                if answer.status >= 300:
                    raise EnvironmentProblem(f"That machine answered with an error ({answer.status}).")
                got = await answer.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, UnicodeDecodeError) as err:
            raise EnvironmentProblem("That machine does not answer at this address.") from err
        except ValueError as err:
            if isinstance(err, EnvironmentProblem):
                raise
            raise EnvironmentProblem("There is no T3 Code at that address.") from err
        return got if isinstance(got, dict) else {}
