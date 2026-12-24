# Test of T3 Code's page

Starts the app with a real T3 Code and opens its page in a browser. It finds a T3 Code that is built differently than
`proxy.py` and `static/t3.js` expect.

```
uv venv .venv-browser
uv pip install --python .venv-browser -r t3_home_assistant_app/requirements.txt -r tests_browser/requirements.txt
.venv-browser/bin/playwright install --only-shell chromium
T3_VERSION=stable .venv-browser/bin/python -m pytest -c tests_browser/pytest.ini tests_browser
```

`T3_VERSION` is stable, nightly or an exact version. It needs about 1.5 GB of memory and 1 GB of disk.

[t3code.yaml](../.github/workflows/t3code.yaml) runs it every three hours on versions that are new, and puts the ones that
pass on the branch `t3code-versions`. The app takes no other version by itself, see `newest` in `runtime.py`.
