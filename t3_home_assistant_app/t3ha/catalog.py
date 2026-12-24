"""What there is to choose from on the linked machine: its projects, and the models of its agents."""

from __future__ import annotations

import time
from typing import Any

from .client import Client, ToolProblem
from .settings import Settings

KEEP_PROJECTS = 60
"""Seconds."""
MOST_PAGES = 20
EFFORT_OPTIONS = ("effort", "reasoningEffort")
"""What providers call how hard a model thinks."""


class Catalog:
    def __init__(self, client: Client, settings: Settings) -> None:
        self.client = client
        self.settings = settings
        self.forget()

    def forget(self) -> None:
        self._projects: dict[str, str] = {}
        self._projects_at = 0.0
        self._projects_of = ""
        """The machine they are on."""

    async def projects(self) -> dict[str, str]:
        """The machine's projects, id -> title."""
        machine = self.settings.machine
        if self._projects_of == machine and time.time() - self._projects_at < KEEP_PROJECTS:
            return self._projects
        found: dict[str, str] = {}
        wanted: dict[str, Any] = {"environmentId": machine, "limit": 100}
        for _ in range(MOST_PAGES):
            page = await self.client.call("t3_project_list", wanted)
            found.update({p["id"]: p["title"] for p in page["projects"] if not p.get("archivedAt")})
            if page.get("nextCursor") is None:
                break
            wanted = {**wanted, "cursor": page["nextCursor"]}
        self._projects, self._projects_at, self._projects_of = found, time.time(), machine
        return found

    async def providers(self) -> list[dict[str, Any]]:
        """The providers on the machine that can take work, with their models. The settings page shows these."""
        found = await self.client.call("orchestrator_capabilities", {"environmentId": self.settings.machine})
        return [
            {
                "id": provider["providerInstanceId"],
                "name": provider.get("displayName") or provider["providerInstanceId"],
                "models": [_model(model) for model in provider["models"]],
            }
            for provider in found["providers"]
            if provider.get("canRunChildTask") and provider["models"]
        ]

    async def model_selection(self) -> dict[str, Any]:
        """The chosen model, as T3 Code wants it. Without a choice the first Sonnet, else the first model there is."""
        settings = self.settings
        every = [(provider["id"], model) for provider in await self.providers() for model in provider["models"]]
        if not every:
            raise ToolProblem("No signed-in agent on that machine.")
        chosen = [(p, m) for p, m in every if p == settings.provider and m["id"] == settings.model]
        usual = [(p, m) for p, m in every if "sonnet" in m["id"]]
        provider, model = (chosen or usual or every)[0]
        selection: dict[str, Any] = {"instanceId": provider, "model": model["id"]}
        if settings.effort in model["efforts"]:
            selection["options"] = {model["effort_id"]: settings.effort}
        return selection


def _model(model: dict[str, Any]) -> dict[str, Any]:
    effort = next((option for option in model.get("options") or [] if option["id"] in EFFORT_OPTIONS), None)
    return {
        "id": model["id"],
        "name": model.get("label") or model["id"],
        "efforts": effort["values"] if effort else [],
        "effort_id": effort["id"] if effort else "",
    }
