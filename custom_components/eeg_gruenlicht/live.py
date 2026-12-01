"""Freigabe „Live-Erzeugung teilen“ (Ziel „EEG-Prognose“).

Je abgeschlossener Viertelstunde sendet das Plugin den Mittelwert der
PV-Leistung aus den 5-Minuten-Statistiken von Home Assistant, in kW mit drei
Nachkommastellen, dazu die kWp der Anlage und den Zeitpunkt der Einwilligung.
Sonst nichts: kein Verbrauch, keine Werte vor der Einwilligung. Puffer,
Sendezeitpunkt und Umgang mit Antworten: siehe sharing.py.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .profile import INVERTER, OPT_MANUAL, detect_devices
from .results import KIND_LIVE
from .sharing import (
    LIVE_MINUTES,
    POWER_UNITS,
    QuarterSharingReporter,
    floor_quarter,
    parse_time,
    zulu,
)

OPT_LIVE = "live_generation"
OPT_LIVE_SENSOR = "live_power_sensor"
OPT_LIVE_KWP = "live_pv_kwp"
OPT_LIVE_CONSENT = "live_consent"
OPT_LIVE_CONSENT_AT = "live_consent_at"

__all__ = [
    "KWP_RANGE", "LIVE_MINUTES", "LIVE_PATH", "OPT_LIVE", "OPT_LIVE_CONSENT", "OPT_LIVE_CONSENT_AT",
    "OPT_LIVE_KWP", "OPT_LIVE_SENSOR", "POWER_UNITS", "LiveGenerationReporter", "floor_quarter",
    "live_configured", "suggest_power_sensor",
]

KWP_RANGE = (0.1, 100.0)
LIVE_PATH = "/home-assistant/live-generation"


def live_configured(options: dict[str, Any]) -> bool:
    return bool(
        options.get(OPT_LIVE) and options.get(OPT_LIVE_SENSOR)
        and options.get(OPT_LIVE_KWP) and options.get(OPT_LIVE_CONSENT_AT)
    )


class LiveGenerationReporter(QuarterSharingReporter):
    """Sendet die Viertelstunden-Mittelwerte der PV-Leistung bzw. beendet die Freigabe."""

    store_name = "live_generation"
    kind = KIND_LIVE
    label = "Live-Erzeugung"

    def configured(self, options: dict[str, Any]) -> bool:
        return live_configured(options)

    def consent_at(self, options: dict[str, Any]) -> str:
        return options[OPT_LIVE_CONSENT_AT]

    def roles(self, options: dict[str, Any]) -> dict[str, str]:
        return {"pv": options[OPT_LIVE_SENSOR]}

    def config_key(self, options: dict[str, Any]) -> str:
        return f"{options.get(OPT_LIVE_CONSENT_AT)}|{options.get(OPT_LIVE_SENSOR)}|{options.get(OPT_LIVE_KWP)}"

    def interval(self, quarter: datetime, values: dict[str, float]) -> dict[str, Any]:
        return {"start": zulu(quarter), "avgPowerKw": values["pv"]}

    async def async_put(self, options: dict[str, Any], intervals: list[dict[str, Any]]) -> dict[str, Any]:
        body = {
            "consentAt": zulu(parse_time(options[OPT_LIVE_CONSENT_AT])),
            "pvKwp": float(options[OPT_LIVE_KWP]),
            "intervals": intervals,
        }
        return await self.client.put_quarter_values(LIVE_PATH, body)

    async def async_delete(self) -> None:
        await self.client.delete_quarter_values(LIVE_PATH)


_RE_NOT_PV = re.compile(r"batter|grid|netz|load|verbrauch|consum|meter|zähler|house|haus|reactive|blind|apparent|schein", re.I)
_RE_PV = re.compile(r"\bpv\b|photovolta|solar|ac ?power|output|erzeug|wechselrichter|inverter|leistung|power", re.I)


def suggest_power_sensor(hass: HomeAssistant, options: dict[str, Any]) -> str | None:
    """Leistungssensor des erkannten Wechselrichters vorschlagen (W, kW oder MW)."""
    ent_reg = er.async_get(hass)
    candidates: list[tuple[int, str]] = []
    for device in detect_devices(hass, options.get(OPT_MANUAL)):
        if device.type != INVERTER:
            continue
        for device_id in device.keys:
            for ent in er.async_entries_for_device(ent_reg, device_id):
                if ent.domain != "sensor" or ent.disabled_by:
                    continue
                if (ent.device_class or ent.original_device_class) != "power":
                    continue
                name = f"{ent.entity_id} {ent.original_name or ''} {ent.name or ''}"
                if _RE_NOT_PV.search(name):
                    continue
                candidates.append((0 if _RE_PV.search(name) else 1, ent.entity_id))
    return min(candidates)[1] if candidates else None
