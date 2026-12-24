"""What is said."""

from t3ha import sentences, speech


def test_every_language_has_every_sentence():
    """A missing one would only fail at the moment it has to be said."""
    english, dutch = set(sentences.SENTENCES["en"]), set(sentences.SENTENCES["nl"])
    assert english == dutch


def test_markdown_is_not_read_aloud():
    text = (
        "## Result\n\n- **One** in `a.py`\n- [two](https://example.com/x)\n\n```py\ncode()\n```\nsnake_case_name stays"
    )
    assert speech.spoken(text) == "Result. One in a.py. two. snake_case_name stays."


def test_a_long_answer_is_cut_at_a_sentence():
    said = speech.spoken("This is a sentence. " * 100)
    assert len(said) < speech.MAX_SPOKEN + 50
    assert said.endswith("This is a sentence. The rest is in T3 Code.")
