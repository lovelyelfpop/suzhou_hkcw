"""The Suzhou HKCW water service integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import HKCWApiClient
from .const import CONF_OPENID
from .coordinator import HKCWDataUpdateCoordinator

type HKCWConfigEntry = ConfigEntry[HKCWDataUpdateCoordinator]
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: HKCWConfigEntry) -> bool:
    """Set up Suzhou HKCW from a config entry."""
    coordinator = HKCWDataUpdateCoordinator(
        hass=hass,
        entry=entry,
        client=HKCWApiClient(async_get_clientsession(hass), entry.data[CONF_OPENID]),
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HKCWConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_reload_entry(hass: HomeAssistant, entry: HKCWConfigEntry) -> None:
    """Reload a config entry."""
    await hass.config_entries.async_reload(entry.entry_id)
