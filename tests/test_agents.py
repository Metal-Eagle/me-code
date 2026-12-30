"""Installing coding agents in the app."""

import pytest
from aiohttp import ClientSession
from conftest import until
from mecode import agents
from mecode.agents import Agent, Agents
from mecode.runtime import Runtime

PUT = "mkdir -p ~/.local/bin && echo x > ~/.local/bin/good"


@pytest.fixture
async def made(tmp_path, monkeypatch):
    known = {
        "good": Agent("Good", "good", PUT, (".good",)),
        "bad": Agent("Bad", "bad", "echo no such release; false | cat"),
        "slow": Agent("Slow", "slow", "sleep 60"),
    }
    monkeypatch.setattr(agents, "AGENTS", known)
    async with ClientSession() as session:
        made = Agents(Runtime(tmp_path, session, 1))
        yield made
        await made.close()


def shown(made, key):
    return next(one for one in made.shown() if one["id"] == key)


async def do(made, key, what):
    made.begin(key, what)
    await until(lambda: not shown(made, key)["busy"], f"the end of {what} {key}")


async def test_installs_and_removes_but_keeps_the_sign_in(made):
    await do(made, "good", "install")
    assert shown(made, "good")["installed"]
    (made.runtime.home / ".good").mkdir()
    (made.runtime.home / ".good-login").touch()
    await do(made, "good", "remove")
    assert not shown(made, "good")["installed"]
    assert not (made.runtime.home / ".good").exists()
    assert (made.runtime.home / ".good-login").exists()


async def test_tells_why_an_installer_failed(made):
    """Also when only the download before the pipe fails."""
    await do(made, "bad", "install")
    assert "no such release" in shown(made, "bad")["problem"]


async def test_refuses_what_is_unknown_or_busy(made):
    with pytest.raises(ValueError, match="not something"):
        made.begin("; rm -rf /", "install")
    made.begin("slow", "install")
    with pytest.raises(ValueError, match="already"):
        made.begin("slow", "remove")
