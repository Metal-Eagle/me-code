"""T3 Code's page works inside the app. Which T3 Code: T3_VERSION."""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

APP = Path(__file__).parent.parent / "t3_home_assistant_app"
WEB, VOICE, T3 = 18099, 18400, 18773
ADDRESS = f"http://127.0.0.1:{WEB}/"


def state():
    with urllib.request.urlopen(f"{ADDRESS}api/state", timeout=5) as answer:  # noqa: S310
        return json.load(answer)


def wait_until_running(process, seconds=240):
    end, last = time.monotonic() + seconds, None
    while time.monotonic() < end:
        assert process.poll() is None, "the app stopped"
        try:
            last = state()
        except OSError:
            last = None
        if last and last["state"] == "running":
            return
        time.sleep(1)
    pytest.fail(f"T3 Code did not start: {last}")


@pytest.fixture
def app(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"channel": os.environ.get("T3_VERSION", "stable")}))
    ports = ["--web-port", str(WEB), "--voice-port", str(VOICE), "--t3-port", str(T3)]
    process = subprocess.Popen([sys.executable, "-m", "t3ha", "--data", tmp_path, "--local", *ports], cwd=APP)
    try:
        wait_until_running(process)
        yield
    finally:
        process.terminate()
        try:
            process.wait(30)
        except subprocess.TimeoutExpired:
            process.kill()


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser.new_page(viewport={"width": 1300, "height": 850})
        browser.close()


def is_missing(answer):
    """T3 Code answers with its own page, and not with an error, when it doesn't have a file."""
    is_page = "text/html" in answer.headers.get("content-type", "")
    return answer.status >= 400 or (is_page and answer.request.resource_type != "document")


def open_and_close(page, button):
    button.click()
    settings = page.frame_locator("#settings-page")
    expect(settings.locator("#address"), "the app's settings do not open").to_be_attached()
    settings.locator("#close").click()
    expect(page.locator("#settings-page"), "the app's settings do not close").to_have_count(0)


def test_page_and_settings_work(app, page):
    errors, missing, heard = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda answer: missing.append(f"{answer.status} {answer.url}") if is_missing(answer) else None)
    page.on("websocket", lambda socket: socket.on("framereceived", lambda _: heard.append(socket.url)))
    page.goto(ADDRESS)
    code = page.frame_locator("#code-page")

    # A new T3 Code first wants to set up agents, which are on the user's own machine here. See DOCS.md.
    code.get_by_role("button", name="Start without an agent").click(timeout=30_000)
    code.get_by_role("button", name=re.compile("^settings$", re.I)).first.click(timeout=15_000)
    own = code.locator("nav[data-workspace-area='settings-nav']")
    expect(own, "T3 Code's own settings do not open").to_be_visible(timeout=15_000)
    ours = own.locator("[data-me-code]")
    expect(ours, "me-code is not in the menu of T3 Code's settings").to_be_visible(timeout=15_000)
    open_and_close(page, ours)

    page.set_viewport_size({"width": 390, "height": 760})
    expect(ours, "no way to the app's settings on a phone").to_be_visible()
    open_and_close(page, ours)
    expect(page.locator("#settings-bar"), "the bar shows, so the menu was not found").to_be_hidden()

    page.set_viewport_size({"width": 1300, "height": 850})
    page.goto(ADDRESS)
    open_and_close(page, page.locator("#open-settings"))

    assert heard, "T3 Code's page never heard from its server"
    assert not missing, "the page asked for something that is not there"
    assert not errors, "a script in the page failed"
    assert not state()["problem"], "the app can't work with T3 Code's tools"
