"""Tests for Bertha's zone names and zone-start experiment."""
from __future__ import annotations

from unittest.mock import patch

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.navimow import coordinator as coord_module
from custom_components.navimow.const import CONF_ACCESS_TOKEN, CONF_REFRESH_TOKEN, DOMAIN
from custom_components.navimow.zones import (
    build_zone_params,
    parse_zone_names,
    resolve_zone,
    zone_label,
)

from .conftest import COMMAND_URL, DEVICE, DEVICES_URL, STATUS, STATUS_URL, ok

MOWER = "lawn_mower.my_mower"
LOCATION_TOPIC = "/downlink/vehicle/dev1/realtimeDate/location"


def test_zone_names() -> None:
    names = parse_zone_names("1=Forhaven\n 2 = Baghaven ,x\n=y")
    assert names == {"1": "Forhaven", "2": "Baghaven"}
    assert zone_label(1, names) == "Forhaven"
    assert zone_label(7, names) == "Zone 7"
    assert resolve_zone("baghaven", names) == ("2", "Baghaven")
    assert resolve_zone("Zone 7", names) == ("7", "7")
    assert resolve_zone("1", names) == ("1", "Forhaven")


def test_build_params() -> None:
    zones = [("1", "Forhaven"), ("2", "Baghaven")]
    assert build_zone_params("zone_name", zones[:1]) == {
        "on": True,
        "start": True,
        "zone": "Forhaven",
    }
    assert build_zone_params("zone_id", zones)["multipleZones"] == ["1", "2"]
    assert build_zone_params("partition_ids", zones) == {
        "on": True,
        "partitionIds": [1, 2],
    }


async def _setup(hass: HomeAssistant, aioclient_mock, status: dict) -> MockConfigEntry:
    aioclient_mock.get(DEVICES_URL, json=ok({"devices": [DEVICE]}))
    aioclient_mock.post(STATUS_URL, json=ok({"devices": [status]}))
    aioclient_mock.post(COMMAND_URL, json=ok({"commands": [{"status": "SUCCESS"}]}))
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_ACCESS_TOKEN: "a", CONF_REFRESH_TOKEN: "r", "expires_at": 9e12},
        options={"zone_names": "1=Forhaven\n2=Baghaven"},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _commands(aioclient_mock) -> list[dict]:
    return [
        call[2]["commands"][0]["execution"]
        for call in aioclient_mock.mock_calls
        if str(call[1]) == COMMAND_URL
    ]


async def test_select_and_service(hass: HomeAssistant, aioclient_mock, mock_mqtt) -> None:
    entry = await _setup(hass, aioclient_mock, STATUS)
    select = hass.states.get("select.my_mower_zone")
    assert select.attributes["options"] == ["Forhaven", "Baghaven"]

    # Zones the mower reports are added to the choices
    entry.runtime_data.async_handle_mqtt_message(
        LOCATION_TOPIC, [{"type": 2, "currentMowBoundary": 5}]
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.known_zones["dev1"] == ["5"]
    assert hass.states.get("sensor.my_mower_mowing_zone").state == "Zone 5"

    with patch.object(coord_module, "ZONE_CONFIRM_TIMEOUT", 0):
        await hass.services.async_call(
            DOMAIN,
            "mow_zones",
            {"entity_id": MOWER, "zones": ["baghaven"], "method": "zone_name"},
            blocking=True,
        )
        await hass.async_block_till_done()
    assert _commands(aioclient_mock)[-1] == {
        "command": "action.devices.commands.StartStop",
        "params": {"on": True, "start": True, "zone": "Baghaven"},
    }
    attempt = entry.runtime_data.zone_attempts[-1]
    assert attempt["resultat"].startswith("Klipperen startede ikke")


async def _run_watch(hass, entry, attempt, on_tick) -> None:
    coordinator = entry.runtime_data

    async def fake_sleep(_):
        on_tick()

    clock = iter(range(0, 10000, 3))
    with (
        patch.object(coord_module.asyncio, "sleep", fake_sleep),
        patch.object(coord_module.time, "monotonic", lambda: next(clock)),
    ):
        await coordinator._async_watch_zone_attempt("dev1", attempt, True)


async def test_zone_confirmed(hass: HomeAssistant, aioclient_mock, mock_mqtt) -> None:
    entry = await _setup(hass, aioclient_mock, STATUS)
    attempt = {"tid": "t", "metode": "zone_name", "zoner": ["Forhaven"], "zone_id": ["1"], "sendt": {}}

    def tick():
        entry.runtime_data.async_handle_mqtt_message(
            LOCATION_TOPIC, [{"type": 3, "partitionIds": [1]}]
        )

    await _run_watch(hass, entry, attempt, tick)
    assert attempt["resultat"].startswith("VIRKEDE")
    assert not any(c["command"].endswith("Dock") for c in _commands(aioclient_mock))


async def test_zone_ignored_sends_home(hass: HomeAssistant, aioclient_mock, mock_mqtt) -> None:
    entry = await _setup(hass, aioclient_mock, {**STATUS, "vehicleState": "isRunning"})
    attempt = {"tid": "t", "metode": "zone_name", "zoner": ["Forhaven"], "zone_id": ["1"], "sendt": {}}
    await _run_watch(hass, entry, attempt, lambda: None)
    assert attempt["resultat"].startswith("Ignoreret")
    assert "sendt hjem" in attempt["resultat"]
    assert _commands(aioclient_mock)[-1]["command"] == "action.devices.commands.Dock"
