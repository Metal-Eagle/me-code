"""What is understood from what was said. English and Dutch."""

import pytest
from mecode import understanding

DRINKS = {"options": [{"label": "Tea"}, {"label": "Green tea"}, {"label": "Water"}]}


@pytest.mark.parametrize(
    ("command", "text", "expected"),
    [
        (understanding.is_stop, "Stop.", True),
        (understanding.is_stop, "laat maar", True),
        (understanding.is_stop, "Stop the music in the hall", False),
        (understanding.is_status, "What are you doing?", True),
        (understanding.is_status, "What are you doing tonight with the lights", False),
        (understanding.is_missed, "Wat heb ik gemist?", True),
        (understanding.is_missed, "What did I miss in the garden app code?", False),
    ],
)
def test_a_command_is_only_the_whole_sentence(command, text, expected):
    """Anything more is a request for an agent, and must not stop a task by accident."""
    assert command(text) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sure, ask it", ("yes", None)),
        ("Not now", ("no", None)),
        ("Over een half uur", ("no", 30)),
        ("In two hours please", ("no", 120)),
        ("I'll do it on the screen", ("screen", None)),
        ("banana", ("no", None)),
    ],
)
def test_permission_to_ask(text, expected):
    assert understanding.permission(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ask me later", ("no", None)),
        ("I'll do it on screen", ("screen", None)),
        ("in an hour", None),
        ("remind the user later", None),
    ],
)
def test_postponing_is_not_mistaken_for_an_answer(text, expected):
    """The last two can be answers to an agent's question, so they must go to the agent."""
    assert understanding.postponed(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Water please", "Water"),
        ("green tea", "Green tea"),
        ("the third", "Water"),
        ("not water", None),
    ],
)
def test_which_option_was_named(text, expected):
    assert understanding.option_for(DRINKS, text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("In garden app: fix it", ("b", "fix it")),
        ("voor project app, repareer het", ("a", "repareer het")),
        ("In apple land, sing", (None, "In apple land, sing")),
    ],
)
def test_project_in_the_request(text, expected):
    assert understanding.pick_project(text, {"a": "app", "b": "garden-app"}) == expected
