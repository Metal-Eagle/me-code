"""What is said."""

import pytest
from mecode import sentences, speech


def test_every_language_has_every_sentence():
    """A missing one would only fail at the moment it has to be said."""
    english, dutch = set(sentences.SENTENCES["en"]), set(sentences.SENTENCES["nl"])
    assert english == dutch


def test_markdown_is_not_read_aloud():
    text = (
        "## Result\n\n- **One** in `a.py`\n- [two](https://example.com/x)\n\n```py\ncode()\n```\nsnake_case_name stays"
    )
    assert speech.spoken(text) == "Result. One in a.py. two. snake_case_name stays."


@pytest.mark.parametrize(
    ("said", "title"),
    [
        ("Okay. Can you make, uh, a button for the lights?", "Make a button for the lights?"),
        ("Kun je de klok maken", "De klok maken"),
        ("fix the clock", "fix the clock"),
        ("Can you", "Can you"),
        ("Willow needs water", "Willow needs water"),
    ],
)
def test_a_title_has_only_what_was_asked(said, title):
    assert speech.title_of_request(said) == title


def test_a_long_answer_is_cut_at_a_sentence():
    said = speech.spoken("This is a sentence. " * 100)
    assert len(said) < speech.MAX_SPOKEN + 50
    assert said.endswith("This is a sentence. The rest is in T3 Code.")
