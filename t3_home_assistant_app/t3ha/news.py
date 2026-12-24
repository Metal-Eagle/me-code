"""Tells people how a task went: aloud where they asked, else as a notification."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, time

import aiohttp

from .ha import HomeAssistant
from .settings import Settings

_LOGGER = logging.getLogger(__name__)
PROBLEMS = (aiohttp.ClientError, TimeoutError)


def quiet(now: time, start: str, end: str) -> bool:
    if not start or not end or start == end:
        return False
    a, b = time.fromisoformat(start), time.fromisoformat(end)
    return a <= now < b if a < b else now >= a or now < b


class News:
    def __init__(self, ha: HomeAssistant, settings: Settings, now: Callable[[], datetime] = datetime.now) -> None:
        self.ha = ha
        self.settings = settings
        self._now = now

    async def may_speak(self) -> bool:
        if quiet(self._now().time(), self.settings.quiet_from, self.settings.quiet_to):
            return False
        if self.settings.presence:
            return await self.ha.state(self.settings.presence) in ("on", "home")
        return True

    async def tell(self, title: str, text: str, satellite: str | None = None) -> None:
        """Say it, and send it. Every way is tried; one that fails doesn't stop the others."""
        await asyncio.gather(self._speak(text, satellite), self._send(title, text))

    async def ask(self, title: str, text: str, satellite: str | None, device: str | None) -> str | None:
        """Ask aloud and return what was said, or None when nobody answered here.

        On an Assist satellite the answer comes back as a normal request.
        """
        if await self.may_speak():
            if satellite and satellite.startswith("assist_satellite."):
                sent = asyncio.create_task(self._send(title, text))
                if await self._try(
                    "assist_satellite.start_conversation", {"entity_id": satellite, "start_message": text}
                ):
                    await sent
                    return None
                await sent
            elif device and await self._has("voice_incubator", "ask_question"):
                sent = asyncio.create_task(self._send(title, text))
                said = await self._ask_incubator(device, text)
                await sent
                if said:
                    return said
                return None
            else:
                await self._speak(text, None)
        await self._send(title, text)
        return None

    async def _ask_incubator(self, device: str, text: str) -> str | None:
        try:
            answer = await self.ha.act(
                "voice_incubator.ask_question",
                {"device_id": device, "question": text, "answers": [{"id": "said", "sentences": ["{answer}"]}]},
                answer=True,
                timeout=150,
            )
        except PROBLEMS as err:
            _LOGGER.info("Could not ask it on the satellite: %s", err)
            return None
        return (answer or {}).get("sentence") or None

    async def _has(self, domain: str, action: str) -> bool:
        try:
            return action in (await self.ha.services()).get(domain, [])
        except PROBLEMS:
            return False

    async def _speak(self, text: str, satellite: str | None) -> bool:
        if not await self.may_speak():
            return False
        if satellite and satellite.startswith("assist_satellite."):
            if await self._try("assist_satellite.announce", {"entity_id": satellite, "message": text}):
                return True
        if self.settings.speaker and self.settings.tts:
            return await self._try(
                "tts.speak",
                {"entity_id": self.settings.tts, "media_player_entity_id": self.settings.speaker, "message": text},
            )
        return False

    async def _send(self, title: str, text: str) -> None:
        sent = False
        for target in self.settings.notify:
            sent |= await self._try(target, {"title": title, "message": text})
        if not sent:
            await self._try("persistent_notification.create", {"title": title, "message": text})

    async def _try(self, action: str, data: dict) -> bool:
        try:
            await self.ha.act(action, data, timeout=90)
        except PROBLEMS as err:
            _LOGGER.warning("%s did not work: %s", action, err)
            return False
        return True
