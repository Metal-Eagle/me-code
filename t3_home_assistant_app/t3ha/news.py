"""Tells people how a task went: aloud where they asked, else as a notification."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, time
from typing import Any

from .ha import HA_PROBLEMS, HomeAssistant
from .settings import Settings

_LOGGER = logging.getLogger(__name__)
PHONE = "notify.mobile_app_"
YES = ("on", "home", "true")
"""The states with which an entity of ``speak_when`` lets it speak, and one of ``silent_when`` doesn't."""
NOT_KNOWN = ("", "unknown", "unavailable")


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
        self._language: str | None = None

    async def may_speak(self) -> bool:
        if quiet(self._now().time(), self.settings.quiet_from, self.settings.quiet_to):
            return False
        # When it is not known, silence is the safe side: a notification is sent anyway.
        if any(state in YES + NOT_KNOWN for state in await self._states(self.settings.silent_when)):
            return False
        if not self.settings.speak_when:
            return True
        return any(state in YES for state in await self._states(self.settings.speak_when))

    async def _states(self, entities: list[str]) -> list[str]:
        states = await asyncio.gather(*(self.ha.state(entity) for entity in entities))
        return [(state or "").lower() for state in states]

    async def tell(
        self, title: str, text: str, satellite: str | None = None, buttons: dict[str, Any] | None = None
    ) -> None:
        """Say it, and send it. Every way is tried; one that fails doesn't stop the others."""
        await asyncio.gather(self._speak(text, satellite), self.send(title, text, buttons))

    async def place(self, *wanted: str | None) -> str | None:
        """The first that can ask and listen: an Assist satellite, or a Voice Incubator device."""
        for one in wanted:
            if one and one.startswith("assist_satellite."):
                return one
            if one and "ask_question" in (await self.ha.services()).get("voice_incubator", []):
                return one
        return None

    async def ask(self, place: str, text: str) -> str | None:
        """Ask it there and return what was said, or None when nobody answered."""
        if place.startswith("assist_satellite."):
            action, data = "assist_satellite.ask_question", {"entity_id": place, "question": text}
        else:
            anything = [{"id": "said", "sentences": ["{answer}"]}]
            action = "voice_incubator.ask_question"
            data = {"device_id": place, "question": text, "answers": anything, "timeout": 90}
        try:
            answer = await self.ha.act(action, data, answer=True, timeout=150)
        except HA_PROBLEMS as err:
            # Home Assistant also gives an error when nothing was said.
            _LOGGER.info("No answer at the satellite: %s", err)
            return None
        return (answer or {}).get("sentence") or None

    async def say(self, place: str, text: str) -> bool:
        return await self._speak(text, place)

    async def language(self) -> str | None:
        """Home Assistant's own, for a question that was not started by voice."""
        if self._language is None:
            try:
                self._language = await self.ha.language()
            except HA_PROBLEMS:
                return None
        return self._language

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

    async def send(self, title: str, text: str, buttons: dict[str, Any] | None = None) -> None:
        """``buttons``: what Home Assistant's phone app needs to show them. Other ways can't."""
        sent = False
        for target in self.settings.notify:
            more = {"data": buttons} if buttons and target.startswith(PHONE) else {}
            sent |= await self._try(target, {"title": title, "message": text, **more})
        if not sent:
            await self._try("persistent_notification.create", {"title": title, "message": text})

    async def clear(self, tag: str) -> None:
        """Take a notification off the phones."""
        for target in self.settings.notify:
            if target.startswith(PHONE):
                await self._try(target, {"message": "clear_notification", "data": {"tag": tag}})

    async def _try(self, action: str, data: dict) -> bool:
        try:
            await self.ha.act(action, data, timeout=90)
        except HA_PROBLEMS as err:
            _LOGGER.warning("%s did not work: %s", action, err)
            return False
        return True
