"""What is said: the fixed sentences, and an agent's text made fit to hear."""

from __future__ import annotations

import re

MAX_SPOKEN = 600
MAX_OPENING = 200
"""A longer first message is not a quick \"I'm going to do that\"."""

NOTE = (
    "[Sent by voice through Home Assistant. Speech recognition may have misheard words. "
    "If you can answer at once, just answer. Otherwise first write one short sentence that says what you are "
    "going to do, before you use any tool: it is read aloud right away. Then go on with the task. "
    "End with one final message of one or two short sentences that can be read aloud: no "
    "markdown, code or links. If you need a decision, use your question tool: one short sentence with two to four "
    "short options, and in it all that is needed to answer without a screen. Don't ask whether you may ask, and "
    "don't choose yourself when the answer takes long. Answer in the language of the request.]"
)

SENTENCES = {
    "en": {
        "not_linked": "I'm not connected to a T3 Code machine yet. Open the app's page in Home Assistant to link one.",
        "starting": "T3 Code is still starting. Try again in a minute.",
        "nothing": "I didn't hear a request.",
        "working": "I'm on it. I'll tell you when it's done.",
        "unreachable": "I can't reach your T3 Code machine right now. Nothing was started.",
        "refused": "T3 Code did not take that: {reason}",
        "failed": "That didn't work out: {title}. The details are in T3 Code.",
        "stopped": "Stopped: {title}.",
        "was_stopped": "This was stopped: {title}.",
        "idle": "I'm not working on anything.",
        "busy_one": "I'm working on this: {titles}.",
        "busy_more": "I'm working on {count} things: {titles}.",
        "needs_approval": "I need your approval in T3 Code before I can go on with this: {title}.",
        "may_i_one": "I have a question about {titles}. Can I ask it now?",
        "may_i_more": "I have {count} questions, about {titles}. Can I ask them now?",
        "about": "About {title}. {question}",
        "heard": "I heard: {answer}. Is that your answer?",
        "later": "Okay, I'll ask again in {minutes} minutes.",
        "on_screen": "Okay, it waits for you in T3 Code.",
        "not_sent": "I couldn't send your answer. I'll ask again later.",
        "not_sent_phone": "Your answer didn't arrive. Try again.",
        "options": "You can choose {options}.",
        "answered": "Thanks, I'm going on with it.",
        "done": "Done with this: {title}.",
        "rest": "The rest is in T3 Code.",
        "nothing_before": "There is no earlier task to go on with.",
        "lost": "I lost track of this: {title}. Look in T3 Code to see how it ended.",
        "or": "or",
        "and": "and",
        "missed_done_one": "This is done: {titles}.",
        "missed_done_more": "{count} things are done: {titles}.",
        "missed_failed_one": "This didn't work out: {titles}.",
        "missed_failed_more": "{count} things didn't work out: {titles}.",
        "missed_waiting_one": "This is waiting for you: {titles}.",
        "missed_waiting_more": "{count} things are waiting for you: {titles}.",
        "missed_nothing": "You didn't miss anything.",
        "more": "{count} more",
        "morning": "Good morning.",
        "reply": "Answer",
        "title_done": "Done",
        "title_question": "Question",
        "title_failed": "Didn't work",
        "title_approval": "Approval needed",
    },
    "nl": {
        "not_linked": "Ik ben nog niet verbonden met een T3 Code-computer. Open de pagina van de app in Home Assistant om er een te koppelen.",
        "starting": "T3 Code is nog aan het starten. Probeer het over een minuut opnieuw.",
        "nothing": "Ik heb geen vraag gehoord.",
        "working": "Ik ga ermee aan de slag. Ik laat het weten als het klaar is.",
        "unreachable": "Ik kan je T3 Code-computer nu niet bereiken. Er is niets gestart.",
        "refused": "T3 Code nam dat niet aan: {reason}",
        "failed": "Dat is niet gelukt: {title}. De details staan in T3 Code.",
        "stopped": "Gestopt: {title}.",
        "was_stopped": "Dit is gestopt: {title}.",
        "idle": "Ik ben nergens mee bezig.",
        "busy_one": "Ik ben hiermee bezig: {titles}.",
        "busy_more": "Ik ben met {count} dingen bezig: {titles}.",
        "needs_approval": "Ik heb je goedkeuring nodig in T3 Code voordat ik hiermee verder kan: {title}.",
        "may_i_one": "Ik heb een vraag over {titles}. Mag ik die nu stellen?",
        "may_i_more": "Ik heb {count} vragen, over {titles}. Mag ik ze nu stellen?",
        "about": "Over {title}. {question}",
        "heard": "Ik hoorde: {answer}. Is dat je antwoord?",
        "later": "Goed, ik vraag het over {minutes} minuten opnieuw.",
        "on_screen": "Goed, het staat voor je klaar in T3 Code.",
        "not_sent": "Ik kon je antwoord niet versturen. Ik vraag het later opnieuw.",
        "not_sent_phone": "Je antwoord is niet aangekomen. Probeer het opnieuw.",
        "options": "Je kunt kiezen uit {options}.",
        "answered": "Dank je, ik ga ermee verder.",
        "done": "Dit is klaar: {title}.",
        "rest": "De rest staat in T3 Code.",
        "nothing_before": "Er is geen eerdere taak om mee verder te gaan.",
        "lost": "Ik ben dit uit het oog verloren: {title}. Kijk in T3 Code hoe het is afgelopen.",
        "or": "of",
        "and": "en",
        "missed_done_one": "Dit is klaar: {titles}.",
        "missed_done_more": "{count} dingen zijn klaar: {titles}.",
        "missed_failed_one": "Dit is niet gelukt: {titles}.",
        "missed_failed_more": "{count} dingen zijn niet gelukt: {titles}.",
        "missed_waiting_one": "Dit wacht op jou: {titles}.",
        "missed_waiting_more": "{count} dingen wachten op jou: {titles}.",
        "missed_nothing": "Je hebt niets gemist.",
        "more": "nog {count}",
        "morning": "Goedemorgen.",
        "reply": "Antwoorden",
        "title_done": "Klaar",
        "title_question": "Vraag",
        "title_failed": "Niet gelukt",
        "title_approval": "Goedkeuring nodig",
    },
}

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


def say(language: str | None, key: str, **values: object) -> str:
    texts = SENTENCES.get((language or "en").split("-")[0].lower(), SENTENCES["en"])
    return re.sub(r"[.]{4}", "...", texts[key].format(**values))


def plain(text: str) -> str:
    """A spoken sentence as it is compared: lower case, no punctuation at the end."""
    return re.sub(r"\s+", " ", text.replace("\u2019", "'")).strip(" .,!?").lower()


def is_stop(text: str) -> bool:
    return STOP.fullmatch(plain(text)) is not None


def is_status(text: str) -> bool:
    return STATUS.fullmatch(plain(text)) is not None


def is_missed(text: str) -> bool:
    return MISSED.fullmatch(plain(text)) is not None


def spoken(text: str, language: str | None = None) -> str:
    """An agent's answer without what a voice can't say, and not too long."""
    text = re.sub(r"```.*?(```|$)", " ", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"^\s*\|?[\s:|-]{3,}\|?\s*$", " ", text, flags=re.M)
    text = re.sub(r"^\s*(#{1,6}|>|[-*+]|\d+\.)\s+", "", text, flags=re.M)
    text = re.sub(r"(\*\*|__|`|~~)", "", text)
    text = re.sub(r"(?<!\w)[*_](\S[^*_\n]*?)[*_](?!\w)", r"\1", text)
    text = text.replace("|", ", ")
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
    text = re.sub(r"\s+", " ", text).strip().rstrip(".,")
    return text if len(text) <= 60 else text[:60].rsplit(" ", 1)[0] + "..."


def listing(parts: list[str], word: str) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {word} {parts[-1]}"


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


def short_label(label: object) -> str:
    """ "Tea (Recommended)" -> "Tea"."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", str(label)) or str(label)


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


def permission(text: str) -> tuple[str, int | None]:
    """The answer to "Can I ask it now?": yes, no (and for how many minutes) or screen. Unclear is no."""
    said = plain(text)
    if re.search(rf"\b{SCREEN}$|\b(stop asking|don't ask( me)? again|vraag (het )?niet (meer|opnieuw))\b", said):
        return "screen", None
    if minutes := minutes_in(said):
        return "no", minutes
    if re.search(r"\b(later|straks|busy|bezig)\b", said):
        return "no", None
    return ("yes" if agreed(said) else "no"), None


def postponed(text: str) -> tuple[str, int | None] | None:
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


def option_for(question: dict, text: str) -> str | list[str] | None:
    """The option that was named, by its own label. None when it was none of them, or not clear which."""
    said = plain(text)
    numbers = {"one": 1, "first": 1, "two": 2, "second": 2, "three": 3, "third": 3, "four": 4, "fourth": 4,
               "een": 1, "eerste": 1, "twee": 2, "tweede": 2, "drie": 3, "derde": 3, "vier": 4, "vierde": 4}  # fmt: skip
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
            index = numbers.get(number[1]) or (int(number[1]) if number[1].isdecimal() else 0)
            if 1 <= index <= len(labels):
                named = [labels[index - 1][1]]
    if question.get("multiSelect"):
        return named or None
    return named[0] if len(named) == 1 else None


def own_words(question: dict, text: str) -> str | list[str]:
    return [text.strip()] if question.get("multiSelect") else text.strip()


def answer_for(question: dict, text: str) -> str | list[str]:
    """What was said, as an answer: an option's own label when it names one."""
    named = option_for(question, text)
    return own_words(question, text) if named is None else named
