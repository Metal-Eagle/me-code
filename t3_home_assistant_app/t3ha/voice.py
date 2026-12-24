"""The voice assistant Home Assistant sees, over the Wyoming protocol."""

from __future__ import annotations

import logging
from functools import partial

from wyoming.asr import Transcript
from wyoming.event import Event
from wyoming.handle import Handled, NotHandled
from wyoming.info import Attribution, Describe, HandleModel, HandleProgram, Info
from wyoming.ping import Ping, Pong
from wyoming.server import AsyncEventHandler, AsyncServer

from . import speech
from .tasks import Tasks

_LOGGER = logging.getLogger(__name__)

NAME = "T3 Home Assistant App"
CREDIT = Attribution(
    name="T3 Home Assistant App (unofficial)", url="https://github.com/Metal-Eagle/t3-home-assistant-app"
)
ALLOWED = {"127.0.0.1", "::1", "172.30.32.1"}
"""This machine, and Home Assistant itself on the Supervisor's network. Other apps
are on that network too, and must not be able to give tasks."""


def info(version: str) -> Info:
    return Info(
        handle=[
            HandleProgram(
                name=NAME,
                description="Gives what you say to your own T3 Code machine",
                attribution=CREDIT,
                installed=True,
                version=version,
                supports_home_control=False,
                models=[
                    HandleModel(
                        name="t3",
                        description="T3 Code",
                        attribution=CREDIT,
                        installed=True,
                        version=version,
                        languages=[],  # any: the agent answers in the language it is asked in
                    )
                ],
            )
        ]
    )


class Handler(AsyncEventHandler):
    def __init__(self, tasks: Tasks, about: Info, allowed: set[str], *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.tasks = tasks
        self.about = about
        peer = self.writer.get_extra_info("peername")
        self.peer = str(peer[0]).removeprefix("::ffff:") if peer else ""
        self.welcome = self.peer in allowed

    async def handle_event(self, event: Event) -> bool:
        if not self.welcome:
            _LOGGER.warning("Refused a connection from %s: only Home Assistant may connect", self.peer)
            return False
        if Describe.is_type(event.type):
            await self.write_event(self.about.event())
        elif Ping.is_type(event.type):
            await self.write_event(Pong().event())
        elif Transcript.is_type(event.type):
            heard = Transcript.from_event(event)
            context = heard.context or {}
            try:
                reply = await self.tasks.handle(
                    heard.text,
                    conversation=context.get("conversation_id"),
                    device=context.get("device_id"),
                    satellite=context.get("satellite_id"),
                    language=heard.language,
                )
            except Exception:
                _LOGGER.exception("Could not handle a request")
                failed = speech.say(heard.language, "refused", reason="internal error")
                await self.write_event(NotHandled(text=failed).event())
                return False
            await self.write_event(Handled(text=reply.text, continue_conversation=reply.listen).event())
            return False
        return True


async def serve(tasks: Tasks, version: str, port: int, allowed: set[str] | None = None) -> AsyncServer:
    server = AsyncServer.from_uri(f"tcp://0.0.0.0:{port}")
    await server.start(partial(Handler, tasks, info(version), allowed or ALLOWED))
    return server
