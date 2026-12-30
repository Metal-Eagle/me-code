"""An agent's questions: how they are said or shown, and what an answer to them does.

T3 Code groups questions in a request, and wants all answers to a request at once. So answers
are collected in the request itself, under ``given``, until the last one is there.
"""

from __future__ import annotations

import re
from typing import Any, TypedDict

from .sentences import say
from .speech import listing, short_label, spoken
from .understanding import agreed, option_for, own_words


class Question(TypedDict, total=False):
    """One question, as T3 Code gives it."""

    id: str
    question: str
    header: str
    options: list[dict[str, Any]]
    multiSelect: bool


class Request(TypedDict, total=False):
    """T3 Code's request, with what the app keeps in it."""

    requestId: str
    questions: list[Question]
    given: dict[str, str | list[str]]
    """The answers so far, by the question's id."""
    heard: str
    """An answer that is none of the options. It was said back, to hear whether it is right."""


def answered(request: Request) -> int:
    """How many of its questions have an answer."""
    return len(request.get("given", {}))


def current_question(request: Request) -> Question:
    """The first one without an answer."""
    return request["questions"][answered(request)]


def take_answer(request: Request, text: str, language: str | None, typed: bool = False) -> str | None:
    """Put an answer in the request. Returns what to ask next, or None when all is answered.

    Words that are none of the options are said back once, as they may have been misheard. ``typed`` ones are not.
    """
    current = current_question(request)
    given = request.setdefault("given", {})
    heard = request.pop("heard", None)
    answer = option_for(current, text)
    if heard is not None and not typed:
        # This is the answer to "I heard: ... Is that your answer?"
        verdict = agreed(text)
        if verdict is True:
            answer = own_words(current, heard)
        elif verdict is False:
            instead = re.sub(r"^\W*(no|nee)\b[\s,.]*", "", text, flags=re.I)
            answer = option_for(current, instead) if instead else None
            if answer is None:
                return question_text(current, language)
    elif answer is None and current.get("options") and not typed:
        request["heard"] = text
        return say(language, "heard", answer=text.strip(" .!?"))
    given[current["id"]] = own_words(current, text) if answer is None else answer
    if len(given) == len(request["questions"]):
        return None
    return question_text(current_question(request), language)


def labels_of(question: Question) -> list[str]:
    return [str(option["label"]) for option in question.get("options") or [] if option.get("label")]


def question_text(question: Question, language: str | None) -> str:
    """The question as it is said, with its options."""
    text = spoken(question.get("question") or question.get("header") or "", language)
    if labels := [short_label(label) for label in labels_of(question)]:
        options = listing(labels, say(language, "or"))
        text = f"{text} {say(language, 'options', options=options)}"
    return text


def buttons(question: Question, tag: str, number: int, language: str | None) -> dict[str, Any]:
    """For Home Assistant's phone app. Android shows three, so typing an answer has to be one of those.

    asker.py finds the question back by the action's name, see BUTTON there.
    """
    name = f"MECODE_{tag}_{number}"
    # A button is one answer, so more than one has to be typed.
    options = [] if question.get("multiSelect") else labels_of(question)
    shown = [{"action": f"{name}_{place}", "title": short_label(label)[:60]} for place, label in enumerate(options)]
    typed = {"action": f"{name}_say", "title": say(language, "reply"), "behavior": "textInput"}
    shown.insert(2 if len(shown) > 3 else len(shown), typed)
    return {"tag": tag, "actions": shown, "ttl": 0, "priority": "high"}
