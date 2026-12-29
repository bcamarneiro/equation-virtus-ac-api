"""Equation Virtus AC integration for Home Assistant."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EquationAuthError, EquationConnectionError, EquationVirtusACApi
from .const import CONF_HOME_ID, CONF_NODE_ID, DOMAIN
from .coordinator import EquationVirtusACCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Equation Virtus AC from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    session = async_get_clientsession(hass)

    api = EquationVirtusACApi(
        session=session,
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
        home_id=entry.data[CONF_HOME_ID],
        node_id=entry.data[CONF_NODE_ID],
    )

    # Authenticate
    try:
        await api.login()
    except EquationAuthError as err:
        raise ConfigEntryAuthFailed("Equation API rejected the credentials") from err
    except EquationConnectionError as err:
        raise ConfigEntryNotReady(f"Cannot reach the Equation API: {err}") from err

    coordinator = EquationVirtusACCoordinator(hass, api, entry)
    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)

    return unload_ok
