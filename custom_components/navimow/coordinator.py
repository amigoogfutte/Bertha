"""DataUpdateCoordinator for Segway Navimow integration."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.components import persistent_notification
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import NavimowApiClient, NavimowAuthError, NavimowError
from .const import (
    DOMAIN,
    ERROR_STATES,
    UPDATE_INTERVAL,
    ZONE_CONFIRM_TIMEOUT,
    ZONE_METHOD_ZONE_NAME,
)
from .zones import build_zone_params, zone_label, zone_names_from_options

_LOGGER = logging.getLogger(__name__)

type NavimowConfigEntry = ConfigEntry[NavimowDataUpdateCoordinator]

MQTT_ERROR_EVENTS = {"Error", "error", "isLifted", "stuck"}
MQTT_RECOVERY_EVENTS = {"errorRecovery", "clear"}
MQTT_STATE_KEYS = ("battery", "timestamp", "signal_strength")

STORE_VERSION = 1
MAX_ATTEMPTS = 10
MOWING_STATES = {"isRunning", "isMapping"}
# Seconds of mowing without a zone confirmation before the zone is
# considered ignored
IGNORED_AFTER = 45


class NavimowDataUpdateCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Polls vehicle status via REST and merges real-time MQTT updates."""

    config_entry: NavimowConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: NavimowConfigEntry,
        api: NavimowApiClient,
        devices: list[dict[str, Any]],
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.api = api
        self.devices = devices
        self.device_ids = [d["id"] for d in devices]
        # Data from the MQTT location channel, kept apart from the REST status
        # because each poll replaces the whole status
        self.locations: dict[str, dict[str, Any]] = {}
        # Bertha: zones seen per device, zone-start attempts and UI choices
        self.known_zones: dict[str, list[str]] = {}
        self.zone_attempts: list[dict[str, Any]] = []
        self.selected_zone: dict[str, str] = {}
        self.selected_method: dict[str, str] = {}
        self._store: Store[dict[str, Any]] = Store(
            hass, STORE_VERSION, f"{DOMAIN}_bertha_{entry.entry_id}"
        )

    # ----- Bertha: zones -------------------------------------------------

    @property
    def zone_names(self) -> dict[str, str]:
        """Zone names from the integration options, keyed by zone id."""
        return zone_names_from_options(self.config_entry.options)

    def zone_choices(self, device_id: str) -> list[str]:
        """Names (or "Zone <id>") of all named and seen zones."""
        names = self.zone_names
        ids = list(names)
        for zone_id in self.known_zones.get(device_id, []):
            if zone_id not in ids:
                ids.append(zone_id)
        return [zone_label(zone_id, names) for zone_id in ids]

    async def async_load_store(self) -> None:
        data = await self._store.async_load() or {}
        self.known_zones = {
            k: [str(z) for z in v] for k, v in data.get("known_zones", {}).items()
        }
        self.zone_attempts = data.get("zone_attempts", [])[-MAX_ATTEMPTS:]
        self.selected_zone = data.get("selected_zone", {})
        self.selected_method = data.get("selected_method", {})

    @callback
    def _async_save_store(self) -> None:
        self._store.async_delay_save(
            lambda: {
                "known_zones": self.known_zones,
                "zone_attempts": self.zone_attempts[-MAX_ATTEMPTS:],
                "selected_zone": self.selected_zone,
                "selected_method": self.selected_method,
            },
            5,
        )

    @callback
    def async_set_choice(self, kind: str, device_id: str, value: str) -> None:
        target = self.selected_zone if kind == "zone" else self.selected_method
        target[device_id] = value
        self._async_save_store()
        self.async_update_listeners()

    @callback
    def _async_note_zones(self, device_id: str, zones: Any) -> None:
        if zones is None:
            return
        if not isinstance(zones, list):
            zones = [zones]
        known = self.known_zones.setdefault(device_id, [])
        added = False
        for zone in zones:
            zone = str(zone)
            if zone and zone not in known:
                known.append(zone)
                added = True
        if added:
            known.sort(key=lambda z: (not z.isdigit(), int(z) if z.isdigit() else 0, z))
            self._async_save_store()

    async def async_try_zone_start(
        self,
        device_id: str,
        zones: list[tuple[str, str]],
        method: str = ZONE_METHOD_ZONE_NAME,
        safety: bool = True,
    ) -> None:
        """Try to start mowing only the given (id, name) zones."""
        params = build_zone_params(method, zones)
        attempt: dict[str, Any] = {
            "tid": time.strftime("%Y-%m-%d %H:%M:%S"),
            "metode": method,
            "zoner": [name for _, name in zones],
            "zone_id": [zone_id for zone_id, _ in zones],
            "sendt": params,
        }
        self.zone_attempts.append(attempt)
        self.zone_attempts = self.zone_attempts[-MAX_ATTEMPTS:]

        location = self.locations.setdefault(device_id, {})
        location.pop("target_zones", None)
        _LOGGER.warning("Bertha zone experiment: StartStop %s", params)
        try:
            result = await self.api.async_send_command(
                device_id, "action.devices.commands.StartStop", params
            )
        except NavimowError as err:
            attempt["skyens_svar"] = str(err)
            attempt["resultat"] = "Afvist af Navimow-skyen"
            self._async_finish_attempt(attempt)
            raise HomeAssistantError(f"Navimow afviste zone-kommandoen: {err}") from err

        attempt["skyens_svar"] = result
        attempt["resultat"] = "Venter på klipperen …"
        self._async_save_store()
        self.async_update_listeners()
        _LOGGER.warning("Bertha zone experiment: cloud answered %s", result)
        self.config_entry.async_create_background_task(
            self.hass,
            self._async_watch_zone_attempt(device_id, attempt, safety),
            "bertha_zone_watch",
        )

    async def _async_watch_zone_attempt(
        self, device_id: str, attempt: dict[str, Any], safety: bool
    ) -> None:
        wanted = {str(z) for z in attempt["zone_id"]}
        start = time.monotonic()
        mowing_since: float | None = None
        outcome: str | None = None
        while time.monotonic() - start < ZONE_CONFIRM_TIMEOUT:
            await asyncio.sleep(3)
            location = self.locations.get(device_id, {})
            state = (self.data or {}).get(device_id, {}).get("vehicleState")
            target = location.get("target_zones")
            if target:
                got = {str(z) for z in (target if isinstance(target, list) else [target])}
                attempt["klipperens_zoner"] = sorted(got)
                if got == wanted:
                    outcome = "VIRKEDE! Klipperen bekræftede de valgte zoner."
                elif got & wanted:
                    outcome = "Delvist: klipperen valgte nogle af zonerne."
                else:
                    outcome = "Klipperen valgte andre zoner end ønsket."
                break
            if state in MOWING_STATES:
                mowing_since = mowing_since or time.monotonic()
                current = location.get("zone")
                if current is not None and str(current) not in wanted:
                    outcome = "Ignoreret: klipperen kører i en anden zone."
                    break
                if time.monotonic() - mowing_since >= IGNORED_AFTER:
                    outcome = "Ignoreret: klipperen klipper uden zonevalg."
                    break
        if outcome is None:
            outcome = (
                "Klipperen startede ikke (vinterhi, offline, regn eller i dock-pause?)."
                if mowing_since is None
                else "Uafklaret: klipperen kører, men har ikke meldt zone."
            )
        if safety and outcome.startswith(("Ignoreret", "Klipperen valgte andre")):
            try:
                await self.api.async_send_command(
                    device_id, "action.devices.commands.Dock"
                )
                outcome += " Den er sendt hjem igen."
            except NavimowError as err:
                outcome += f" Kunne ikke sende den hjem: {err}"
        attempt["resultat"] = outcome
        self._async_finish_attempt(attempt)

    @callback
    def _async_finish_attempt(self, attempt: dict[str, Any]) -> None:
        self._async_save_store()
        self.async_update_listeners()
        persistent_notification.async_create(
            self.hass,
            (
                f"**Zoner:** {', '.join(attempt['zoner'])}\n\n"
                f"**Metode:** {attempt['metode']}\n\n"
                f"**Resultat:** {attempt['resultat']}\n\n"
                f"Sendt: `{attempt['sendt']}`\n\n"
                f"Skyens svar: `{attempt.get('skyens_svar')}`"
            ),
            title="Bertha – zone-forsøg",
            notification_id=f"bertha_zone_{attempt['tid']}",
        )

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        try:
            data = await self.api.async_get_vehicles_status(self.device_ids)
        except NavimowAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except NavimowError as err:
            raise UpdateFailed(f"Error communicating with Navimow: {err}") from err

        # Error details only arrive through MQTT events, and the REST status
        # does not include them: keep them while the mower is still in error.
        previous = self.data or {}
        for device_id, status in data.items():
            error_code = previous.get(device_id, {}).get("error_code")
            if (
                error_code
                and "error_code" not in status
                and status.get("vehicleState") in ERROR_STATES
            ):
                status["error_code"] = error_code
        return data

    @callback
    def async_handle_mqtt_message(self, topic: str, payload: Any) -> None:
        """Merge an MQTT update into the coordinator data."""
        # Topic format: /downlink/vehicle/{device_id}/realtimeDate/{channel}
        parts = topic.split("/")
        channel = parts[-1]
        topic_device_id = parts[3] if len(parts) > 3 else None

        if channel == "location":
            self._async_handle_location(topic_device_id, payload)
            return
        if not isinstance(payload, dict):
            return

        device_id = payload.get("device_id") or topic_device_id
        if not self.data or device_id not in self.data:
            _LOGGER.debug("MQTT update for unknown device '%s'", device_id)
            return

        status = dict(self.data[device_id])

        if channel == "state":
            if "state" in payload:
                status["vehicleState"] = payload["state"]
            for key in MQTT_STATE_KEYS:
                if key in payload:
                    status[key] = payload[key]

        elif channel == "event":
            event_type = payload.get("event", "")
            level = payload.get("level", "")
            _LOGGER.debug("Device '%s' event: type=%s level=%s", device_id, event_type, level)
            if level == "error" or event_type in MQTT_ERROR_EVENTS:
                status["error_code"] = event_type or level
                status["vehicleState"] = "Error"
            elif level == "info" and event_type in MQTT_RECOVERY_EVENTS:
                status["error_code"] = "none"
            else:
                return

        elif channel == "attributes":
            attributes = payload.get("attributes", payload)
            if not isinstance(attributes, dict):
                return
            status.update(attributes)

        else:
            return

        # Not async_set_updated_data: it reschedules the REST poll, which would
        # never run while pushes keep arriving (positions come every 2 seconds)
        self.data = {**self.data, device_id: status}
        self.async_update_listeners()

    @callback
    def _async_handle_location(self, device_id: str | None, payload: Any) -> None:
        """Decode the location channel: a JSON array of items keyed by type."""
        if device_id not in self.device_ids or not isinstance(payload, list):
            return
        previous = self.locations.get(device_id, {})
        location = dict(previous)
        for item in payload:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            if item_type == 1:
                # Pose: meters from the dock on the mower's map, heading in radians
                try:
                    location["x"] = float(item["postureX"])
                    location["y"] = float(item["postureY"])
                    location["theta"] = float(item.get("postureTheta", 0))
                except (KeyError, TypeError, ValueError):
                    continue
            elif item_type == 2:
                # Mowing progress (0-10000) and zone the mower is in
                if "currentMowProgress" in item:
                    location["progress"] = item["currentMowProgress"]
                if "currentMowBoundary" in item:
                    location["zone"] = item["currentMowBoundary"]
                    self._async_note_zones(device_id, item["currentMowBoundary"])
            elif item_type == 3:
                # Zones requested at mow start, absent when mowing everything
                location["target_zones"] = item.get("partitionIds")
                self._async_note_zones(device_id, item.get("partitionIds"))
            elif item_type == 4:
                location["task_delay"] = item.get("taskDelay")
        if location != previous:
            self.locations[device_id] = location
            self.async_update_listeners()
