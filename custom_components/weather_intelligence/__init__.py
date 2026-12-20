import logging
from homeassistant.const import Platform
from .coordinator import WeatherCoordinator
from .frontend import async_register_frontend

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.WEATHER]

async def async_setup_entry(hass, entry):
    logging.getLogger(__name__).debug("Weather Intelligence setup; module=%s", __file__)
    await async_register_frontend(hass)
    coordinator = WeatherCoordinator(hass, entry)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    coordinator.start_listeners()
    entry.async_on_unload(coordinator.stop_listeners)
    return True

async def _reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)

async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
