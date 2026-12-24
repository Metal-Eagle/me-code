"""Starts the app: the web server, the voice assistant and everything in app.py. Stops them in time for a backup."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
from pathlib import Path

import aiohttp
from aiohttp import web

from . import voice
from .app import App
from .ha import HA_PROBLEMS
from .web import make_web

_LOGGER = logging.getLogger("t3ha")


async def tell_home_assistant(app: App, port: int) -> None:
    """Home Assistant may still be starting, so keep trying."""
    for wait in (0, 5, 15, 30, 60, 120, 300):
        await asyncio.sleep(wait)
        try:
            await app.ha.announce_app(port)
            return
        except HA_PROBLEMS as err:
            _LOGGER.info("Home Assistant does not answer yet: %s", err)


def read_options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="t3ha")
    parser.add_argument("--data", type=Path, default=Path("/data"))
    parser.add_argument("--web-port", type=int, default=8099)
    parser.add_argument("--voice-port", type=int, default=10400)
    parser.add_argument("--t3-port", type=int, default=3773)
    parser.add_argument("--local", action="store_true", help="for development: only this machine may open the page")
    return parser.parse_args()


def set_up_log(data: Path) -> None:
    """At the level the user chose in the app's configuration in Home Assistant."""
    try:
        level = json.loads((data / "options.json").read_text()).get("log_level", "info")
    except (OSError, ValueError):
        level = "info"
    logging.basicConfig(level=level.upper(), format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


async def wait_for_stop() -> None:
    stop = asyncio.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(number, stop.set)
    await stop.wait()


async def main() -> None:
    options = read_options()
    set_up_log(options.data)
    version = os.environ.get("APP_VERSION", "dev")

    async with aiohttp.ClientSession() as session:
        app = App(options.data, session, options.t3_port)
        allowed = {"127.0.0.1"} if options.local else None
        # T3 Code unpacks what is sent to it, so pass that on as it came.
        runner = web.AppRunner(make_web(app, version, allowed), auto_decompress=False, shutdown_timeout=2)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1" if options.local else "0.0.0.0", options.web_port).start()
        server = await voice.serve(app.tasks, version, options.voice_port)
        app.start()
        telling = asyncio.create_task(tell_home_assistant(app, options.voice_port)) if app.ha.available else None

        await wait_for_stop()
        _LOGGER.info("Stopping")
        if telling:
            telling.cancel()
        # A backup stops the app, and Home Assistant kills it when that takes more than 30 seconds.
        # Then it does not start it again. So don't wait long for whoever is still connected.
        try:
            async with asyncio.timeout(10):
                await app.bridge.close()
                await server.stop()
                await runner.cleanup()
        except TimeoutError:
            _LOGGER.warning("Some connections did not close")
        await app.close()


asyncio.run(main())
