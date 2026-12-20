"""Bertha: button that tries to mow the selected zone."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import NavimowAuthError
from .const import ZONE_METHOD_ZONE_NAME
from .coordinator import NavimowConfigEntry
from .entity import NavimowEntity
from .select import NO_ZONES
from .zones import resolve_zone


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NavimowConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(NavimowMowZoneButton(coordinator, d) for d in coordinator.devices)


class NavimowMowZoneButton(NavimowEntity, ButtonEntity):
    _attr_translation_key = "mow_zone"
    _attr_icon = "mdi:robot-mower"

    def __init__(self, coordinator, device) -> None:
        super().__init__(coordinator, device, "mow_zone")

    async def async_press(self) -> None:
        choices = self.coordinator.zone_choices(self._device_id)
        zone = self.coordinator.selected_zone.get(self._device_id)
        if zone not in choices:
            zone = choices[0] if choices else None
        if not zone or zone == NO_ZONES:
            raise HomeAssistantError(
                "Ingen zoner kendt endnu. Skriv zonerne i Berthas indstillinger, "
                "fx 1=Forhaven"
            )
        method = self.coordinator.selected_method.get(
            self._device_id, ZONE_METHOD_ZONE_NAME
        )
        try:
            await self.coordinator.async_try_zone_start(
                self._device_id, [resolve_zone(zone, self.coordinator.zone_names)], method
            )
        except NavimowAuthError as err:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(f"Navimow authentication failed: {err}") from err
