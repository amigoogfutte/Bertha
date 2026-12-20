"""Bertha: zone names and the zone-start experiment."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .const import (
    CONF_ZONE_NAMES,
    ZONE_METHOD_MULTIPLE_ZONES,
    ZONE_METHOD_PARTITION_IDS,
    ZONE_METHOD_ZONE_ID,
    ZONE_METHOD_ZONE_NAME,
)


def parse_zone_names(text: str | None) -> dict[str, str]:
    """Parse "1=Forhaven" lines (or commas) into {zone id: name}."""
    names: dict[str, str] = {}
    if not text:
        return names
    for part in text.replace(",", "\n").replace(";", "\n").splitlines():
        if "=" not in part:
            continue
        zone_id, name = part.split("=", 1)
        zone_id, name = zone_id.strip(), name.strip()
        if zone_id and name:
            names[zone_id] = name
    return names


def zone_names_from_options(options: Mapping[str, Any]) -> dict[str, str]:
    return parse_zone_names(options.get(CONF_ZONE_NAMES))


def zone_label(zone_id: Any, names: Mapping[str, str]) -> str:
    """Return the name of a zone, or "Zone <id>" when it has none."""
    zone_id = str(zone_id)
    return names.get(zone_id, f"Zone {zone_id}")


def resolve_zone(value: Any, names: Mapping[str, str]) -> tuple[str, str]:
    """Turn a name, "Zone 3" or "3" into (zone id, name)."""
    text = str(value).strip()
    for zone_id, name in names.items():
        if text.casefold() == name.casefold():
            return zone_id, name
    if text.casefold().startswith("zone "):
        text = text[5:].strip()
    return text, names.get(text, text)


def _as_number(zone_id: str) -> int | str:
    try:
        return int(zone_id)
    except ValueError:
        return zone_id


def build_zone_params(
    method: str, zones: list[tuple[str, str]]
) -> dict[str, Any]:
    """Build StartStop params asking for the given (id, name) zones."""
    params: dict[str, Any] = {"on": True, "start": True}
    ids = [zone_id for zone_id, _ in zones]
    if method == ZONE_METHOD_ZONE_NAME:
        params["zone"] = zones[0][1]
        if len(zones) > 1:
            params["multipleZones"] = [name for _, name in zones]
    elif method == ZONE_METHOD_ZONE_ID:
        params["zone"] = ids[0]
        if len(zones) > 1:
            params["multipleZones"] = ids
    elif method == ZONE_METHOD_MULTIPLE_ZONES:
        params["multipleZones"] = ids
    elif method == ZONE_METHOD_PARTITION_IDS:
        params = {"on": True, "partitionIds": [_as_number(i) for i in ids]}
    else:
        raise ValueError(f"Unknown zone method {method}")
    return params
