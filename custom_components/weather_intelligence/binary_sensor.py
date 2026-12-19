from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Warning(entry.runtime_data, entry.entry_id)])

class Warning(CoordinatorEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.SAFETY
    _attr_name = "Weather Intelligence Warning"

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_warning"

    @property
    def available(self):
        sources = self.coordinator.options.get("warnings", [])
        return super().available and any((state := self.hass.states.get(e)) is not None and state.state in ("on", "off") for e in sources)

    @property
    def is_on(self):
        return bool(self.coordinator.data["warnings"])

    @property
    def extra_state_attributes(self):
        rows = self.coordinator.data["warnings"]
        return {"warning_count": len(rows), "warnings": rows}
