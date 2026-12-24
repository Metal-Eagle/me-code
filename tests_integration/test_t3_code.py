from unittest.mock import patch

import pytest
from aiohttp import web
from homeassistant.config_entries import SOURCE_HASSIO, SOURCE_USER, ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
from t3ha.bridge import DOMAIN, Bridge
from t3ha.settings import Settings, Store

STATE = {"known": True, "running": ["Roof"], "waiting": ["Door"], "last": None, "t3": "1.2.3"}


@pytest.fixture
async def app(hass, tmp_path, unused_tcp_port, socket_enabled):
    """The app's own end of the connection."""

    async def command(asked):
        return asked["type"] == "start", f"did {asked.get('text', 'not stop')}"

    bridge = Bridge(None, Settings(integration=True), Store(tmp_path / "b.json"), command)
    bridge._saved["key"] = "secret"
    made = web.Application()
    made.router.add_get("/integration", bridge.handle)
    runner = web.AppRunner(made)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", unused_tcp_port).start()
    bridge.port = unused_tcp_port
    await bridge.show(STATE)
    yield bridge
    await bridge.close()
    await runner.cleanup()


def found(port, uuid="u1", key="secret"):
    config = {"host": "127.0.0.1", "port": port, "key": key, "slug": "local_app", "addon": "T3 app"}
    return HassioServiceInfo(config=config, name="T3 app", slug="local_app", uuid=uuid)


async def discover(hass, info):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_HASSIO}, data=info)


@pytest.fixture
async def entry(hass, app):
    # What the app showed before there was an integration must not take the names.
    hass.states.async_set("sensor.t3_code_running", "5")
    flow = await discover(hass, found(app.port))
    assert flow["type"] == "form" and flow["description_placeholders"] == {"addon": "T3 app"}
    await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    await hass.async_block_till_done()
    made = hass.config_entries.async_entries(DOMAIN)[0]
    assert made.state is ConfigEntryState.LOADED and made.unique_id == "u1"
    yield made
    if made.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(made.entry_id)


async def changed(hass, app, state):
    await app.show(state)
    for _ in range(100):
        await hass.async_block_till_done()
        if hass.config_entries.async_entries(DOMAIN)[0].runtime_data.state == state:
            return
        import asyncio

        await asyncio.sleep(0.01)
    raise AssertionError("It did not arrive.")


async def test_device_and_entities(hass, app, entry):
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.name == "T3 Code" and device.sw_version == "1.2.3"
    names = {one.entity_id for one in er.async_entries_for_device(er.async_get(hass), device.id)}
    assert names == {
        "sensor.t3_code_running",
        "sensor.t3_code_waiting",
        "sensor.t3_code_last_result",
        "binary_sensor.t3_code_needs_you",
        "button.t3_code_stop_the_last_task",
    }
    assert hass.states.get("sensor.t3_code_running").state == "1"
    assert hass.states.get("binary_sensor.t3_code_needs_you").state == "on"
    assert hass.states.get("sensor.t3_code_last_result").state == "unknown"
    last = {"title": "Door", "status": "failed", "text": "No."}
    await changed(hass, app, {**STATE, "waiting": [], "last": last})
    assert hass.states.get("binary_sensor.t3_code_needs_you").state == "off"
    result = hass.states.get("sensor.t3_code_last_result")
    assert result.state == "failed" and result.attributes["title"] == "Door"
    await changed(hass, app, {**STATE, "known": False})
    assert hass.states.get("sensor.t3_code_running").state == "unavailable"


async def test_button_and_action(hass, app, entry):
    answer = await hass.services.async_call(
        DOMAIN, "start_task", {"text": "Fix the roof"}, blocking=True, return_response=True
    )
    assert answer == {"text": "did Fix the roof"}
    with pytest.raises(HomeAssistantError, match="did not stop"):
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.t3_code_stop_the_last_task"}, blocking=True
        )
    with pytest.raises(Exception, match="text"):
        await hass.services.async_call(DOMAIN, "start_task", {}, blocking=True)


async def test_a_short_absence_does_not_show(hass, app, entry):
    import asyncio

    client = entry.runtime_data
    client._grace = 0.3
    with patch("custom_components.t3_code.client.RETRY", (0.1,)):
        await app._hang_up()
        await asyncio.sleep(0.05)
        assert hass.states.get("sensor.t3_code_running").state == "1"
        await asyncio.sleep(1.4)
        assert client._socket is not None and client.state == STATE
    with patch("custom_components.t3_code.client.RETRY", (5,)):
        app._saved["key"] = "other"
        await app._hang_up()
        await asyncio.sleep(0.5)
        assert hass.states.get("sensor.t3_code_running").state == "unavailable"
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(DOMAIN, "start_task", {"text": "x"}, blocking=True)


async def test_found_again(hass, app, entry):
    again = await discover(hass, found(app.port))
    assert again["reason"] == "already_configured"
    # The app was installed again: another announcement, for the same device.
    other = await discover(hass, found(app.port, "u2"))
    await hass.async_block_till_done()
    assert other["reason"] == "already_configured" and entry.unique_id == "u2"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    user = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert user["type"] == "abort"
    assert await hass.config_entries.async_remove(entry.entry_id)
    assert hass.states.get("sensor.t3_code_running") is None


async def test_icons(hass, app, entry, hass_client_no_auth):
    client = await hass_client_no_auth()
    answer = await client.get("/t3_code/icons.js")
    assert answer.status == 200 and "customIcons.t3" in await answer.text()
