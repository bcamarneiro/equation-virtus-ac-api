"""Run: uvx --with pytest-homeassistant-custom-component --with habluetooth==7.1.2 pytest tests"""

import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.equation_virtus_ac.const import (
    BASE_URL,
    DOMAIN,
    ENDPOINT_CHANGE_STATE,
    ENDPOINT_CHECK_STATE,
    TOKEN_URL,
)

CHANGE_URL = BASE_URL + ENDPOINT_CHANGE_STATE.format(node_id="node")
FLAGS = ("frostProtectionMode", "selfCleanMode", "healthMode", "quietMode", "sleepMode")


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    yield


@pytest.fixture
def entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "u", "password": "p", "home_id": "home", "node_id": "node", "device_name": "AC"},
    )
    entry.add_to_hass(hass)
    return entry


def mock_api(mock, horizontal="NIV_3", vertical="NIV_2"):
    mock.post(TOKEN_URL, json={"access_token": "a", "refresh_token": "r"})
    mock.post(CHANGE_URL, status=202)
    mock.get(
        BASE_URL + ENDPOINT_CHECK_STATE.format(node_id="node"),
        json={
            "lastReportedDate": "2026-01-01T00:00:00Z",
            "lastReportedValue": {
                "targetTemperature": 22, "currentTemperature": 24, "operatingMode": "COOL",
                "power": "ON", "fanSpeed": "AUTO", "defrostMode": False,
                "swingOrientation": {"horizontal": horizontal, "vertical": vertical},
                **dict.fromkeys(FLAGS, True),
            },
        },
    )


async def call(hass, mock, domain, service, **data):
    entity_ids = hass.states.async_entity_ids(domain)
    entity = data.pop("entity", None)
    entity_id = next(e for e in entity_ids if entity is None or entity in e)
    await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True)
    return [c[2] for c in mock.mock_calls if str(c[1]) == CHANGE_URL][-1]


async def test_untouched_fields_are_null(hass, aioclient_mock, entry):
    mock_api(aioclient_mock)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sent = await call(hass, aioclient_mock, "climate", "set_temperature", temperature=20)
    assert sent["targetTemperature"] == 20
    assert all(sent[k] is None for k in (*FLAGS, "power", "fanSpeed", "swingOrientation"))
    sent = await call(hass, aioclient_mock, "switch", "turn_off", entity="quiet")
    assert sent["quietMode"] is False
    assert all(sent[k] is None for k in FLAGS if k != "quietMode")


async def test_other_swing_axis_is_kept(hass, aioclient_mock, entry):
    mock_api(aioclient_mock)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sent = await call(hass, aioclient_mock, "select", "select_option", entity="vertical", option="position_4")
    assert sent["swingOrientation"] == {"horizontal": "NIV_3", "vertical": "NIV_4"}
    sent = await call(hass, aioclient_mock, "select", "select_option", entity="horizontal", option="auto")
    assert sent["swingOrientation"] == {"horizontal": "AUTO", "vertical": "NIV_2"}
    sent = await call(hass, aioclient_mock, "climate", "set_swing_mode", swing_mode="vertical")
    assert sent["swingOrientation"] == {"horizontal": "NIV_3", "vertical": "AUTO"}


async def test_vertical_only_stops_horizontal_swing(hass, aioclient_mock, entry):
    mock_api(aioclient_mock, "AUTO", "AUTO")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sent = await call(hass, aioclient_mock, "climate", "set_swing_mode", swing_mode="vertical")
    assert sent["swingOrientation"] == {"horizontal": "NIV_1", "vertical": "AUTO"}


@pytest.mark.parametrize("reply", [{"exc": aiohttp.ClientError()}, {"exc": TimeoutError()}, {"status": 503}])
async def test_outage_is_retried(hass, aioclient_mock, entry, reply):
    aioclient_mock.post(TOKEN_URL, **reply)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize("status", [400, 401])
async def test_rejected_credentials_ask_again(hass, aioclient_mock, entry, status):
    aioclient_mock.post(TOKEN_URL, status=status)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"password": "bad"})
    assert result["errors"] == {"base": "invalid_auth"}
    aioclient_mock.clear_requests()
    mock_api(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"password": "new"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data["password"] == "new"
    assert entry.state is ConfigEntryState.LOADED
