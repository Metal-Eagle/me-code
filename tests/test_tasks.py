"""Tasks given by voice, from the sentence to the news about how it went."""

import pytest
from conftest import TEA_AND_MILK, until
from mecode.settings import Settings, Store
from mecode.tasks import Tasks

HALL = "assist_satellite.hall"


async def test_a_quick_answer_is_said_once(tasks, t3, news):
    t3.script = {"capital": [("completed", "It is **Paris**.")]}
    reply = await tasks.handle("What is the capital?", "c1")
    assert reply.text == "It is Paris."
    assert news.told == [], "it was said already"


async def test_the_same_conversation_goes_on_in_the_same_thread(tasks, t3):
    await tasks.handle("What is the capital?", "c1")
    await tasks.handle("And the river?", "c1")
    await tasks.handle("Something else", "c2")
    assert len(t3.of("t3_thread_send")) == 1
    assert len(t3.of("t3_thread_launch")) == 2


async def test_what_t3_code_is_asked_to_start(tasks, t3):
    """Without choices: a new empty folder, the access of the link and the first Sonnet."""
    await tasks.handle("What is the capital?")
    launch = t3.of("t3_thread_launch")[0]
    assert launch["scratch"] is True
    assert launch["runtimeMode"] == "auto"
    assert launch["modelSelection"] == {"instanceId": "agent", "model": "a-sonnet"}


async def test_the_project_and_model_that_were_chosen(tasks, t3):
    tasks.settings.change({"reply_seconds": 5, "provider": "agent", "model": "big-opus", "effort": "low"})
    await tasks.handle("In the garden app, fix the clock")
    launch = t3.of("t3_thread_launch")[0]
    assert launch["projectId"] == "p1"
    assert launch["title"] == "fix the clock"
    assert launch["modelSelection"] == {"instanceId": "agent", "model": "big-opus", "options": {"effort": "low"}}


async def test_a_long_task_is_told_later_where_it_was_asked(tasks, t3, news):
    t3.script = {"long": [("running", ""), ("completed", "All good.")]}
    reply = await tasks.handle("A long one", satellite=HALL)
    assert reply.text == "I'm on it. I'll tell you when it's done."
    t3.next_step()
    await until(lambda: news.told, "the news that the task is done")
    assert news.told == [("Done: A long one", "Done with this: A long one. All good.", HALL)]


async def test_the_agent_first_says_what_it_will_do(tasks, t3, news):
    t3.script = {"lamp": [("running", "Yes, I'll **fix** the lamp."), ("completed", "The lamp works.")]}
    reply = await tasks.handle("Fix the lamp")
    assert reply.text == "Yes, I'll fix the lamp."
    t3.next_step()
    await until(lambda: news.told, "the news that the lamp works")
    assert news.told[0][1].endswith("The lamp works.")


async def test_stop(tasks, t3, news):
    t3.script = {"long": [("running", "")]}
    await tasks.handle("A long one", "c1")
    reply = await tasks.handle("Stop.", "another conversation")
    assert reply.text == "Stopped: A long one."
    assert len(t3.of("t3_thread_interrupt")) == 1, "the agent itself must stop too"
    assert not tasks.busy


async def test_questions_are_answered_together(tasks, t3):
    """T3 Code wants all answers to a request at once."""
    t3.script = {"drink": [("question", TEA_AND_MILK), ("completed", "Enjoy.")]}
    first = await tasks.handle("Get a drink", "c1")
    assert first.text == "Tea or coffee? You can choose Tea or Coffee."
    assert first.listen, "the satellite has to listen for the answer"
    second = await tasks.handle("the second one", "c1")
    assert second.text == "With what?"
    assert t3.answers() == []
    last = await tasks.handle("a little milk", "c1")
    assert last.text == "Enjoy."
    assert t3.answers() == [{"drink": "Coffee", "milk": "a little milk"}]


@pytest.mark.parametrize(
    ("device", "seconds_ago", "is_answer"),
    [
        pytest.param("hall", 0, True, id="same place"),
        pytest.param("kitchen", 0, False, id="another place"),
        pytest.param("hall", 1000, False, id="much later"),
    ],
)
async def test_an_answer_in_a_new_conversation(tasks, t3, device, seconds_ago, is_answer):
    """Some satellites start a new conversation for every sentence."""
    t3.script = {"drink": [("question", TEA_AND_MILK)]}
    await tasks.handle("Get a drink", "c1", device="hall")
    tasks.tasks[0].asked_at -= seconds_ago
    await tasks.handle("tea", "c2", device=device)
    new_tasks = len(t3.of("t3_thread_launch")) - 1
    assert new_tasks == (0 if is_answer else 1)


async def test_an_approval_is_only_mentioned(tasks, t3):
    """It has to be given in T3 Code itself."""
    t3.script = {"risky": [("approval", "")]}
    reply = await tasks.handle("Something risky")
    assert reply.text.startswith("I need your approval in T3 Code")
    assert not reply.listen


async def test_says_what_is_wrong(tasks, t3):
    assert (await tasks.handle(" . ")).text == "I didn't hear a request."
    t3.down = True
    assert (await tasks.handle("Hello there")).text.startswith("I can't reach your T3 Code machine")
    tasks.settings.machine = ""
    assert (await tasks.handle("Hello there")).text.startswith("I'm not connected to a T3 Code machine")


async def test_a_task_is_followed_again_after_a_restart(tasks, t3, news, tmp_path):
    t3.script = {"long": [("running", ""), ("completed", "All good.")]}
    await tasks.handle("A long one")
    await tasks.close()
    t3.next_step()
    restarted = Tasks(t3, Settings(machine="m1"), news, Store(tmp_path / "tasks.json"))
    restarted.resume()
    await until(lambda: news.told, "the news about a task from before the restart")
    assert news.told[0][1].endswith("All good.")
    await restarted.close()
