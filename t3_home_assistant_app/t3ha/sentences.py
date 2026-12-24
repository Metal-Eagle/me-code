"""The fixed sentences the app says, in every language it knows, and the note agents get with a voice task."""

from __future__ import annotations

import re

AGENT_NOTE = (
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
        "reply": "Answer",
        "title_done": "Done",
        "title_question": "Question",
        "title_failed": "Didn't work",
        "title_approval": "Approval needed",
    },
    "nl": {
        "not_linked": "Ik ben nog niet verbonden met een T3 Code-computer. Open de pagina van de app in Home Assistant om er een te koppelen.",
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
        "reply": "Antwoorden",
        "title_done": "Klaar",
        "title_question": "Vraag",
        "title_failed": "Niet gelukt",
        "title_approval": "Goedkeuring nodig",
    },
}


def say(language: str | None, key: str, **values: object) -> str:
    """One of the fixed sentences. A language that is not there gets English."""
    texts = SENTENCES.get((language or "en").split("-")[0].lower(), SENTENCES["en"])
    # A shortened title ends with "...", and the sentence adds its own full stop.
    return re.sub(r"[.]{4}", "...", texts[key].format(**values))
