"""What the app's own page shows: how things are now, and what there is to choose from."""

from __future__ import annotations

import asyncio
from typing import Any

from .app import App
from .client import T3_PROBLEMS
from .environments import short
from .ha import HA_PROBLEMS, HomeAssistant
from .proxy import MOUNT
from .runtime import scrub

RECENT_TASKS = 10
PRESENCE_CLASSES = ("occupancy", "motion", "presence")
NOT_FOR_NEWS = {"send_message", "persistent_notification"}
"""Actions of notify that need more than a title and a message, or that the app uses by itself."""


def page_state(app: App, version: str) -> dict[str, Any]:
    """How things are now. The page asks for it every few seconds. Machines have a short name, not their real id."""
    link = app.link and {name: app.link.get(name) for name in ("label", "status", "access", "expiresAt")}
    recent = sorted(app.tasks.tasks, key=lambda task: -task.changed)[:RECENT_TASKS]
    return {
        "version": version,
        "state": app.state,
        "problem": app.problem,
        "t3": app.runtime.version,
        "newest": app.newest,
        "ahead": app.ahead,
        "page": f"{MOUNT[1:]}/",
        "questions": app.asker.problem,
        "home": app.home.problem,
        "integration": {"status": app.bridge.status, "problem": app.bridge.problem},
        "links": [{"id": short(one["environmentId"]), "name": one.get("label", "")} for one in app.links],
        "machine": short(app.settings.machine),
        "shown": sorted(short(machine) for machine in app.environments.known),
        "linked": bool(app.settings.machine),
        "link": link,
        "settings": {name: value for name, value in vars(app.settings).items() if name != "machine"},
        "tasks": [{"title": task.title, "status": task.status, "changed": task.changed} for task in recent],
    }


async def page_choices(app: App) -> dict[str, Any]:
    """What the menus on the page have in them. What can't be reached now is empty."""
    of_machine, of_home = await asyncio.gather(_machine_choices(app), _home_choices(app.ha))
    return {"projects": [], "providers": [], "entities": {}, "notify": [], **of_machine, **of_home}


async def _machine_choices(app: App) -> dict[str, Any]:
    if not app.settings.machine:
        return {}
    projects, providers = await asyncio.gather(
        app.tasks.catalog.projects(), app.tasks.catalog.providers(), return_exceptions=True
    )
    found: dict[str, Any] = {}
    for name, result in (("projects", projects), ("providers", providers)):
        if isinstance(result, (*T3_PROBLEMS, ValueError)):
            found["error"] = scrub(str(result))
        elif isinstance(result, BaseException):
            raise result
        else:
            found[name] = result
    if "projects" in found:
        found["projects"] = _by_name({"id": id_, "name": title} for id_, title in found["projects"].items())
    return found


async def _home_choices(ha: HomeAssistant) -> dict[str, Any]:
    try:
        states, services, satellites = await asyncio.gather(ha.states(), ha.services(), _incubator_devices(ha))
    except HA_PROBLEMS:
        return {}
    groups: dict[str, list[dict[str, str]]] = {
        "media_player": [],
        "tts": [],
        "presence": [],
        "assist_satellite": satellites,
    }
    for state in states:
        entity, attributes = state["entity_id"], state.get("attributes", {})
        kind = _kind(entity, attributes)
        if kind in groups:
            groups[kind].append({"id": entity, "name": str(attributes.get("friendly_name") or entity)})
    notify = [f"notify.{name}" for name in sorted(services.get("notify", [])) if name not in NOT_FOR_NEWS]
    return {"entities": {kind: _by_name(entities) for kind, entities in groups.items()}, "notify": notify}


def _kind(entity: str, attributes: dict[str, Any]) -> str:
    """The entity's domain, or presence for anything that can tell whether someone is there."""
    domain = entity.split(".")[0]
    if domain in ("person", "group"):
        return "presence"
    if domain == "binary_sensor" and attributes.get("device_class") in PRESENCE_CLASSES:
        return "presence"
    return domain


async def _incubator_devices(ha: HomeAssistant) -> list[dict[str, str]]:
    """Most homes don't have these, so the rest must not fail with them."""
    try:
        return await ha.incubator_devices()
    except (*HA_PROBLEMS, KeyError, TypeError, ValueError):
        return []


def _by_name(items: Any) -> list[dict[str, str]]:
    return sorted(items, key=lambda item: item["name"].lower())
