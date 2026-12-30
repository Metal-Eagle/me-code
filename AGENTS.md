# How me-code is made

A Home Assistant app (add-on). It runs T3 Code's own server and shows its page in the sidebar, and it gives what
someone says to T3 Code on the user's own machine. What it does for the user is in
[DOCS.md](t3_home_assistant_app/DOCS.md).

```
voice satellite ─> Home Assistant ─> voice.py ─> tasks.py ─> client.py ─> T3 Code in this app ─link─> user's machine
sidebar (browser) ─> Home Assistant ─> web.py ─> proxy.py ─────────────────┘
```

## Where things are

`t3_home_assistant_app/t3ha/` is the app. Each file starts with what it is for.

| File | What it does |
| --- | --- |
| `__main__.py`, `app.py` | Start and stop. `App` makes all parts, keeps T3 Code running and updated, and links the machine |
| `runtime.py` | Downloads, checks, starts and updates T3 Code |
| `agents.py` | Installs coding agents in the app, for threads that run here |
| `client.py` | Calls T3 Code's tools over MCP. `Client`: the one in this app. `MachineClient`: the user's machine |
| `environments.py` | The app's sign-in at the user's machines |
| `voice.py` | The voice assistant that Home Assistant sees (Wyoming protocol) |
| `tasks.py` | From a sentence to a thread, and follows it to the end |
| `catalog.py` | The projects and models of the machine |
| `asker.py` | Asks agents' questions aloud and on phones, and asks again later |
| `questions.py` | How a question is said or shown, and what an answer does |
| `understanding.py` | What was meant by what was heard (English and Dutch) |
| `sentences.py`, `speech.py` | The fixed sentences, and an agent's text made fit to hear |
| `news.py` | Speaks and sends notifications |
| `board.py` | What agents do, as entities and events, and "What did I miss?" |
| `bridge.py` | Installs the integration below in Home Assistant, and talks with it |
| `home.py` | The MCP server with which agents control the home |
| `ha.py` | Home Assistant's API |
| `web.py`, `page_data.py` | The app's own page and its API, and what that page shows |
| `proxy.py` | T3 Code's page under Home Assistant's long path |
| `settings.py` | The settings, and `Store`: one JSON file |
| `backup.py` | Home Assistant runs it before and after a backup, to let T3 Code stand still |
| `background.py` | Helpers for work in the background |
| `static/` | `shell.*`: the page in the sidebar, with the button to the app's settings. `settings.*`, `menu.js`: those settings. `t3.js`: put in T3 Code's page |

`t3_home_assistant_app/integration/t3_code/` is the integration. It runs in Home Assistant, not in the app, and only
`client.py` there talks to the app (`bridge.py`).

## Words

- **Thread, run**: T3 Code's. A run is one go of the agent in a thread.
- **Task**: a thread started by voice, by the action or on the settings page. The app follows only these to the end.
- **Machine**: a T3 Code of the user, by its environment id. The browser only gets its `short` name.
- **Link**: T3 Code's own connection between two machines. It can only answer threads that it started.
- **Sign-in**: what the app has with "Show projects and threads" on. Needed for the user's own threads.
- **Request**: T3 Code's group of questions that are answered together.
- **Place**: where something is asked: an Assist satellite, or the device id of a Voice Incubator satellite.

## How it works together

- `poll()` looks at how things are, every few seconds. `apply_settings()` makes things as the settings say. Both are
  called again and again, so what fails now is done later. Neither may need the one before.
- Callbacks between the parts are set in `App.__init__`: `on_change`, `on_state`, `has_device`. Only `on_question` is set in
  `asker.py`.
- Expected errors come in groups: `T3_PROBLEMS` (client.py) and `HA_PROBLEMS` (ha.py). Catch those, not `Exception`.
  The texts of `ToolProblem`, `RuntimeProblem` and `ValueError` are shown to the user.
- `/data` has one JSON file for each part. An older or newer app may have written it, so give new fields a default.

## Look out for

- **T3 Code's page is not ours.** `proxy.py` (`rewrite`) and `static/t3.js` depend on how T3 Code is built inside. When its
  page breaks after an update of T3 Code, start there. [tests_browser](tests_browser/README.md) checks it with a real T3 Code, and the app only takes versions that pass.
- **Changed anything in `integration/`?** Raise `version` in its `manifest.json`, or Home Assistant goes on with the old one.
  The user then has to restart Home Assistant once.
- **Names**: the app is me-code, in lower case. Its slug, its image, this repository and the integration (`t3_code`) still have
  older names: changing those makes it another app in Home Assistant. T3 asked for own branding with "powered by T3" next to it, so no T3 logo anywhere, and "T3 Code" only for T3
  Code itself. Their policy also wants a clear line that this is unofficial: keep it in the readmes, the documentation and
  the settings. The device is "T3 Code", because it shows that machine and Home Assistant names the entities after it.
- **me-code in T3 Code's page** is one item on top of the menu of its settings (`t3.js`), with the app's logo and a line under
  it, so nobody takes it for a setting of T3 Code. The settings themselves are in the page around it (`shell.js`).
- **Stopping has to be quick.** Home Assistant kills the app after 30 seconds. A backup does not stop it, but only pauses T3 Code
  (`backup.py`).
- **Who gets in** is checked in `web.py` (`guard`), `voice.py` (`ALLOWED`), `bridge.py` and `home.py` (a key). Agents reach
  only what the user exposes to voice assistants.
- **T3 Code and agents in the app run as the user `t3`**, not as root (`runtime.py`, `USER`). Files that only the app may see are
  `0600` or under `/private`.
- **No secrets in the log**: use `scrub` for text of T3 Code. Nothing personal in the repository, also not in tests.
- A new sentence goes in every language of `sentences.py`. A new setting goes in `settings.py`, `static/settings.html` and
  the lists at the top of `static/settings.js`.

## Check a change

The commands are in [README.md](README.md#develop), those for the integration in
[tests_integration](tests_integration/README.md), and those for T3 Code's page in [tests_browser](tests_browser/README.md).
For a release, follow [README.md](README.md#release). `CHANGELOG.md` has only what the user notices.

Tests are for what really matters: what the user hears or sees, who gets in, and not losing data. No test just to cover a
line. A test checks one behaviour, has that as its name, and tells what broke when it fails: give an `assert` a message
when the values alone don't say it, and use `until(check, what)` to wait for something.
