import time

import pytest
from t3ha import speech
from t3ha.asker import Asker
from t3ha.client import ToolProblem
from t3ha.settings import Store

TEA = [{"id": "drink", "question": "Tea or coffee?", "options": [{"label": "Tea (Recommended)"}, {"label": "Coffee"}]}]
HALL = "assist_satellite.hall"


@pytest.fixture
def own(tasks, t3):
    """The user's own threads, in a project that is chosen."""
    tasks.settings.change({"ask_aloud": True, "ask_projects": ["p1"], "ask_satellite": HALL, "reply_seconds": 5})

    def add(name, project="p1", step="question", value=TEA):
        t3.threads[name] = {"run": "r", "steps": [(step, value), ("completed", "Ok.")], "project": project}

    return add


def answers(t3):
    return [a["answers"] for a in t3.of("t3_pending_request") if a["action"] == "respond"]


async def look(asker):
    await asker.look()
    await asker.ask_due()


@pytest.fixture
async def still(tasks, t3, news, tmp_path):
    """An asker that only looks when told to."""
    return Asker(tasks, news, tasks.settings, Store(tmp_path / "q.json"), lambda: t3)


def minutes(asker, key="q-a"):
    return round((asker.items[key]["due"] - time.time()) / 60)


async def test_asks_first_if_it_may(still, own, t3, news):
    own("a")
    news.replies = ["Yes, go ahead.", "the first one"]
    await look(still)
    assert news.asked == [
        (HALL, "I have a question about Thread a. Can I ask it now?"),
        (HALL, "Tea or coffee? You can choose Tea or Coffee."),
    ]
    assert answers(t3) == [{"drink": "Tea (Recommended)"}] and not still.items
    assert news.sent == [("Question: Thread a", "Tea or coffee? You can choose Tea or Coffee.")]


@pytest.mark.parametrize(
    ("replies", "wait", "said"),
    [
        ([], 15, None),
        (["No."], 15, "15 minutes"),
        (["What?"], 15, "15 minutes"),
        (["Ask me in an hour"], 60, "60 minutes"),
        (["Yes", None], 15, None),
        (["Yes", "Ask me again in half an hour"], 30, "30 minutes"),
    ],
)
async def test_asks_again_later(still, own, t3, news, replies, wait, said):
    own("a")
    news.replies = replies
    await look(still)
    assert minutes(still) == wait and not answers(t3)
    assert (said in news.said[0]) if said else not news.said
    times = len(news.asked)
    await look(still)
    assert len(news.asked) == times
    still.items["q-a"]["due"] = 0
    news.replies = ["yes", "coffee"]
    await look(still)
    assert answers(t3) == [{"drink": "Coffee"}] and len(news.sent) == 1


async def test_on_screen(still, own, t3, news):
    own("a")
    news.replies = ["I'll do it on screen"]
    await look(still)
    still.items["q-a"]["due"] = 0
    await look(still)
    assert len(news.asked) == 1 and not answers(t3)
    t3.threads["a"]["steps"].pop(0)
    await look(still)
    assert not still.items


async def test_answered_on_screen_meanwhile(still, own, t3, news):
    own("a")
    news.replies = ["yes", lambda: t3.threads["a"]["steps"].pop(0) and "tea"]
    await look(still)
    assert not answers(t3) and not still.items


async def test_one_permission_for_more(still, own, t3, news):
    own("a")
    own("b")
    news.replies = ["yes", "tea", "coffee"]
    await look(still)
    assert "2 questions" in news.asked[0][1] and news.asked[1][1].startswith("About Thread a.")
    assert answers(t3) == [{"drink": "Tea (Recommended)"}, {"drink": "Coffee"}] and len(news.asked) == 3


async def test_not_heard_well(still, own, t3, news):
    own("a")
    news.replies = ["yes", "some water", "no, coffee"]
    await look(still)
    assert "I heard: some water" in news.asked[2][1] and answers(t3) == [{"drink": "Coffee"}]
    own("b")
    news.replies = ["yes", "some water", "yes"]
    await look(still)
    assert answers(t3)[1] == {"drink": "some water"}


async def test_only_chosen_projects_and_no_approvals(still, own, tasks, t3, news):
    own("a", project="p2")
    own("b", step="approval", value="")
    await look(still)
    assert not news.asked and not news.sent
    tasks.settings.ask_aloud = False
    own("c")
    await look(still)
    assert not news.asked


async def test_quiet_time(still, own, t3, news):
    own("a")
    news.loud = False
    await look(still)
    await look(still)
    assert not news.asked and len(news.sent) == 1
    news.loud, news.replies = True, ["yes", "tea"]
    await look(still)
    assert answers(t3) and len(news.sent) == 1


async def test_timer_goes_on_after_a_restart(still, own, tasks, t3, news):
    own("a")
    news.replies = ["in 20 minutes"]
    await look(still)
    again = Asker(tasks, news, tasks.settings, still._store, lambda: t3)
    await look(again)
    assert minutes(again) == 20 and len(news.asked) == 1


async def test_answer_does_not_arrive(still, own, t3, news, monkeypatch):
    own("a")
    news.replies = ["yes", "tea"]
    real = t3.call

    async def call(tool, a=None, timeout=60):
        if a and a.get("action") == "respond":
            raise ToolProblem("no")
        return await real(tool, a)

    monkeypatch.setattr(t3, "call", call)
    await look(still)
    assert "couldn't send" in news.said[0] and minutes(still) == 15


async def test_machine_away_keeps_the_timer(still, own, t3, news):
    own("a")
    await look(still)
    t3.down = True
    await look(still)
    assert still.problem and minutes(still) == 15
    still.machine = lambda: None
    await still.look()
    assert "not signed in" in still.problem


async def test_question_in_the_conversation_needs_no_permission(still, tasks, t3, news):
    t3.script = {"drink": [("question", TEA), ("completed", "Enjoy.")]}
    reply = await tasks.handle("Get a drink", "c1", satellite=HALL)
    assert reply.text.startswith("Tea or coffee?")
    await look(still)
    assert not news.asked and minutes(still, "q-t1") == 15, "asked again when it is not answered there"
    still.items["q-t1"]["due"] = 0
    news.replies = ["yes", "tea"]
    await look(still)
    assert [a[0] for a in news.asked] == [HALL, HALL] and answers(t3)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sure, ask it", ("yes", None)),
        ("Ja, vraag maar", ("yes", None)),
        ("Not now", ("no", None)),
        ("Later", ("no", None)),
        ("Over een half uur", ("no", 30)),
        ("in 45 minutes", ("no", 45)),
        ("In two hours please", ("no", 120)),
        ("I'll do it on the screen", ("screen", None)),
        ("Ik doe het zelf", ("screen", None)),
        ("banana", ("no", None)),
    ],
)
def test_permission(text, expected):
    assert speech.permission(text) == expected


def test_postponed_is_not_an_answer():
    assert speech.postponed("ask me later") == ("no", None)
    assert speech.postponed("I'll do it on screen") == ("screen", None)
    for text in ("in an hour", "coffee", "do it on the server", "remind the user later"):
        assert speech.postponed(text) is None


def test_options():
    ask = {"options": [{"label": "Yes, both of them"}, {"label": "No"}, {"label": "Postgres database (Recommended)"}]}
    assert speech.option_for(ask, "yeah") == "Yes, both of them"
    assert speech.option_for(ask, "nope") == "No"
    assert speech.option_for(ask, "Postgres") == "Postgres database (Recommended)"
    assert speech.option_for(ask, "something else") is None
