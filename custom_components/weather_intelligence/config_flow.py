import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from .const import DOMAIN, PARAMETERS

def schema(values):
    fields = {}
    def add(key, domain, multiple=True, required=False):
        marker = vol.Required if required else vol.Optional
        default = values.get(key, [] if multiple else "")
        kwargs = {"default": default} if multiple or default else {}
        fields[marker(key, **kwargs)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=domain, multiple=multiple))
    add("providers", "weather", required=True)
    for key in PARAMETERS:
        add(key, "sensor", required=key == "temperature")
    add("warnings", "binary_sensor")
    add("lightning", "sensor")
    add("radar", "image")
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
        return self.async_show_form(step_id="user", data_schema=schema(user_input or {}), errors=errors)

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
        return self.async_show_form(step_id="init", data_schema=schema(user_input or values), errors=errors)
