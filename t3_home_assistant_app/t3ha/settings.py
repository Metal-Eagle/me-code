"""What the user chose on the setup page. Kept in /data, never in the code."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from .runtime import CHANNELS, VERSION

ACCESS = ("approval-required", "auto-accept-edits", "auto", "full-access")
ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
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
    presence: str = ""
    """Speak only while this is on or home."""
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
        for name in ("speaker", "tts", "presence"):
            if merged[name] and not ENTITY.fullmatch(merged[name]):
                raise ValueError(f"{name} is not an entity.")
        if not all(isinstance(n, str) and ENTITY.fullmatch(n) for n in merged["notify"]):
            raise ValueError("notify has something that is not an action or entity.")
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

    def save(self, data: Any) -> None:
        new = self.path.with_suffix(".new")
        new.write_text(json.dumps(data, indent=1))
        os.chmod(new, 0o600)
        new.replace(self.path)


def load_settings(store: Store) -> Settings:
    settings = Settings()
    known = {f.name for f in fields(settings)}
    saved = store.load({})
    try:
        settings.change({k: v for k, v in saved.items() if k in known})
    except (ValueError, AttributeError):
        return Settings()
    return settings
