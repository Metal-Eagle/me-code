import time

from t3ha.settings import Settings, Store
from t3ha.tasks import Tasks

TEA = [{"id": "drink", "question": "Tea or coffee?", "options": [{"label": "Tea"}, {"label": "Coffee"}]}]
TWO = [*TEA, {"id": "milk", "question": "With milk?", "options": []}]


async def test_quick_answer_and_follow_up(tasks, t3):
    t3.script = {"capital": [("completed", "It is **Paris**.")]}
    assert (await tasks.handle("What is the capital?", "c1")).text == "It is Paris."
    await tasks.handle("And the river?", "c1")
    launch, send = t3.of("t3_thread_launch"), t3.of("t3_thread_send")
    assert len(launch) == len(send) == 1
    assert launch[0]["scratch"] and launch[0]["runtimeMode"] == "auto"
    assert launch[0]["modelSelection"] == {"instanceId": "agent", "model": "a-sonnet"}
    await tasks.handle("Something else", "c2")
    assert len(t3.of("t3_thread_launch")) == 2


async def test_project_and_chosen_model(tasks, t3):
    tasks.settings.change({"reply_seconds": 5, "provider": "agent", "model": "big-opus", "effort": "low"})
    await tasks.handle("In the garden app, fix the clock")
    launch = t3.of("t3_thread_launch")[0]
    assert launch["projectId"] == "p1" and "scratch" not in launch and launch["title"] == "fix the clock"
    assert launch["modelSelection"]["options"] == {"effort": "low"}


async def test_long_task_is_told_later(tasks, t3, news, until):
    t3.script = {"long": [("running", ""), ("completed", "All good.")]}
    reply = await tasks.handle("A long one", "c1", satellite="assist_satellite.hall")
    assert "tell you when" in reply.text and not reply.listen
    assert "A long one" in (await tasks.handle("What are you doing?")).text
    t3.threads["t1"]["steps"].pop(0)
    await until(lambda: news.told)
    assert news.told == [("Done: A long one", "Done with this: A long one. All good.", "assist_satellite.hall")]


async def test_quick_answer_is_not_told_twice(tasks, news):
    await tasks.handle("Quick", "c1")
    assert news.told == []


async def test_agent_says_first_what_it_will_do(tasks, t3, news, until):
    t3.script = {"lamp": [("running", "Yes, I'll **fix** the lamp."), ("completed", "The lamp works.")]}
    began = time.monotonic()
    reply = await tasks.handle("Fix the lamp", "c1")
    assert reply.text == "Yes, I'll fix the lamp." and not reply.listen
    assert time.monotonic() - began < tasks.settings.reply_seconds + 0.1
    t3.threads["t1"]["steps"].pop(0)
    await until(lambda: news.told)
    assert news.told[0][1].endswith("The lamp works.")


async def test_answer_said_just_before_the_end_is_not_told_twice(tasks, t3, news, until):
    t3.script = {"capital": [("running", "Paris."), ("completed", "Paris.")]}
    assert (await tasks.handle("What is the capital?", "c1")).text == "Paris."
    t3.threads["t1"]["steps"].pop(0)
    await until(lambda: not tasks.busy)
    assert not news.told


async def test_long_or_missing_opening_gives_the_fixed_sentence(tasks, t3):
    t3.script = {"story": [("running", "word " * 100)]}
    assert "I'm on it" in (await tasks.handle("Tell a story")).text


async def test_ends_while_the_opening_is_read(tasks, t3, news, monkeypatch):
    t3.script = {"lamp": [("running", "I'll do it.")]}

    async def opening(task, until):
        task.answer = "It works."
        tasks._end(task, "completed")
        tasks.report(task)
        return "I'll do it."

    monkeypatch.setattr(tasks, "_opening", opening)
    assert (await tasks.handle("Fix the lamp")).text == "It works." and not news.told


async def test_stop(tasks, t3, news):
    t3.script = {"long": [("running", "")]}
    await tasks.handle("A long one", "c1")
    assert (await tasks.handle("Stop.", "other")).text == "Stopped: A long one."
    assert t3.of("t3_thread_interrupt") and not tasks.busy and not news.told
    assert "not working" in (await tasks.handle("stop", "other")).text


async def test_questions(tasks, t3):
    t3.script = {"drink": [("question", TWO), ("completed", "Enjoy.")]}
    reply = await tasks.handle("Get a drink", "c1")
    assert reply.listen and reply.text == "Tea or coffee? You can choose Tea or Coffee."
    reply = await tasks.handle("the second one", "c1")
    assert reply.listen and reply.text == "With milk?"
    assert (await tasks.handle("a little", "c1")).text == "Enjoy."
    answer = [a for a in t3.of("t3_pending_request") if a["action"] == "respond"]
    assert len(answer) == 1 and answer[0]["answers"] == {"drink": "Coffee", "milk": "a little"}


async def test_answer_in_a_new_conversation(tasks, t3):
    t3.script = {"drink": [("question", TEA), ("completed", "Enjoy.")]}
    await tasks.handle("Get a drink", "c1", device="hall")
    assert (await tasks.handle("tea", "c2", device="hall")).text == "Enjoy."


async def test_elsewhere_or_later_is_not_an_answer(tasks, t3):
    t3.script = {"drink": [("question", TEA)]}
    await tasks.handle("Get a drink", "c1", device="hall")
    await tasks.handle("tea", "c2", device="kitchen")
    tasks.tasks[0].asked_at = time.time() - 1000
    await tasks.handle("tea", "c3", device="hall")
    assert len(t3.of("t3_thread_launch")) == 3


async def test_question_after_the_wait_is_asked_aloud(tasks, asker, t3, news, until):
    t3.script = {"drink": [("running", ""), ("question", TEA), ("completed", "Enjoy.")]}
    await tasks.handle("Get a drink", "c1", device="hall")
    news.replies = ["yes", "coffee"]
    t3.threads["t1"]["steps"].pop(0)
    await until(lambda: news.told)
    assert len(news.asked) == 2 and "Enjoy." in news.told[0][1]


async def test_approval(tasks, t3, news, until):
    t3.script = {"risky": [("approval", ""), ("completed", "Ok.")]}
    assert "approval in T3 Code" in (await tasks.handle("Something risky", "c1")).text
    t3.threads["t1"]["steps"].pop(0)
    await until(lambda: news.told)
    assert news.told[0][0] == "Done: Something risky"


async def test_failed(tasks, t3):
    t3.script = {"bad": [("failed", "")]}
    assert "didn't work out" in (await tasks.handle("A bad one")).text


async def test_not_linked_unreachable_and_empty(tasks, t3):
    assert "didn't hear" in (await tasks.handle(" . ")).text
    t3.down = True
    assert "can't reach" in (await tasks.handle("Hello there")).text
    assert (await tasks.handle("Hallo daar", language="nl-NL")).text != (await tasks.handle("Hello there")).text
    tasks.settings.machine = ""
    assert "not connected" in (await tasks.handle("Hello there")).text


async def test_go_on_with_the_last_one(tasks, t3):
    assert "no earlier" in (await tasks.handle("Continue with the last task")).text
    await tasks.handle("First", "c1")
    await tasks.handle("Continue with the last task and add a test", "c2")
    assert t3.of("t3_thread_send")[0]["message"].endswith("add a test")


async def test_followed_again_after_a_restart(tasks, t3, news, tmp_path, until):
    t3.script = {"long": [("running", ""), ("completed", "All good.")]}
    await tasks.handle("A long one", "c1")
    await tasks.close()
    t3.threads["t1"]["steps"].pop(0)
    again = Tasks(t3, Settings(machine="m1"), news, Store(tmp_path / "tasks.json"))
    again.resume()
    await until(lambda: news.told)
    assert "All good." in news.told[0][1]
    await again.close()


async def test_opening_is_said_as_soon_as_it_is_there(tasks, t3):
    tasks.settings.reply_seconds = 2
    t3.script = {"lamp": [("running", "I'll fix the lamp.")]}
    began = time.monotonic()
    assert (await tasks.handle("Fix the lamp")).text == "I'll fix the lamp."
    assert time.monotonic() - began < 1
