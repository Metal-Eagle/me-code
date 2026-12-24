import time

import pytest
from t3ha.asker import Asker, buttons
from t3ha.client import ToolProblem
from t3ha.settings import Store

TEA = [{"id": "drink", "question": "Tea or coffee?", "options": [{"label": "Tea (Recommended)"}, {"label": "Coffee"}]}]
TWO = [*TEA, {"id": "milk", "question": "With what?"}]


@pytest.fixture
def still(tasks, t3, news, tmp_path):
    tasks.settings.change({"ask_projects": ["p1"], "reply_seconds": 5})
    return Asker(tasks, news, tasks.settings, Store(tmp_path / "q.json"), lambda: t3)


def add(t3, value=TEA):
    t3.threads["a"] = {"run": "r", "steps": [("question", value), ("completed", "Ok.")], "project": "p1"}


def answers(t3):
    return [a["answers"] for a in t3.of("t3_pending_request") if a["action"] == "respond"]


async def look(asker):
    await asker.look()
    await asker.ask_due()
    await asker._clear()


def pressed(news, title):
    return next(one["action"] for one in news.buttons[-1]["actions"] if one["title"] == title)


async def test_button(still, t3, news):
    add(t3)
    await look(still)
    await look(still)
    assert not news.asked and len(news.sent) == 1
    button = pressed(news, "Tea")
    await still.phone(button, "")
    assert answers(t3) == [{"drink": "Tea (Recommended)"}] and not still.items
    assert news.cleared == [news.buttons[0]["tag"]]
    await still.phone(button, "")
    assert len(answers(t3)) == 1


async def test_two_questions_and_an_old_button(still, t3, news):
    add(t3, TWO)
    await look(still)
    old = pressed(news, "Coffee")
    await still.phone(pressed(news, "Tea"), "")
    assert news.sent[-1][1] == "With what?" and not answers(t3)
    await still.phone(old, "")
    await still.phone(pressed(news, "Answer"), " Just a little milk ")
    assert answers(t3) == [{"drink": "Tea (Recommended)", "milk": "Just a little milk"}]


async def test_typed_is_not_asked_back(still, t3, news):
    add(t3)
    await look(still)
    await still.phone(pressed(news, "Answer"), "Water please")
    assert answers(t3) == [{"drink": "Water please"}]


async def test_answered_elsewhere_clears_it(still, t3, news):
    add(t3)
    await look(still)
    t3.threads["a"]["steps"].pop(0)
    await look(still)
    assert len(news.cleared) == 1


async def test_does_not_arrive(still, t3, news):
    add(t3)
    await look(still)
    first = pressed(news, "Tea")
    call = t3.call

    async def broken(tool, a=None, timeout=60):
        if a.get("action") == "respond":
            raise ToolProblem("away")
        return await call(tool, a)

    t3.call = broken
    await still.phone(first, "")
    assert "didn't arrive" in news.sent[-2][1]
    t3.call = call
    await still.phone(pressed(news, "Coffee"), "")
    assert answers(t3) == [{"drink": "Coffee"}]


async def test_off_and_nonsense(still, t3, news):
    still.settings.ask_phone = False
    add(t3)
    await look(still)
    assert not news.sent and not still.items
    for action in ("", "OTHER_APP", "T3HA_0123456789abcdef_0_0"):
        await still.phone(action, "x")
    assert not answers(t3)


async def test_phone_while_it_is_asked_aloud(still, t3, news):
    still.settings.change({"ask_aloud": True, "ask_satellite": "assist_satellite.hall"})
    add(t3, TWO)

    async def ask(place, text):
        news.asked.append(text)
        if len(news.asked) == 1:
            return "yes"
        if len(news.asked) == 2:  # The phone is first, so this is no answer to the second question.
            await still.phone(pressed(news, "Coffee"), "")
            return "tea"
        return "sugar"

    news.ask = ask
    await look(still)
    assert news.asked[1:] == ["Tea or coffee? You can choose Tea or Coffee.", "With what?"]
    assert answers(t3) == [{"drink": "Coffee", "milk": "sugar"}]


async def test_voice_task(tasks, t3, news, asker, until):
    t3.script["tea"] = [("running", ""), ("question", TEA), ("completed", "Tea it is.")]
    await tasks.handle("make tea", satellite="assist_satellite.hall", language="en")
    thread = tasks.tasks[0].thread
    t3.threads[thread]["steps"].pop(0)
    await until(lambda: news.sent)
    begin = time.time()
    await asker.phone(pressed(news, "Coffee"), "")
    assert answers(t3) == [{"drink": "Coffee"}] and time.time() - begin < 0.15
    await until(lambda: news.told)
    assert "Tea it is." in news.told[0][1]


def test_buttons():
    four = {"options": [{"label": one} for one in "ABCD"]}
    assert [one["title"] for one in buttons(four, "t", 0, "nl")["actions"]] == ["A", "B", "Antwoorden", "C", "D"]
    assert len(buttons({**four, "multiSelect": True}, "t", 0, "en")["actions"]) == 1
    assert len(buttons({}, "t", 0, None)["actions"]) == 1
