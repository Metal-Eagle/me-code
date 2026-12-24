# Tests of the integration

They run in Home Assistant's own test environment, which needs Python 3.14:

```
uv venv --python 3.14 .venv-integration
uv pip install --python .venv-integration pytest-homeassistant-custom-component home-assistant-frontend
.venv-integration/bin/python -m pytest -c tests_integration/pytest.ini tests_integration
```
