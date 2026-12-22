import logging
from homeassistant.helpers.entity import EntityCategory
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import PARAMETERS

async def async_setup_entry(hass, entry, async_add_entities):
    c = entry.runtime_data
    entities = ([Reading(c, entry.entry_id, key) for key in PARAMETERS if c.options.get(key)]
                       + [Accuracy(c, entry.entry_id, source) for source in [*c.options["providers"], "ensemble_equal", "ensemble_weighted", "ensemble_corrected"]] + [Performance(c, entry.entry_id)] + ([AladinDiagnostic(c, entry.entry_id)] if c.options.get('radar') else []) + [Environmental(c, entry.entry_id, key) for key in ('radar', 'lightning', 'air_quality', 'modeled_uv') if c.options.get(key)])
    logging.getLogger(__name__).debug("Sensor setup: %s entities; diagnostics: %s", len(entities), [e.name for e in entities if isinstance(e, (Performance, Environmental))])
    async_add_entities(entities)

class Reading(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry_id, key):
        super().__init__(coordinator)
        self.key = key
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_name = f"Weather Intelligence {key.replace('_', ' ').title()}"
        self._attr_native_unit_of_measurement = PARAMETERS[key][1]
        if PARAMETERS[key][0]:
            self._attr_device_class = PARAMETERS[key][0]
        if key == "rain_total":
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        elif key != "wind_direction":
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        return (self.coordinator.data["readings"].get(self.key) or {}).get("value")

    @property
    def available(self):
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self):
        return self.coordinator.data["readings"].get(self.key) or {}

class Accuracy(CoordinatorEntity, SensorEntity):
    _attr_icon = "mdi:chart-line"
    def __init__(self, coordinator, entry_id, source):
        super().__init__(coordinator)
        self.source = source
        self._attr_unique_id = f"{entry_id}_accuracy_{source}"
        self._attr_name = f"Weather Intelligence {source} 24h Temperature MAE"
        self._attr_native_unit_of_measurement = "°C"

    @property
    def native_value(self):
        return self.extra_state_attributes.get("24", {}).get("mae")

    @property
    def extra_state_attributes(self):
        return {**self.coordinator.data["scores"].get(self.source, {}), "parameter_scores": self.coordinator.data.get("parameter_scores", {}).get(self.source, {}), "forecast_status": self.coordinator.data.get("provider_status", {}).get(self.source, {})}

class Performance(CoordinatorEntity, SensorEntity):
    _attr_icon = "mdi:speedometer"
    _attr_entity_registry_enabled_default = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = "ms"
    _attr_name = "Weather Intelligence Update Duration"

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_performance"

    @property
    def native_value(self):
        return self.extra_state_attributes.get("cycle_ms")

    @property
    def extra_state_attributes(self):
        return self.coordinator.data.get("performance", {})

class Environmental(CoordinatorEntity, SensorEntity):
    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        logging.getLogger(__name__).info("Registered environmental sensor: %s", self.entity_id)

    _attr_entity_registry_enabled_default = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry_id, key):
        super().__init__(coordinator)
        self.key = key
        self._attr_icon = {"radar": "mdi:radar", "lightning": "mdi:weather-lightning", "air_quality": "mdi:air-filter", "modeled_uv": "mdi:sun-wireless"}[key]
        self._attr_unique_id = f"{entry_id}_{key}_sources"
        self._attr_name = f"Weather Intelligence {key.replace('_', ' ').title()} Sources"

    @property
    def native_value(self):
        return len(self.extra_state_attributes.get("sources", {}))

    @property
    def extra_state_attributes(self):
        return {"sources": self.coordinator.data.get("environmental", {}).get(self.key, {})}


class AladinDiagnostic(CoordinatorEntity, SensorEntity):
    _attr_name = "Weather Intelligence ALADIN"
    _attr_icon = "mdi:weather-cloudy-clock"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_aladin"

    @property
    def native_value(self):
        return "ready" if self.coordinator.aladin and not self.coordinator.aladin_error else ("error" if self.coordinator.aladin_error else "waiting")

    @property
    def extra_state_attributes(self):
        from homeassistant.util import dt as dt_util
        data = self.coordinator.aladin or {}
        steps = [r for r in data.get("steps", []) if (dt_util.parse_datetime(r["time"]) or dt_util.utcnow()) > dt_util.utcnow()]
        return {"run": data.get("run"), "fetched": data.get("fetched"),
                "future_hours": len(steps), "next_hour": steps[0] if steps else None,
                "forecast": steps, "error": self.coordinator.aladin_error,
                "ensemble_enabled": False, "precipitation_window": "hour ending at valid time"}
