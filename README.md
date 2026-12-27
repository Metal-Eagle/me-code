# T3 Home Assistant App (Unofficial)

[![CI](https://github.com/Metal-Eagle/t3-home-assistant-app/actions/workflows/ci.yaml/badge.svg)](https://github.com/Metal-Eagle/t3-home-assistant-app/actions/workflows/ci.yaml)

> **Unofficial.** This project is not made by, affiliated with, endorsed by or maintained by T3 Tools, Inc.
> "T3", "T3 Code" and the T3 logo belong to T3 Tools, Inc.

[T3 Code](https://github.com/pingdotgg/t3code) in Home Assistant: its own web interface in the sidebar, and tasks for
your agents by voice. It is a Home Assistant app (add-on), and works with the T3 Code on your own machine.

![The app's settings inside T3 Code's settings: connect a machine, and choose what voice may do](art/settings.png)

## What it does

- **T3 Code in the sidebar.** Connect your machine once, and see its projects and threads in every browser and phone.
- **Tasks by voice.** Say it to a voice satellite. A short question is answered at once. A long task goes on in the
  background, and you hear how it went.
- **Questions from your agents**, asked aloud or sent to your phone with the answers as buttons.
- **"What did I miss?"** tells what is done, what failed and what waits for you.
- **For dashboards and automations:** entities, events and an action to start a task.
- **Agents can control your home**, only what you expose to voice assistants. Off until you turn it on.

The fixed voice sentences are in English and Dutch. Tasks can be in any language your agent speaks.

## What you need

- Home Assistant 2025.10 or newer, with apps (Home Assistant OS), on a 64-bit Intel/AMD or ARM processor. Tested on
  2026.12.
- About 400 MB of free memory and 2 GB of disk there.
- Another machine on your network with T3 Code 0.1.17 or newer and a signed-in agent. The app itself has no agent and no
  AI sign-in.

> **Warning:** tasks run on your T3 Code machine with the rights T3 Code has there, and anyone a satellite can hear can
> give one. Read [the documentation](t3_home_assistant_app/DOCS.md#read-this-first) before you link it.

## Install

[![Add this repository to your Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FMetal-Eagle%2Ft3-home-assistant-app)

1. Press the button. Or open **Settings > Apps > Install app**, then **Repositories** in the menu, and add
   `https://github.com/Metal-Eagle/t3-home-assistant-app`.
2. Install **T3 Home Assistant App (Unofficial)**, start it and open **T3 Code** in the sidebar.
3. When T3 Code asks to set up agents, choose **Start without an agent**: yours are on your own machine.
4. Run `t3 pair` on that machine, and paste the link it shows under **Settings > Home Assistant**.

The [documentation](t3_home_assistant_app/DOCS.md#set-up) has the rest, such as voice.

## How it works

```
voice satellite -> Home Assistant -> this app, with T3 Code inside == link ==> your machine, with T3 Code and your agents
```

The app updates T3 Code by itself, but only to versions that were tested in this app.

## Help

Look at [Problems](t3_home_assistant_app/DOCS.md#problems) first, then
[open an issue](https://github.com/Metal-Eagle/t3-home-assistant-app/issues/new/choose). Found something that is not
safe? See [SECURITY.md](SECURITY.md). What changed is in the [changelog](t3_home_assistant_app/CHANGELOG.md).

## Privacy

The app has no telemetry and turns T3 Code's off. It downloads T3 Code from its official GitHub release, and looks up
versions in the npm registry and in the list of tested versions in this repository. Your settings and the link stay in
the app's own storage. What you say goes to the AI provider you use in T3 Code.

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

[AGENTS.md](AGENTS.md) has the map of the code: what is where, how the parts work together, and what to look out for.
It is for people as much as for agents.

### Release

1. On a branch `release-<version>`, raise `version` in `config.yaml` and add to `CHANGELOG.md`.
2. Push it. When all tests pass, [CI](.github/workflows/ci.yaml) puts the image on ghcr.io.
3. Then merge it to `main`. Home Assistant offers the version from there, so the image has to be there first.

To try the app as a local app, without that image, leave `image` out of its `config.yaml`.

A new T3 Code is [tested](tests_browser/README.md) every three hours. When that fails, the version is held back for
everyone until the test passes, so look at why.

## License

[MIT](LICENSE). T3 Code is MIT too, © T3 Tools Inc. It is downloaded by the app and is not part of this repository.
