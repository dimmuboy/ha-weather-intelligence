"""Serve the bundled Lovelace card once per HA process."""
from pathlib import Path
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from .const import DOMAIN

URL = "/weather_intelligence/weather-intelligence-card.js"

async def async_register_frontend(hass):
    if hass.data.get(f"{DOMAIN}_frontend_registered"):
        return
    await hass.http.async_register_static_paths([
        StaticPathConfig("/weather_intelligence/icon.svg", str(Path(__file__).parent / "frontend" / "icon.svg"), False),
        StaticPathConfig(URL, str(Path(__file__).parent / "frontend" / "weather-intelligence-card.js"), False)
    ])
    add_extra_js_url(hass, URL)
    hass.data[f"{DOMAIN}_frontend_registered"] = True
