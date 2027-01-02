"""Native weather entity with a conservative multi-provider hourly forecast."""
from datetime import datetime, time, timedelta, timezone
from collections import Counter
from .engine import HOUR, blend_values
from homeassistant.components.weather import WeatherEntity, WeatherEntityFeature
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.const import UnitOfTemperature, UnitOfPressure, UnitOfSpeed, UnitOfPrecipitationDepth
from homeassistant.util import dt as dt_util

CONDITIONS = {"clear-night", "cloudy", "exceptional", "fog", "hail", "lightning", "lightning-rainy", "partlycloudy", "pouring", "rainy", "snowy", "snowy-rainy", "sunny", "windy", "windy-variant"}

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([IntelligenceWeather(entry.runtime_data, entry.entry_id)])

class IntelligenceWeather(CoordinatorEntity, WeatherEntity):
    _attr_name = "Weather Intelligence"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_wind_speed_unit = UnitOfSpeed.METERS_PER_SECOND
    _attr_native_precipitation_unit = UnitOfPrecipitationDepth.MILLIMETERS
    _attr_supported_features = WeatherEntityFeature.FORECAST_HOURLY | WeatherEntityFeature.FORECAST_DAILY

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_weather"

    def reading(self, key):
        return (self.coordinator.data.get("readings", {}).get(key) or {}).get("value")

    @property
    def native_temperature(self):
        return self.reading("temperature")

    @property
    def humidity(self):
        return self.reading("humidity")

    @property
    def native_pressure(self):
        return self.reading("pressure")

    @property
    def native_wind_speed(self):
        return self.reading("wind_speed")

    @property
    def native_wind_gust_speed(self):
        return self.reading("gust_speed")

    @property
    def wind_bearing(self):
        return self.reading("wind_direction")

    @property
    def condition(self):
        states = [self.hass.states.get(e) for e in self.coordinator.options["providers"]]
        valid = [s.state for s in states if s and s.state in CONDITIONS]
        return Counter(valid).most_common(1)[0][0] if valid else None

    def _model_precipitation(self, now):
        groups = {}
        max_age = max(3600, self.coordinator.options["forecast_interval"]*120)
        kinds = {"rainy":"rain", "pouring":"rain", "lightning-rainy":"rain", "snowy":"snow", "snowy-rainy":"mixed", "hail":"hail"}
        for source, rows in self.coordinator.latest_forecasts.items():
            for row in rows:
                if now < row["valid"] <= now+21600 and 0 <= now-row["issued"] <= max_age:
                    groups.setdefault(row["valid"], {})[source] = row.get("condition")
        events = []
        previous = None
        for valid, sources in sorted(groups.items()):
            votes = Counter(kinds.get(c) for c in sources.values() if c in CONDITIONS)
            count = sum(votes.values())
            kind, support = votes.most_common(1)[0] if votes else (None, 0)
            if kind and support >= 2 and support > count/2:
                if kind != previous:
                    events.append({"type":kind, "valid":valid, "support":support, "providers":count, "resolution_minutes":60})
                previous = kind
            else:
                previous = None
        return events[:3]

    @property
    def extra_state_attributes(self):
        radar = self.coordinator.raw_radar or {}
        stamp = dt_util.parse_datetime(radar.get("timestamp", ""))
        nowcast = radar.get("nowcast") if stamp and 0 <= (dt_util.utcnow()-stamp).total_seconds() <= 1200 else None
        return {"model_precipitation": self._model_precipitation(dt_util.utcnow().timestamp()),
                "next_hour_blend": self.coordinator.ensemble_diagnostics,
                "rain_hour_status": self.coordinator.archive.get("rain_hour_status"),
                "ensemble_scores": {k:v for k,v in self.coordinator.parameter_scores.items() if k.startswith("ensemble_")},
                "hybrid_nowcast": radar.get("hybrid") if nowcast else None,
                "radar_nowcast": {**nowcast, "timestamp": radar["timestamp"]} if nowcast else None}

    def _blend(self):
        now = dt_util.utcnow().timestamp()
        max_age = max(3600, self.coordinator.options["forecast_interval"] * 120)
        groups = {}
        for source, rows in self.coordinator.latest_forecasts.items():
            for row in rows:
                if row["valid"] <= now or not 0 <= now - row["issued"] <= max_age:
                    continue
                groups.setdefault(row["valid"], {})[source] = row
        result = []
        diagnostics = {}
        for valid, sources in sorted(groups.items()):
            item = {"datetime": datetime.fromtimestamp(valid, timezone.utc).isoformat()}
            for key, output in (("temperature", "native_temperature"), ("humidity", "humidity"), ("wind_speed", "native_wind_speed"), ("gust_speed", "native_wind_gust_speed")):
                values = {}
                for source, row in sources.items():
                    if key not in row:
                        continue
                    lead = (valid - row["issued"]) / 3600
                    horizon = str(min((1,6,12,24,48), key=lambda h: abs(h-lead)))
                    score = self.coordinator.parameter_scores.get(source, {}).get(key, {}).get(horizon, {})
                    values[source] = (row[key], score)
                if values:
                    item[output], details = blend_values(values, key)
                    if not result:
                        diagnostics[key] = details
            conditions = [r.get("condition") for r in sources.values() if r.get("condition") in CONDITIONS]
            if conditions:
                item["condition"] = Counter(conditions).most_common(1)[0][0]
            result.append(item)
        # Publish the same values that were archived at forecast issuance.
        by_time = {datetime.fromisoformat(item["datetime"]).timestamp(): item for item in result}
        for row in self.coordinator.ensemble_rows:
            valid = row["valid"]
            if row["source"] != "ensemble_adaptive" or valid <= now or not 0 <= now - row["issued"] <= max_age:
                continue
            item = by_time.setdefault(valid, {"datetime": datetime.fromtimestamp(valid, timezone.utc).isoformat()})
            for key, field in (("temperature", "native_temperature"), ("humidity", "humidity"),
                               ("wind_speed", "native_wind_speed"), ("gust_speed", "native_wind_gust_speed"),
                               ("precipitation_normalized", "native_precipitation")):
                if key in row:
                    item[field] = row[key]
        result = [by_time[valid] for valid in sorted(by_time)]
        return result, diagnostics

    async def async_forecast_hourly(self):
        return self._blend()[0]

    async def async_forecast_daily(self):
        groups = {}
        rain_by_day = {}
        for row in await self.async_forecast_hourly():
            end = datetime.fromisoformat(row["datetime"])
            if any(key not in ("datetime", "native_precipitation") for key in row):
                groups.setdefault(dt_util.as_local(end).date(), []).append(row)
            if "native_precipitation" in row:
                start = end - timedelta(seconds=HOUR)
                rain_by_day.setdefault(dt_util.as_local(start).date(), {})[start] = row["native_precipitation"]
        result = []
        zone = dt_util.get_default_time_zone()
        for day, rows in sorted(groups.items()):
            # Never present a partial day as a complete daily forecast.
            if len(rows) < 23:
                continue
            temps = [r["native_temperature"] for r in rows if "native_temperature" in r]
            if len(temps) != len(rows):
                continue
            item = {"datetime": rows[0]["datetime"], "native_temperature": max(temps),
                    "native_templow": min(temps)}
            conditions = [r["condition"] for r in rows if r.get("condition") not in (None, "clear-night")]
            if conditions:
                item["condition"] = Counter(conditions).most_common(1)[0][0]
            start = datetime.combine(day, time.min, tzinfo=zone).astimezone(timezone.utc)
            end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(timezone.utc)
            amounts = rain_by_day.get(day, {})
            hours = (end - start) // timedelta(seconds=HOUR)
            expected = {start + timedelta(hours=hour) for hour in range(hours)}
            if amounts.keys() == expected:
                item["native_precipitation"] = round(sum(amounts.values()), 2)
            for key, reducer in (("native_wind_gust_speed", max),
                                 ("native_wind_speed", max), ("humidity", lambda v: sum(v)/len(v))):
                values = [r[key] for r in rows if key in r]
                if len(values) == len(rows):
                    item[key] = round(reducer(values), 2)
            result.append(item)
        return result

    def _handle_coordinator_update(self):
        super()._handle_coordinator_update()
        signature = tuple(sorted(self.coordinator.last_fetch.items()))
        if signature != getattr(self, "_forecast_signature", None):
            self._forecast_signature = signature
            self.hass.async_create_task(self.async_update_listeners({"hourly", "daily"}))
