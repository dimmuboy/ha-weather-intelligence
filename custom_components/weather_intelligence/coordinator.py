import logging
from datetime import timedelta
from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from .const import DOMAIN, PARAMETERS
from .engine import normalize, freshest, merge_warnings, temperature_scores

_LOGGER = logging.getLogger(__name__)

class WeatherCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        self.options = {**entry.data, **entry.options}
        super().__init__(hass, _LOGGER, name=DOMAIN,
                         update_interval=timedelta(minutes=1))
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.archive = {"forecasts": [], "observations": {}}
        self.last_fetch = 0
        self._unsub = None

    async def async_load(self):
        saved = await self.store.async_load()
        if saved:
            self.archive = saved

    def readings(self, now):
        result = {}
        for key, (_, unit) in PARAMETERS.items():
            items = []
            for entity_id in self.options.get(key, []):
                state = self.hass.states.get(entity_id)
                if state is None:
                    continue
                value = normalize(state.state, state.attributes.get("unit_of_measurement"), unit)
                if value is not None and ((key == "humidity" and not 0 <= value <= 100)
                    or (key in ("wind_speed", "gust_speed", "rain_total", "rain_rate", "illuminance", "uv_index") and value < 0)
                    or (key in ("temperature", "dew_point") and not -90 <= value <= 70)):
                    value = None
                items.append({"entity_id": entity_id, "value": value,
                              "reported": state.last_reported.timestamp()})
            result[key] = freshest(items, now, self.options["max_age_minutes"] * 60)
        return result

    def warnings(self, now):
        items = []
        for entity_id in self.options.get("warnings", []):
            state = self.hass.states.get(entity_id)
            if state is None or state.state != "on":
                continue
            attrs = dict(state.attributes)
            rows = attrs.get("warnings") or [attrs]
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = {k: row.get(k) for k in ("event", "severity", "headline", "description", "onset", "expires", "awareness_type", "awareness_level")}
                item["area"] = ", ".join(sorted(row.get("areas") or [])) if isinstance(row.get("areas"), list) else str(row.get("area") or "")
                item["sources"] = [entity_id]
                items.append(item)
        return merge_warnings(items, now)

    @callback
    def start_listeners(self):
        ids = list({e for k in (*PARAMETERS, "warnings", "lightning", "radar") for e in self.options.get(k, [])})
        if ids:
            self._unsub = async_track_state_change_event(self.hass, ids, self._changed)

    @callback
    def _changed(self, event):
        if self.data is None:
            return
        now = dt_util.utcnow().timestamp()
        self.async_set_updated_data({**self.data, "readings": self.readings(now), "warnings": self.warnings(now)})

    @callback
    def stop_listeners(self):
        if self._unsub:
            self._unsub()
            self._unsub = None

    async def _async_update_data(self):
        now = dt_util.utcnow().timestamp()
        readings = self.readings(now)
        bucket = str(int(now // 3600) * 3600)
        if readings["temperature"]:
            # One observation close to the start of each hour; do not overwrite.
            if now % 3600 < 300:
                self.archive["observations"].setdefault(bucket, readings["temperature"]["value"])
        if now - self.last_fetch >= self.options["forecast_interval"] * 60:
            for entity_id in self.options["providers"]:
                try:
                    response = await self.hass.services.async_call(
                        "weather", "get_forecasts", {"type": "hourly", "entity_id": entity_id},
                        blocking=True, return_response=True)
                    state = self.hass.states.get(entity_id)
                    unit = state.attributes.get("temperature_unit") if state else None
                    for row in response.get(entity_id, {}).get("forecast", []):
                        valid = dt_util.parse_datetime(row.get("datetime", ""))
                        temp = normalize(row.get("temperature"), unit, "°C")
                        if valid and temp is not None and 0 < valid.timestamp()-now <= 48*3600:
                            self.archive["forecasts"].append({"source": entity_id, "issued": now,
                               "valid": valid.timestamp(), "temperature": temp})
                except Exception:
                    _LOGGER.warning("Unable to retrieve forecast for %s", entity_id, exc_info=True)
            self.last_fetch = now
        cutoff = now - self.options["retention_days"] * 86400
        self.archive["forecasts"] = [r for r in self.archive["forecasts"] if r["issued"] >= cutoff]
        self.archive["observations"] = {k:v for k,v in self.archive["observations"].items() if int(k)>=cutoff}
        self.store.async_delay_save(lambda: self.archive, 10)
        return {"readings": readings, "warnings": self.warnings(now),
                "scores": temperature_scores(self.archive["forecasts"], self.archive["observations"])}
