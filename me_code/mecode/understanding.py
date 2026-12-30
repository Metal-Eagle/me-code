"""Works out what was meant by what was heard: a command, yes or no, a time, a project or an option.

English and Dutch. Everything here is plain text matching, without a model, so it is quick and
always does the same. What none of this recognises goes to an agent.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal

from .speech import short_label

if TYPE_CHECKING:
    from .questions import Question

Verdict = tuple[Literal["yes", "no", "screen"], int | None]
"""Whether it may ask. After no: again in this many minutes, if they were said. Screen: never again."""

STOP = re.compile(
    r"(stop|cancel|never ?mind|abort)( (it|that|this|the task|working|please))*|(stop|annuleer|laat maar)( (dat|dit|maar|ermee|de taak|alsjeblieft))*"
)
STATUS = re.compile(
    r"(what are you (doing|working on)|what('s| is) the status|are you (done|ready|finished)( yet)?|status|how('s| is) it going)|(waar ben je mee bezig|wat ben je aan het doen|ben je (al )?klaar|wat is de status|hoe gaat het ermee)"
)
MISSED = re.compile(
    r"what (did|have) i miss(ed)?( (today|tonight|this morning|so far))?|did i miss (anything|something)( today)?"
    r"|(is there )?any news|wat heb ik (vandaag )?gemist|heb ik (vandaag )?(iets|wat) gemist|is er (nog )?nieuws"
)
AGAIN = re.compile(
    r"(?:continue|go on|carry on|ga verder|verder) (?:with|on|met) (?:the |my |de |het |mijn )?"
    r"(?:last|previous|laatste|vorige) (?:one|task|thing|taak|ding)\b[\s,.:]*(?:(?:and|en)\b\s*)?(.*)",
    re.I | re.S,
)
NOT = re.compile(r"\b(not|don't|no|none|nope|niet|geen|nee)\b")
YES = re.compile(
    r"\b(yes|yeah|yep|sure|ok|okay|go ahead|go on|of course|please do|ask( me| it| them)?( now)?|correct|right"
    r"|ja|jawel|jazeker|prima|is goed|vraag maar|doe maar|tuurlijk|natuurlijk|klopt)\b"
)
SCREEN = r"(on (the |my )?screen|in t ?3( code)?|myself|op (het|mijn) scherm|zelf( wel)?)"
NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20,
    "thirty": 30, "forty": 40, "forty five": 45, "sixty": 60, "een": 1, "één": 1, "twee": 2, "drie": 3, "vier": 4,
    "vijf": 5, "tien": 10, "vijftien": 15, "twintig": 20, "dertig": 30, "veertig": 40, "vijfenveertig": 45,
    "zestig": 60,
}  # fmt: skip
ORDINALS = {
    "one": 1, "first": 1, "two": 2, "second": 2, "three": 3, "third": 3, "four": 4, "fourth": 4,
    "een": 1, "eerste": 1, "twee": 2, "tweede": 2, "drie": 3, "derde": 3, "vier": 4, "vierde": 4,
}  # fmt: skip
"""Which option, as in "the second one"."""


def plain(text: str) -> str:
    """A spoken sentence as it is compared: lower case, no punctuation at the end."""
    return re.sub(r"\s+", " ", text.replace("\u2019", "'")).strip(" .,!?").lower()


def is_stop(text: str) -> bool:
    return STOP.fullmatch(plain(text)) is not None


def is_status(text: str) -> bool:
    return STATUS.fullmatch(plain(text)) is not None


def is_missed(text: str) -> bool:
    return MISSED.fullmatch(plain(text)) is not None


def pick_project(text: str, projects: dict[str, str]) -> tuple[str | None, str]:
    """ "In garden app, fix the clock" -> that project's id and "fix the clock".

    ``projects``: id -> title. The longest title that fits wins.
    """
    match = re.match(r"\s*(?:in|for|voor)\s+(?:(?:the|my|het|de|mijn)\s+)?(?:project\s+)?(.*)", text, re.I | re.S)
    if match is None:
        return None, text
    rest = match[1]
    for project, title in sorted(projects.items(), key=lambda item: -len(item[1])):
        words = [re.escape(word) for word in re.split(r"[\W_]+", title) if word]
        if not words:
            continue
        found = re.match(r"[\s\-_.]*".join(words) + r"(?:\s+project)?(?=[\s,.:]|$)[\s,.:]*(.*)", rest, re.I | re.S)
        if found and found[1].strip():
            return project, found[1].strip()
    return None, text


def agreed(text: str) -> bool | None:
    """Yes, no, or neither."""
    said = plain(text)
    return False if NOT.search(said) else True if YES.search(said) else None


def minutes_in(text: str) -> int | None:
    """ "In half an hour" -> 30. At most a day."""
    said = plain(text).replace("-", " ")
    if re.search(r"\b(an hour and a half|anderhalf uur)\b", said):
        return 90
    if re.search(r"\b(half an hour|half (hour|uur|uurtje))\b", said):
        return 30
    if re.search(r"\b(quarter of an hour|kwartier)\b", said):
        return 15
    found = re.search(r"\b(forty five|\w+) (minutes?|minuten|minuut|hours?|uur|uurtje|uren)\b", said)
    if found is None:
        return None
    count = int(found[1]) if found[1].isdecimal() else NUMBERS.get(found[1], 0)
    minutes = count * (1 if found[2].startswith("min") else 60)
    return min(minutes, 24 * 60) or None


def permission(text: str) -> Verdict:
    """The answer to "Can I ask it now?". Unclear is no."""
    said = plain(text)
    if re.search(rf"\b{SCREEN}$|\b(stop asking|don't ask( me)? again|vraag (het )?niet (meer|opnieuw))\b", said):
        return "screen", None
    if minutes := minutes_in(said):
        return "no", minutes
    if re.search(r"\b(later|straks|busy|bezig)\b", said):
        return "no", None
    return ("yes" if agreed(said) else "no"), None


def postponed(text: str) -> Verdict | None:
    """Said instead of an answer: "ask me in an hour" or "I'll do it on screen"."""
    said = plain(text)
    if re.fullmatch(
        rf"((i'll|i will|let me) (do|answer) (it|that|this)|(ik )?(doe|beantwoord) (ik )?(het|dat)) (wel )?{SCREEN}",
        said,
    ):
        return "screen", None
    if is_stop(said) or re.fullmatch(
        r"(please )?(ask|remind) me (that |it )?(again )?(later|in .+)|later|straks"
        r"|(vraag|herinner) (het |dat )?(me |mij )?(het |dat )?(later|straks|over .+)",
        said,
    ):
        return "no", minutes_in(said)
    return None


def option_for(question: Question, text: str) -> str | list[str] | None:
    """The option that was named, by its own label. None when it was none of them, or not clear which."""
    said = plain(text)
    # What is said of a label -> the label itself.
    labels = [
        (plain(short_label(o["label"])), str(o["label"])) for o in question.get("options") or [] if o.get("label")
    ]
    named = exact = [label for short, label in labels if said in (short, plain(label))]
    if not named and len(said.split()) <= 3 and (yes := agreed(said)) is not None:
        named = exact = [label for short, label in labels if re.match(r"(yes|ja)\b" if yes else r"(no|nee)\b", short)]
    if not named:
        named = [label for short, label in labels if short and re.search(rf"\b{re.escape(short)}\b", said)]
    if not named and any(len(word) > 2 for word in said.split()):
        # "Postgres" for "Postgres database", when only one has it.
        part = [label for short, label in labels if re.search(rf"\b{re.escape(said)}\b", short)]
        named = part if len(part) == 1 else []
    if NOT.search(said) and not exact:
        named = []
    if not named:
        number = re.fullmatch(r"(?:the |de )?(?:option |number |optie |nummer )?(\w+)(?: one| option| optie)?", said)
        if number:
            index = ORDINALS.get(number[1]) or (int(number[1]) if number[1].isdecimal() else 0)
            if 1 <= index <= len(labels):
                named = [labels[index - 1][1]]
    if question.get("multiSelect"):
        return named or None
    return named[0] if len(named) == 1 else None


def own_words(question: Question, text: str) -> str | list[str]:
    """What was said itself as the answer, in the shape T3 Code wants."""
    return [text.strip()] if question.get("multiSelect") else text.strip()
