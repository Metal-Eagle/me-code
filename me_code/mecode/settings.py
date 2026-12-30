"""What the user chose on the setup page. Kept in /data, never in the code."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from .runtime import CHANNELS, VERSION

_LOGGER = logging.getLogger(__name__)
ACCESS = ("approval-required", "auto-accept-edits", "auto", "full-access")
ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
SATELLITE = re.compile(r"assist_satellite\.[a-z0-9_]+|[0-9a-f]{32}")
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}|[0-9a-fA-F:]{2,45}")
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


@dataclass
class Settings:
    channel: str = "stable"
    """stable, nightly, or one exact version."""
    auto_update: bool = True
    machine: str = ""
    """The linked machine's id."""
    project: str = ""
    """The project tasks start in. Empty: a new scratch folder each time."""
    provider: str = ""
    model: str = ""
    effort: str = ""
    reply_seconds: int = 5
    """Within this time something is said: the answer, or that the agent is going to do it."""
    speaker: str = ""
    """A media player for news, when the satellite that asked can't be used."""
    tts: str = ""
    notify: list[str] = field(default_factory=list)
    speak_when: list[str] = field(default_factory=list)
    """Speak only while one of these is on, true or home. Empty: always."""
    silent_when: list[str] = field(default_factory=list)
    """Never speak while one of these is on, true or home, whatever ``speak_when`` says."""
    ask_aloud: bool = False
    """Ask the questions of the user's own threads too, in ``ask_projects``."""
    ask_phone: bool = True
    """Send the questions of those projects too, with buttons on a phone."""
    ask_projects: list[str] = field(default_factory=list)
    ask_satellite: str = ""
    """An Assist satellite, or the device id of a Voice Incubator satellite."""
    ask_again: int = 15
    """Minutes until it asks again, after no or no answer."""
    summary: bool = False
    """Tell about the user's own threads too, at "What did I miss?"."""
    entities: bool = False
    """Show what the agents do as entities and events in Home Assistant."""
    control: bool = False
    """Let agents on the machine control the home. See home.py."""
    control_address: str = ""
    """Where the machine finds Home Assistant. Empty: what Home Assistant says itself."""
    quiet_from: str = "22:00"
    quiet_to: str = "07:00"

    def change(self, new: dict[str, Any]) -> None:
        """Take over checked values. Raises ValueError, and then changes nothing."""
        known = {f.name for f in fields(self)}
        if unknown := set(new) - known:
            raise ValueError(f"Unknown setting: {', '.join(sorted(unknown))}")
        merged = {**asdict(self), **new}
        for name in known:
            value, default = merged[name], getattr(Settings(), name)
            if type(value) is not type(default):
                raise ValueError(f"{name} has the wrong type.")
            if isinstance(value, str) and len(value) > 300:
                raise ValueError(f"{name} is too long.")
        if merged["channel"] not in CHANNELS and not VERSION.fullmatch(merged["channel"]):
            raise ValueError("Choose stable, nightly or an exact version.")
        if not 3 <= merged["reply_seconds"] <= 50:
            raise ValueError("Waiting must be between 3 and 50 seconds.")
        if not 1 <= merged["ask_again"] <= 24 * 60:
            raise ValueError("Asking again must be after 1 to 1440 minutes.")
        if not all(isinstance(p, str) and 0 < len(p) <= 300 for p in merged["ask_projects"]):
            raise ValueError("ask_projects has something that is not a project.")
        if merged["ask_satellite"] and not SATELLITE.fullmatch(merged["ask_satellite"]):
            raise ValueError("ask_satellite is not a satellite.")
        for name in ("speaker", "tts"):
            if merged[name] and not ENTITY.fullmatch(merged[name]):
                raise ValueError(f"{name} is not an entity.")
        if merged["control_address"] and not HOST.fullmatch(merged["control_address"]):
            raise ValueError("Fill in only a name or an IP address, such as 192.168.1.20.")
        if not all(isinstance(n, str) and ENTITY.fullmatch(n) for n in merged["notify"]):
            raise ValueError("notify has something that is not an action or entity.")
        for name in ("speak_when", "silent_when"):
            if not all(isinstance(one, str) and ENTITY.fullmatch(one) for one in merged[name]):
                raise ValueError(f"{name} has something that is not an entity.")
        for name in ("quiet_from", "quiet_to"):
            if merged[name] and not CLOCK.fullmatch(merged[name]):
                raise ValueError(f"{name} is not a time.")
        for name, value in merged.items():
            setattr(self, name, value)


class Store:
    """One JSON file, written whole or not at all."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self, default: Any) -> Any:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return default

    def load_dict(self, **defaults: Any) -> dict[str, Any]:
        """What was saved, on top of ``defaults``. Only those when the file is missing or damaged."""
        saved = self.load({})
        return {**defaults, **(saved if isinstance(saved, dict) else {})}

    def save(self, data: Any) -> None:
        new = self.path.with_suffix(".new")
        # From the start only for the app itself: there are sign-ins in these files.
        new.unlink(missing_ok=True)
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            json.dump(data, file, indent=1)
        new.replace(self.path)


def load_settings(store: Store) -> Settings:
    """One by one, so a value this version can't use doesn't cost the others."""
    settings = Settings()
    saved = store.load_dict()
    if (before := saved.get("presence")) and "speak_when" not in saved:
        saved["speak_when"] = [before]  # Until 0.10 there was only one.
    for name in {f.name for f in fields(settings)} & set(saved):
        try:
            settings.change({name: saved[name]})
        except ValueError as err:
            _LOGGER.warning("A saved setting can't be used: %s", err)
    return settings
