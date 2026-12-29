"""Freigabe „Live-Netzbezug teilen“ (Ziel „EEG-Prognose“).

Je abgeschlossener Viertelstunde der Netzbezug und, wenn Home Assistant sie misst,
die Netzeinspeisung am Netzanschluss in kW (Energie der Viertelstunde in kWh mal 4,
drei Nachkommastellen), ab dem Zeitpunkt der Einwilligung. Bezug und Einspeisung
werden getrennt gemeldet, wie die Register des Stromzählers, nicht saldiert.
Grundlage sind nur die Netz-Zähler des Energie-Dashboards (fortlaufende Zähler in
Wh, kWh oder MWh); hat ein Netzanschluss mehrere Zähler je Richtung (etwa Hoch- und
Niedertarif), zählen sie zusammen.

Puffer, Sendezeitpunkt und Umgang mit Antworten: siehe sharing.py.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant

from .api import GruenLichtClient
from .results import KIND_GRID
from .sharing import ENERGY_UNITS, QuarterSharingReporter, parse_time, sensor_problem, zulu

_LOGGER = logging.getLogger(__name__)

OPT_GRID = "grid_sharing"
OPT_GRID_IMPORT = "grid_import_sensor"  # Liste der Zähler für den Netzbezug, beim Einwilligen festgehalten
OPT_GRID_EXPORT = "grid_export_sensor"  # Liste der Zähler für die Netzeinspeisung (darf leer sein)
OPT_GRID_CONSENT = "grid_consent"
OPT_GRID_CONSENT_AT = "grid_consent_at"

GRID_PATH = "/home-assistant/live-grid"


def sensor_ids(value: Any) -> list[str]:
    """Gespeicherte Zähler als Liste (Vorabversionen speicherten einen einzelnen Sensor)."""
    if isinstance(value, str):
        return [value] if value else []
    return [v for v in (value or []) if isinstance(v, str) and v]


def grid_configured(options: dict[str, Any]) -> bool:
    return bool(options.get(OPT_GRID) and sensor_ids(options.get(OPT_GRID_IMPORT)) and options.get(OPT_GRID_CONSENT_AT))


class GridTransport:
    """Übertragung an die GrünLicht-API: PUT bzw. DELETE /home-assistant/live-grid, Statusfeld „liveGrid“."""

    ready = True
    status_field: str | None = "liveGrid"

    async def put(self, client: GruenLichtClient, consent_at: str, intervals: list[dict[str, Any]]) -> dict[str, Any]:
        return await client.put_quarter_values(GRID_PATH, {"consentAt": consent_at, "intervals": intervals})

    async def delete(self, client: GruenLichtClient) -> None:
        await client.delete_quarter_values(GRID_PATH)


TRANSPORT = GridTransport()

# Absatz im ersten Schritt des Dialogs; nur solange die Übertragung möglich ist.
INIT_PARAGRAPH = {
    "de": "\n\n**Live-Netzbezug teilen** · EEG-Prognose: Je Viertelstunde, wie viel Strom Sie aus dem Netz bezogen "
          "und, wenn Home Assistant das misst, eingespeist haben, aus den Netz-Zählern Ihres Energie-Dashboards. "
          "Damit kann die EEG ihren aktuellen Verbrauch und Überschuss besser schätzen und vorhersagen, weil die "
          "Zählerwerte des Netzbetreibers erst nach Tagen eintreffen. Eigene Freigabe, unabhängig von der "
          "Live-Erzeugung.",
    "en": "\n\n**Share live grid import** · community forecast: Per quarter hour how much electricity you drew from "
          "and, if Home Assistant measures it, fed into the grid, from the grid meters of your energy dashboard. "
          "This lets the community estimate and forecast its current consumption and surplus better, because the "
          "grid operator's meter values only arrive days later. A separate consent, independent of live "
          "generation.",
}


def grid_available() -> bool:
    """Die Freigabe erscheint im Dialog nur, wenn die Übertragung eingebaut ist."""
    return bool(TRANSPORT.ready)


class GridReporter(QuarterSharingReporter):
    """Sendet Netzbezug und Netzeinspeisung je Viertelstunde bzw. beendet die Freigabe."""

    store_name = "grid_sharing"
    kind = KIND_GRID
    label = "Live-Netzbezug"
    transport: GridTransport = TRANSPORT

    def ready(self) -> bool:
        return bool(self.transport.ready)

    def configured(self, options: dict[str, Any]) -> bool:
        return grid_configured(options)

    def consent_at(self, options: dict[str, Any]) -> str:
        return options[OPT_GRID_CONSENT_AT]

    def roles(self, options: dict[str, Any]) -> dict[str, str]:
        roles = {"import": ",".join(sensor_ids(options.get(OPT_GRID_IMPORT)))}
        if exports := sensor_ids(options.get(OPT_GRID_EXPORT)):
            roles["export"] = ",".join(exports)
        return roles

    async def async_role_values(self, options: dict[str, Any], start: datetime,
                                end: datetime) -> dict[str, dict[datetime, float | None]]:
        """Je Richtung die Summe aller Zähler; eine Viertelstunde zählt erst, wenn jeder Zähler sie vollständig hat."""
        values: dict[str, dict[datetime, float | None]] = {}
        for role, key in (("import", OPT_GRID_IMPORT), ("export", OPT_GRID_EXPORT)):
            sensors = sensor_ids(options.get(key))
            if not sensors:
                continue
            per_sensor = [await self._async_role_means(entity, start, end) for entity in sensors]
            quarters = set().union(*per_sensor)
            values[role] = {
                q: (None if any(s.get(q) is None for s in per_sensor) else sum(s[q] for s in per_sensor))
                for q in quarters
            }
        return values

    def interval(self, quarter: datetime, values: dict[str, float]) -> dict[str, Any]:
        interval = {"start": zulu(quarter), "importKw": values["import"]}
        if "export" in values:
            interval["exportKw"] = values["export"]
        return interval

    async def async_put(self, options: dict[str, Any], intervals: list[dict[str, Any]]) -> dict[str, Any]:
        return await self.transport.put(self.client, zulu(parse_time(self.consent_at(options))), intervals)

    async def async_delete(self) -> None:
        await self.transport.delete(self.client)


def _meter(hass: HomeAssistant, statistic_id: Any) -> str | None:
    """Nur fortlaufende Energiezähler dieses Home Assistant, keine externen Statistiken."""
    if not isinstance(statistic_id, str) or not statistic_id.startswith("sensor."):
        return None
    state = hass.states.get(statistic_id)
    if state is None or state.attributes.get("unit_of_measurement") not in ENERGY_UNITS:
        return None
    if sensor_problem(hass, statistic_id, allow_energy=True):
        return None
    return statistic_id


async def async_grid_meters(hass: HomeAssistant) -> tuple[list[str], list[str]]:
    """Die Netz-Zähler des Energie-Dashboards: (Netzbezug, Netzeinspeisung).

    Bis Home Assistant 2026.10 stehen sie in den Listen „flow_from“ und „flow_to“
    einer Netzquelle, ab 2026.11 direkt an jeder Netzquelle (je Netzanschluss eine).
    """
    try:
        from homeassistant.components.energy.data import async_get_manager

        prefs = (await async_get_manager(hass)).data or {}
    except Exception:  # noqa: BLE001 - Energie-Dashboard nicht eingerichtet oder anders aufgebaut
        _LOGGER.debug("Energie-Dashboard nicht lesbar, keine Netz-Zähler")
        return [], []
    imports: list[str] = []
    exports: list[str] = []
    for source in prefs.get("energy_sources") or []:
        if source.get("type") != "grid":
            continue
        for flow in [*(source.get("flow_from") or []), source]:
            if (meter := _meter(hass, flow.get("stat_energy_from"))) and meter not in imports:
                imports.append(meter)
        for flow in [*(source.get("flow_to") or []), source]:
            if (meter := _meter(hass, flow.get("stat_energy_to"))) and meter not in exports:
                exports.append(meter)
    return imports, exports
