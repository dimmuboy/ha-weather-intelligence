import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from .const import DOMAIN, PARAMETERS

UNITS = {
    "temperature": ["°C", "°F", "K"],
    "dew_point": ["°C", "°F", "K"],
    "humidity": ["%"],
    "pressure": ["hPa", "mbar", "Pa"],
    "wind_speed": ["m/s", "km/h", "mph"],
    "gust_speed": ["m/s", "km/h", "mph"],
    "wind_direction": ["°"],
    "rain_total": ["mm", "in"],
    "rain_rate": ["mm/h", "in/h"],
    "illuminance": ["lx"],
    "uv_index": ["UV index"],
}

def schema(values, hass):
    from homeassistant.helpers import entity_registry as er
    registry = er.async_get(hass)
    own = {entry.entity_id for entry in registry.entities.values()
           if entry.platform == DOMAIN}

    def candidates(key, domain):
        result = []
        for state in hass.states.async_all(domain):
            eid = state.entity_id
            if eid in own:
                continue
            entry = registry.async_get(eid)
            platform = entry.platform if entry else ""
            cls = state.attributes.get("device_class")
            unit = state.attributes.get("unit_of_measurement")
            name = (eid + " " + str(state.attributes.get("friendly_name", ""))).lower()
            if key in PARAMETERS:
                expected = PARAMETERS[key][0]
                match = (expected is not None and cls == expected) or unit in UNITS.get(key, [])
                if key == "humidity":
                    match = cls == "humidity" or (unit == "%" and any(x in name for x in ("humidity", "vlhkost", "vlhkosť")))
                elif key == "dew_point":
                    match = match and any(x in name for x in ("dew_point", "dew point", "rosný bod", "rosny bod"))
                elif key == "temperature":
                    match = match and not any(x in name for x in ("dew_point", "dew point", "rosný bod", "rosny bod"))
                elif key == "gust_speed":
                    match = match and (any(x in name for x in ("gust", "náraz", "naraz")) or platform == "bthome")
                elif key == "wind_speed":
                    match = match and not any(x in name for x in ("gust", "náraz", "naraz"))
                elif key == "uv_index":
                    match = match or "uv_index" in name or "uv index" in name
                    match = match and not any(x in name for x in ("max_uv", "max uv", "maximum"))
                elif key == "wind_direction":
                    match = match or "wind_direction" in name or "wind direction" in name
                elif key == "rain_total":
                    match = match and not any(x in name for x in ("snow", "sneh"))
            elif key == "warnings":
                match = platform in ("meteoalarm", "shmu", "burze_dzis_net") or any(x in name for x in ("weather_warning", "weather warning", "meteoalarm", "ostrzezenie"))
            elif key == "lightning":
                match = platform == "blitzortung" or "lightning" in name
            elif key == "air_quality":
                match = platform in ("airvisual", "waqi") or cls == "aqi"
            elif key == "modeled_uv":
                match = platform == "openuv"
            elif key == "radar":
                match = "radar" in name
            else:
                match = True
            if match:
                result.append(eid)
        return sorted((set(result) | set(values.get(key, []))) - own)

    fields = {}
    def add(key, domain, multiple=True, required=False):
        marker = vol.Required if required else vol.Optional
        default = values.get(key, [] if multiple else "")
        kwargs = {"default": default} if multiple or default else {}
        ids = candidates(key, domain)
        config = {"filter": [{"domain": domain}], "multiple": multiple,
                  "exclude_entities": sorted(own)}
        if ids:
            config["include_entities"] = ids
        fields[marker(key, **kwargs)] = selector.EntitySelector(config)
    add("providers", "weather", required=True)
    for key in PARAMETERS:
        add(key, "sensor", required=key == "temperature")
    add("warnings", "binary_sensor")
    add("lightning", "sensor")
    add("radar", "image")
    add("air_quality", "sensor")
    add("modeled_uv", "sensor")
    fields[vol.Optional("shared_station_devices", default=values.get("shared_station_devices", []))] = selector.DeviceSelector({"multiple": True})
    fields[vol.Optional("uv_fallback", default=values.get("uv_fallback", []))] = selector.EntitySelector({"filter": [{"domain": "sensor"}], "multiple": True})
    fields[vol.Optional("shared_rain_counters", default=values.get("shared_rain_counters", []))] = selector.EntitySelector({"filter": [{"domain": "sensor"}], "multiple": True})
    fields[vol.Optional("frost_mode", default=values.get("frost_mode", "automatic"))] = selector.SelectSelector({"options": ["automatic", "heated", "disabled"], "translation_key": "frost_mode"})
    fields[vol.Optional("heater_entity", **({"default": values["heater_entity"]} if values.get("heater_entity") else {}))] = selector.EntitySelector({"filter": [{"domain": "switch"}, {"domain": "binary_sensor"}, {"domain": "input_boolean"}]})
    for key, default, low, high in [
        ("max_age_minutes", 60, 1, 1440),
        ("forecast_interval", 30, 5, 180),
        ("retention_days", 30, 7, 90),
    ]:
        fields[vol.Required(key, default=values.get(key, default))] = vol.All(
            vol.Coerce(int), vol.Range(min=low, max=high))
    return vol.Schema(fields)

class WeatherIntelligenceConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input.get("providers") and user_input.get("temperature"):
                return self.async_create_entry(title="Weather Intelligence", data=user_input)
            errors["base"] = "missing_sources"
        return self.async_show_form(step_id="user", data_schema=schema(user_input or {}, self.hass), errors=errors)

    @staticmethod
    def async_get_options_flow(config_entry):
        return WeatherIntelligenceOptionsFlow()

class WeatherIntelligenceOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input.get("providers") and user_input.get("temperature"):
                return self.async_create_entry(title="", data=user_input)
            errors["base"] = "missing_sources"
        values = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=schema(user_input or values, self.hass), errors=errors)
