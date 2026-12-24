import pytest
from t3ha import speech


def test_every_language_has_every_sentence():
    keys = {language: set(texts) for language, texts in speech.SENTENCES.items()}
    assert len({frozenset(k) for k in keys.values()}) == 1
    assert speech.say("fr", "nothing") == speech.say("en", "nothing")


@pytest.mark.parametrize("text", ["Stop.", "never mind", "Cancel that", "laat maar", "stop de taak"])
def test_stop(text):
    assert speech.is_stop(text)


@pytest.mark.parametrize("text", ["Stop the music in the hall", "how do I stop a leak", "cancel my order"])
def test_not_stop(text):
    assert not speech.is_stop(text)


def test_status():
    assert speech.is_status("What are you doing?") and speech.is_status("Ben je al klaar?")
    assert not speech.is_status("What are you doing tonight with the lights")


def test_spoken():
    text = (
        "## Result\n\n- **One** in `a.py`\n- [two](https://example.com/x)\n\n```py\ncode()\n```\nsnake_case_name stays"
    )
    assert speech.spoken(text) == "Result. One in a.py. two. snake_case_name stays."
    long = speech.spoken("This is a sentence. " * 100)
    assert len(long) < 700 and long.endswith("The rest is in T3 Code.")


def test_no_four_dots():
    assert "...." not in speech.say("en", "done", title=speech.title_of("word " * 40))


def test_pick_project():
    projects = {"a": "app", "b": "garden-app"}
    assert speech.pick_project("In garden app: fix it", projects) == ("b", "fix it")
    assert speech.pick_project("voor project app, repareer het", projects) == ("a", "repareer het")
    assert speech.pick_project("In apple land, sing", projects) == (None, "In apple land, sing")
    assert speech.pick_project("In app", projects) == (None, "In app")


def test_answer_for():
    question = {"options": [{"label": "Tea"}, {"label": "Green tea"}, {"label": "Water"}]}
    assert speech.answer_for(question, "Water please") == "Water"
    assert speech.answer_for(question, "the third") == "Water"
    assert speech.answer_for(question, "not water") == "not water"
    assert speech.answer_for(question, "green tea") == "Green tea"
    assert speech.answer_for({**question, "multiSelect": True}, "tea and water") == ["Tea", "Water"]
