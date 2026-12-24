# T3 Home Assistant App

> **Unofficial.** This project is not made by, affiliated with or endorsed by T3 Tools, Inc.
> "T3" and "T3 Code" are names of T3 Tools, Inc., used here only to say what the app works with.

A Home Assistant app (add-on) with [T3 Code](https://github.com/pingdotgg/t3code)'s own web interface in the sidebar, that
also gives what you say to your own T3 Code machine.
Short questions are answered at once. Long tasks go on in the background, and you hear how they went.

```
voice satellite -> Home Assistant -> this app, with T3 Code inside == link ==> your machine, with T3 Code and your agents
```

There is no agent and no AI sign-in in the app. You link it once to the machine that has them.

> **Warning:** tasks run on your T3 Code machine with the rights T3 Code has there, and anyone a satellite can hear can
> give one. Read [the documentation](t3_home_assistant_app/DOCS.md) before you link it.

## Install

1. In Home Assistant, open **Settings > Apps > App store**, then **Repositories** in the menu.
2. Add `https://github.com/Metal-Eagle/t3-home-assistant-app`.
3. Install **T3 Home Assistant App**, start it and open its page.

The [documentation](t3_home_assistant_app/DOCS.md) has the rest.

## Privacy

The app has no telemetry and turns T3 Code's off. It downloads T3 Code from its official GitHub release and looks up
versions in the npm registry. Your settings and the link stay in the app's own storage.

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

## License

[MIT](LICENSE). T3 Code is MIT too, © T3 Tools Inc. It is downloaded by the app and is not part of this repository.
