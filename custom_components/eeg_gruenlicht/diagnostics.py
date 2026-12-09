"""Diagnose-Datei zum Herunterladen (Settings → Devices & services → EEG GrünLicht).

Sie hilft, die Geräteerkennung zu verbessern. Das Mitglied lädt sie selbst
herunter und entscheidet, ob es sie weitergibt. Sie enthält keine
Gerätenamen, Seriennummern, Messwerte, Mitgliedsnummern, Zählpunkte oder
Zugangsdaten.
"""

from __future__ import annotations

import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import CONF_FORECAST, CONF_IMPORT_ENERGY, CONF_SURPLUS_THRESHOLD, DOMAIN, VERSION
from .grid import OPT_GRID, OPT_GRID_EXPORT, OPT_GRID_IMPORT, sensor_ids
from .live import OPT_LIVE, OPT_LIVE_KWP, OPT_LIVE_SENSOR
from .profile import (
    all_devices,
    device_entry_ids,
    OPT_BATTERY_KWH,
    OPT_HAS_EV,
    OPT_HEAT_PUMP_KW,
    OPT_MANUAL,
    OPT_MEINE_ANGABEN,
    OPT_PV_KWP,
    OPT_REPORT,
    OPT_WALLBOX_KW,
    _classify,
    detect_devices,
    unclassified_reason,
)

# Nur Geräte, die mit Energie zu tun haben könnten, kommen in die Liste der nicht erkannten.
_RE_ENERGY_HINT = re.compile(
    r"inverter|wechselrichter|batter|speicher|storage|wärmepumpe|heat ?pump|wallbox|charger|"
    r"ladestation|evse|meter|zähler|solar|\bpv\b|photovolt|daikin|vaillant|hoymiles|dtu|ebus|"
    r"klima|split|air ?condition|fronius|sma\b|kostal|huawei|goodwe|growatt|victron|e3dc|senec|sonnen",
    re.I,
)


def _result(reporter) -> dict[str, Any] | None:
    result = getattr(reporter, "result", None)
    return {"status": result.status, "reason": result.reason, "rejected": result.rejected, "at": result.at} if result else None


def _unit(hass: HomeAssistant, entity_id: str | None) -> str | None:
    state = hass.states.get(entity_id or "")
    return state.attributes.get("unit_of_measurement") if state else None


def _sharing(reporter) -> dict[str, Any]:
    data = reporter.data if reporter else {}
    return {
        **(_result(reporter) or {}),
        "accepted_total": int(data.get("accepted_total", 0)),
        "rejected_total": int(data.get("rejected_total", 0)),
        "rejected_by_reason": dict(data.get("rejected_by_reason") or {}),
    }


def _energy_entities(ent_reg: er.EntityRegistry, device_id: str) -> set[str]:
    classes = set()
    for ent in er.async_entries_for_device(ent_reg, device_id):
        device_class = ent.device_class or ent.original_device_class
        if ent.domain == "sensor" and device_class in ("power", "energy", "battery"):
            classes.add(device_class)
    return classes


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    options = dict(entry.options)
    coordinator = getattr(entry, "runtime_data", None)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    detected = detect_devices(hass, options.get(OPT_MANUAL))
    known_ids = {k for d in detected for k in d.keys}
    devices = [
        {
            "type": d.type,
            "manufacturer": d.manufacturer,
            "model": d.model,
            "integration": d.integration,
            "integrations": d.integrations,
            "assigned_manually": d.manual,
            "merged_entries": len(d.aliases),
            "merge_reasons": d.merge_reasons,
            "attributes": d.attributes,
        }
        for d in detected
    ]

    not_detected: list[dict[str, Any]] = []
    for device in all_devices(dev_reg):
        if device.id in known_ids or entry.entry_id in device_entry_ids(device):
            continue
        for entry_id in device_entry_ids(device):
            config = hass.config_entries.async_get_entry(entry_id)
            if config is None or config.domain == DOMAIN:
                continue
            classes = _energy_entities(ent_reg, device.id)
            text = " ".join(filter(None, [config.domain, device.manufacturer, device.model]))
            if not classes and not _RE_ENERGY_HINT.search(text):
                continue
            if device.disabled_by:
                reason = "disabled"
            elif _classify(config.domain, device) is not None:
                reason = "another_device_of_this_integration_counts"
            else:
                reason = unclassified_reason(config.domain, device)
            not_detected.append(
                {
                    "integration": config.domain,
                    "manufacturer": device.manufacturer,
                    "model": device.model,
                    "reason": reason,
                    "sensor_classes": sorted(classes),
                }
            )

    live = getattr(coordinator, "live", None)
    daily = getattr(coordinator, "daily", None)
    forecast = getattr(coordinator, "forecast", None)
    sensor_state = hass.states.get(options.get(OPT_LIVE_SENSOR) or "")
    return {
        "integration_version": VERSION,
        "home_assistant_version": HA_VERSION,
        "consents": {
            "import_energy": bool(options.get(CONF_IMPORT_ENERGY, True)),
            "forecast": bool(options.get(CONF_FORECAST, False)),
            "report_profile": bool(options.get(OPT_REPORT)),
            "meine_angaben": bool(options.get(OPT_MEINE_ANGABEN)),
            "live_generation": bool(options.get(OPT_LIVE)),
            "grid_sharing": bool(options.get(OPT_GRID)),
        },
        "settings": {
            "surplus_threshold_kw": options.get(CONF_SURPLUS_THRESHOLD),
            "values_entered": sorted(
                k for k in (OPT_PV_KWP, OPT_BATTERY_KWH, OPT_HEAT_PUMP_KW, OPT_WALLBOX_KW, OPT_HAS_EV, OPT_LIVE_KWP)
                if options.get(k)
            ),
            "manual_assignments": {t: len(ids) for t, ids in (options.get(OPT_MANUAL) or {}).items()},
            "live_sensor_unit": sensor_state.attributes.get("unit_of_measurement") if sensor_state else None,
            "grid_meter_units": {
                role: [_unit(hass, entity) for entity in sensor_ids(options.get(key))]
                for role, key in (("import", OPT_GRID_IMPORT), ("export", OPT_GRID_EXPORT))
                if sensor_ids(options.get(key))
            },
        },
        "detected_devices": devices,
        "not_detected_devices": not_detected,
        "results": {
            "household_profile": _result(getattr(coordinator, "reporter", None)),
            "meine_angaben": _result(getattr(coordinator, "meine_angaben", None)),
            "live_generation": _sharing(live),
            "grid_sharing": _sharing(getattr(coordinator, "grid", None)),
        },
        "received": {
            "daily_days": {scope: len((daily.data.get(scope) or {}).get("days") or []) for scope in daily.data} if daily else None,
            "forecast_available": forecast.valid() if forecast else None,
            "forecast_points": len(forecast.points()) if forecast else None,
            "eeg_history": _history(getattr(coordinator, "eeg_history", None)),
        },
    }


def _history(history) -> dict[str, Any] | None:
    """Stand des Verlaufs der EEG-Tageswerte, ohne Kennungen."""
    if history is None:
        return None
    data = history.data or {}
    return {
        "active": bool(data.get("eeg")),
        "covered_until": data.get("cursor"),
        "refreshed": data.get("refreshed"),
        "skipped_reason": data.get("skipped_reason"),
        "revision": data.get("revision"),
    }
