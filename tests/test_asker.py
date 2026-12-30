"""Agents' questions, asked aloud and on a phone."""

import time

import pytest
from conftest import TEA_AND_MILK, look
from mecode.asker import Asker
from mecode.client import ToolProblem
from mecode.questions import buttons

HALL = "assist_satellite.hall"


@pytest.fixture
def aloud(asker):
    asker.settings.change({"ask_aloud": True})
    return asker


def minutes_left(asker, key="q-a"):
    return round((asker.items[key]["due"] - time.time()) / 60)


def button(news, title):
    """What the phone sends back when this button of the last notification is pressed."""
    actions = {one["title"]: one["action"] for one in news.buttons[-1]["actions"]}
    assert title in actions, "the notification does not have this button"
    return actions[title]


def lose_answers(t3, monkeypatch):
    """T3 Code can be read, but answers do not arrive."""
    call = t3.call

    async def broken(tool, arguments=None, timeout=60):
        if arguments and arguments.get("action") == "respond":
            raise ToolProblem("away")
        return await call(tool, arguments)

    monkeypatch.setattr(t3, "call", broken)


# -------------------------------------------------------------------- aloud


async def test_asks_permission_first_and_sends_the_answer(aloud, t3, news):
    t3.add_own_thread("a")
    news.replies = ["Yes, go ahead.", "the first one"]
    await look(aloud)
    assert news.asked == [
        (HALL, "I have a question about Thread a. Can I ask it now?"),
        (HALL, "Tea or coffee? You can choose Tea or Coffee."),
    ]
    assert t3.answers() == [{"drink": "Tea (Recommended)"}]
    assert not aloud.items, "an answered question must not be asked again"


@pytest.mark.parametrize(
    ("replies", "minutes", "said"),
    [
        pytest.param([], 15, [], id="nobody there"),
        pytest.param(["No."], 15, ["Okay, I'll ask again in 15 minutes."], id="no"),
        pytest.param(["Ask me in an hour"], 60, ["Okay, I'll ask again in 60 minutes."], id="in an hour"),
        pytest.param(["Yes", "Ask me later"], 15, [], id="yes, but then later"),
    ],
)
async def test_asks_again_later(aloud, t3, news, replies, minutes, said):
    t3.add_own_thread("a")
    news.replies = list(replies)
    await look(aloud)
    assert minutes_left(aloud) == minutes
    assert news.said == said
    asked = len(news.asked)
    await look(aloud)
    assert len(news.asked) == asked, "it asked again before the time was over"
    assert t3.answers() == []


async def test_the_wait_goes_on_after_a_restart(aloud, t3, news):
    """Every backup restarts the app. It must not ask again each time."""
    t3.add_own_thread("a")
    news.replies = ["in 20 minutes"]
    await look(aloud)
    restarted = Asker(aloud.tasks, news, aloud.settings, aloud._store, lambda: t3)
    await look(restarted)
    assert minutes_left(restarted) == 20
    assert len(news.asked) == 1


async def test_on_screen_means_never_again(aloud, t3, news):
    t3.add_own_thread("a")
    news.replies = ["I'll do it on screen"]
    await look(aloud)
    aloud.items["q-a"]["due"] = 0
    await look(aloud)
    assert len(news.asked) == 1


async def test_an_unknown_answer_is_said_back_first(aloud, t3, news):
    t3.add_own_thread("a")
    news.replies = ["yes", "some water", "no, coffee"]
    await look(aloud)
    assert news.asked[-1][1] == "I heard: some water. Is that your answer?"
    assert t3.answers() == [{"drink": "Coffee"}]


async def test_never_asks_approvals_or_other_projects(aloud, t3, news):
    """Anyone near the satellite can answer, so an approval must never be given by voice."""
    t3.add_own_thread("a", step="approval", value="")
    t3.add_own_thread("b", project="not chosen")
    await look(aloud)
    assert news.asked == []
    assert news.sent == []


async def test_quiet_time_sends_only_one_notification(aloud, t3, news):
    t3.add_own_thread("a")
    news.loud = False
    await look(aloud)
    await look(aloud)
    assert news.asked == [], "nothing may be spoken in quiet time"
    assert len(news.sent) == 1


async def test_an_answer_that_does_not_arrive_is_asked_again(aloud, t3, news, monkeypatch):
    t3.add_own_thread("a")
    news.replies = ["yes", "tea"]
    lose_answers(t3, monkeypatch)
    await look(aloud)
    assert news.said == ["I couldn't send your answer. I'll ask again later."]
    assert minutes_left(aloud) == 15


# --------------------------------------------------------------- on a phone


async def test_a_button_answers_and_the_notification_goes_away(asker, t3, news):
    t3.add_own_thread("a")
    await look(asker)
    await asker.phone(button(news, "Tea"), "")
    assert t3.answers() == [{"drink": "Tea (Recommended)"}]
    assert news.cleared == [news.buttons[0]["tag"]]


async def test_a_button_of_an_answered_question_does_nothing(asker, t3, news):
    """An old notification can still be on another phone. It must not answer the next question."""
    t3.add_own_thread("a", value=TEA_AND_MILK)
    await look(asker)
    old = button(news, "Coffee")
    await asker.phone(button(news, "Tea"), "")
    assert news.sent[-1][1] == "With what?"
    await asker.phone(old, "")
    await asker.phone(button(news, "Answer"), " Just a little milk ")
    assert t3.answers() == [{"drink": "Tea (Recommended)", "milk": "Just a little milk"}]


async def test_a_press_that_does_not_arrive_gets_a_new_notification(asker, t3, news, monkeypatch):
    t3.add_own_thread("a")
    await look(asker)
    lose_answers(t3, monkeypatch)
    await asker.phone(button(news, "Tea"), "")
    assert [text for _, text in news.sent[1:]] == [
        "Your answer didn't arrive. Try again.",
        "Tea or coffee? You can choose Tea or Coffee.",
    ]


async def test_the_phone_is_first_while_it_is_asked_aloud(aloud, t3, news):
    t3.add_own_thread("a", value=TEA_AND_MILK)

    async def answer_on_the_phone_too():
        await aloud.phone(button(news, "Coffee"), "")
        return "tea"

    replies = iter(["yes", answer_on_the_phone_too, "sugar"])

    async def ask(place, text):
        reply = next(replies)
        return await reply() if callable(reply) else reply

    news.ask = ask
    await look(aloud)
    assert t3.answers() == [{"drink": "Coffee", "milk": "sugar"}], "tea was no answer to the second question"


def test_typing_is_one_of_the_three_buttons_android_shows():
    four = {"options": [{"label": label} for label in "ABCD"]}
    shown = [one["title"] for one in buttons(four, "tag", 0, "en")["actions"]]
    assert shown == ["A", "B", "Answer", "C", "D"]
