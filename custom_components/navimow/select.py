"""Bertha: choose a zone and a zone method for the zone experiment."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import ZONE_METHOD_ZONE_NAME, ZONE_METHODS
from .coordinator import NavimowConfigEntry
from .entity import NavimowEntity

NO_ZONES = "Ingen zoner endnu"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NavimowConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        entity
        for device in coordinator.devices
        for entity in (
            NavimowZoneSelect(coordinator, device),
            NavimowZoneMethodSelect(coordinator, device),
        )
    )


class NavimowZoneSelect(NavimowEntity, SelectEntity):
    _attr_translation_key = "zone"
    _attr_icon = "mdi:texture-box"

    def __init__(self, coordinator, device) -> None:
        super().__init__(coordinator, device, "zone_select")

    @property
    def available(self) -> bool:
        # Choosing a zone does not need the mower to be online
        return self.coordinator.last_update_success

    @property
    def options(self) -> list[str]:
        return self.coordinator.zone_choices(self._device_id) or [NO_ZONES]

    @property
    def current_option(self) -> str | None:
        current = self.coordinator.selected_zone.get(self._device_id)
        options = self.options
        if current in options:
            return current
        return options[0]

    async def async_select_option(self, option: str) -> None:
        self.coordinator.async_set_choice("zone", self._device_id, option)


class NavimowZoneMethodSelect(NavimowEntity, SelectEntity):
    _attr_translation_key = "zone_method"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:flask-outline"
    _attr_options = ZONE_METHODS

    def __init__(self, coordinator, device) -> None:
        super().__init__(coordinator, device, "zone_method")

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success

    @property
    def current_option(self) -> str:
        return self.coordinator.selected_method.get(
            self._device_id, ZONE_METHOD_ZONE_NAME
        )

    async def async_select_option(self, option: str) -> None:
        self.coordinator.async_set_choice("method", self._device_id, option)
