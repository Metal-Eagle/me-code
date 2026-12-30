# me-code

**Powered by T3**

[![CI](https://github.com/Metal-Eagle/t3-home-assistant-app/actions/workflows/ci.yaml/badge.svg)](https://github.com/Metal-Eagle/t3-home-assistant-app/actions/workflows/ci.yaml)

> This is my own, unofficial project. It runs T3 Code, but it is not made by, affiliated with, endorsed by or maintained by
> T3 Tools, Inc. The names "T3" and "T3 Code" belong to T3 Tools, Inc.

I wanted [T3 Code](https://github.com/pingdotgg/t3code) in my Home Assistant, so I made this app (add-on). It puts T3
Code's own web interface in the sidebar, and you can give tasks to your agents by voice. You can link it to
the machine where you already have T3 Code, or install an agent in the app and let it run on Home Assistant itself.

![The app's own settings: connect a machine, and choose what voice may do](art/settings.png)

<img src="art/phone.png" width="260" alt="T3 Code's settings on a phone, with me-code on top of the menu">

## What you can do with it

- **T3 Code in the sidebar.** You connect your machine once, and then you have your projects and threads in every browser
  and on your phone.
- **Give tasks by voice.** Just say it to a voice satellite. A short question gets an answer right away, a longer task goes
  on in the background and you hear how it went.
- **Answer questions from your agents**, out loud or with buttons on your phone.
- **Ask "What did I miss?"** and you hear what is done, what failed and what is waiting for you.
- **Use it in dashboards and automations**, with entities, events and an action to start a task.
- **Let agents control your home**, but only what you expose to voice assistants. This is off until you turn it on.
- **Keep it quiet** at night, or while something is on, like a helper you switch yourself.

The fixed voice sentences are in English and Dutch for now. The tasks can be in any language your agent speaks.

## What you need

- Home Assistant OS on a 64-bit Intel/AMD or ARM processor. I run it on 2026.12. It should work from 2025.10, but I
  didn't test it on a version that old.
- About 400 MB of free memory and 2 GB of disk on that machine.
- For voice, and for agents that control your home: another machine on your network with T3 Code 0.1.17 or newer, and an
  agent that is signed in. Tasks by voice always go to that machine for now.

Without that other machine you can install an agent in the app itself, in the app's settings. Your threads then run on Home
Assistant.

> **Warning:** tasks run on your T3 Code machine with the rights T3 Code has there, and anyone a satellite can hear can
> give one. So please read [this part of the documentation](t3_home_assistant_app/DOCS.md#read-this-first) before you
> connect it.

## Install

[![Add this repository to your Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FMetal-Eagle%2Ft3-home-assistant-app)

1. Press the button. Or go to **Settings > Apps > Install app**, open **Repositories** in the menu and add
   `https://github.com/Metal-Eagle/t3-home-assistant-app`.
2. Install **me-code**, start it and open **T3 Code** in the sidebar.
3. T3 Code asks to set up agents. Choose **Start without an agent**. You can add one later.
4. Run `t3 pair` on your other machine, and paste the link you get in the app's own settings. Those are
   under **me-code**, on top of the menu of T3 Code's settings.

That's it for the sidebar. How to set up voice and the rest is in the
[documentation](t3_home_assistant_app/DOCS.md#set-up).

## How it works

```
voice satellite -> Home Assistant -> this app, with T3 Code inside == link ==> your machine, with T3 Code and your agents
```

The app keeps T3 Code up to date by itself. Every new version is first tested in this app, so an update that breaks the
page is held back.

## Something not working?

Have a look at [Problems](t3_home_assistant_app/DOCS.md#problems) first. Not in there? Then
[open an issue](https://github.com/Metal-Eagle/t3-home-assistant-app/issues/new/choose). If you found something that is not
safe, please don't open an issue but use [SECURITY.md](SECURITY.md). What changed in each version is in the
[changelog](t3_home_assistant_app/CHANGELOG.md).

## Privacy

I don't collect anything, and the app turns T3 Code's telemetry off too. It downloads T3 Code from its official GitHub
release, and looks up versions in the npm registry and in the list of tested versions in this repository. An agent is only
downloaded when you install one. Your settings and the link stay in the app's own storage. What you say goes to the AI
provider you use in T3 Code.

## Develop

```
uv venv --python 3.13
uv pip install -r t3_home_assistant_app/requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format .
npx prettier@3.6.2 --write "t3_home_assistant_app/t3ha/static/*.{js,css}"
cd t3_home_assistant_app && ../.venv/bin/python -m t3ha --data ../data --local
```

Then open <http://127.0.0.1:8099>. `--local` lets only your own machine open the page.

Want to change something? Start with [AGENTS.md](AGENTS.md). It tells what is where, how the parts work together and what
to look out for, also if you are not an agent.

### Release

1. On a branch `release-<version>`, raise `version` in `config.yaml` and add to `CHANGELOG.md`.
2. Push it. When all tests pass, [CI](.github/workflows/ci.yaml) puts the image on ghcr.io.
3. Then merge it to `main`. Home Assistant offers the version from there, so the image has to be there first.

To try the app as a local app, without that image, leave `image` out of its `config.yaml`.

A new T3 Code is [tested](tests_browser/README.md) every three hours. When that fails, the version is held back for
everyone until the test passes, so have a look at why.

## License

[MIT](LICENSE). T3 Code is MIT too, © T3 Tools Inc. It is downloaded by the app and is not part of this repository.
