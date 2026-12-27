"""Makes an agent's text fit to hear: short, and without markdown. What was heard is in understanding.py."""

from __future__ import annotations

import re

from .sentences import say

MAX_SPOKEN = 600
MAX_OPENING = 200
"""A longer first message is not a quick \"I'm going to do that\"."""

MARKDOWN = (
    (re.compile(r"```.*?(```|$)", re.S), " "),  # code
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), " "),  # pictures
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),  # links: only their text
    (re.compile(r"https?://\S+"), " "),
    (re.compile(r"^\s*\|?[\s:|-]{3,}\|?\s*$", re.M), " "),  # lines, and the one under a table's head
    (re.compile(r"^\s*(#{1,6}|>|[-*+]|\d+\.)\s+", re.M), ""),  # headings, quotes and lists
    (re.compile(r"(\*\*|__|`|~~)"), ""),
    (re.compile(r"(?<!\w)[*_](\S[^*_\n]*?)[*_](?!\w)"), r"\1"),  # one * or _ around words, not snake_case
    (re.compile(r"\|"), ", "),  # what is left of a table
)
"""What a voice can't say -> what comes instead. The order matters."""

OPENING_WORDS = re.compile(
    r"^(?:(?:okay|ok|hey|so|well|please|oké|hé|dus|(?:can|could|will|would) you(?: please)?"
    r"|i(?: want|'d like| would like) (?:you )?to|(?:kun|kan|wil|zou) (?:je|jij)(?: alsjeblieft)?)\b[\s,.!]*)+",
    re.I,
)


def spoken(text: str, language: str | None = None) -> str:
    """An agent's answer without what a voice can't say, and not too long."""
    for pattern, instead in MARKDOWN:
        text = pattern.sub(instead, text)
    lines = [line.strip() for line in text.splitlines() if line.strip(" ,")]
    text = " ".join(line if line[-1] in ".!?:;," else f"{line}." for line in lines)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= MAX_SPOKEN:
        return text
    cut = text[:MAX_SPOKEN]
    end = max(cut.rfind(mark) for mark in (". ", "! ", "? "))
    cut = cut[: end + 1] if end > 100 else cut.rsplit(" ", 1)[0] + "."
    return f"{cut} {say(language, 'rest')}"


def title_of(text: str) -> str:
    """The start of a request, short enough for a thread's title."""
    text = re.sub(r"\s+", " ", text).strip().rstrip(".,")
    return text if len(text) <= 60 else text[:60].rsplit(" ", 1)[0] + "..."


def title_of_request(text: str) -> str:
    """The same for something that was said, without how people start a sentence and the "uh" in it."""
    short = re.sub(r"[\s,]*\b(uh+m?|um+|eh+m?|ehm)\b[\s,.]*", " ", text, flags=re.I).strip()
    start = OPENING_WORDS.sub("", short)
    if len(start) <= 3:
        return title_of(text)
    return title_of(short if start == short else start[0].upper() + start[1:])


def listing(parts: list[str], word: str) -> str:
    """ "a, b and c", with ``word`` before the last."""
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {word} {parts[-1]}"


def short_label(label: object) -> str:
    """ "Tea (Recommended)" -> "Tea"."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", str(label)) or str(label)
