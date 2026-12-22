"""Serve the bundled Lovelace card once per HA process."""
from pathlib import Path
import hashlib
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
    # A content fingerprint changes the module URL whenever the bundled JS changes.
    card_path = Path(__file__).parent / "frontend" / "weather-intelligence-card.js"
    fingerprint = await hass.async_add_executor_job(lambda: hashlib.sha256(card_path.read_bytes()).hexdigest()[:12])
    add_extra_js_url(hass, f"{URL}?v={fingerprint}")
    hass.data[f"{DOMAIN}_frontend_registered"] = True
