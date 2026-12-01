"""Freigabe „Live-Netzbezug teilen“ (Ziel „EEG-Prognose“).

Je abgeschlossener Viertelstunde der Mittelwert des Netzbezugs und, wenn ein
Sensor dafür gewählt ist, der Netzeinspeisung, gemessen am Netzanschluss, in kW
mit drei Nachkommastellen, ab dem Zeitpunkt der Einwilligung. Grundlage sind
Leistungssensoren (W, kW, MW) oder Energiezähler (Wh, kWh, MWh) mit Statistik.
Puffer, Sendezeitpunkt und Umgang mit Antworten: siehe sharing.py.

Wie die Werte an die GrünLicht-API gehen (Pfad, Felder, Feld in der
Statusmeldung), legt deren Vertrag fest. Das steht nur in GridTransport.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant

from .api import GruenLichtClient
from .results import KIND_GRID
from .sharing import QuarterSharingReporter, parse_time, zulu

_LOGGER = logging.getLogger(__name__)

OPT_GRID = "grid_sharing"
OPT_GRID_IMPORT = "grid_import_sensor"
OPT_GRID_EXPORT = "grid_export_sensor"
OPT_GRID_CONSENT = "grid_consent"
OPT_GRID_CONSENT_AT = "grid_consent_at"


def grid_configured(options: dict[str, Any]) -> bool:
    return bool(options.get(OPT_GRID) and options.get(OPT_GRID_IMPORT) and options.get(OPT_GRID_CONSENT_AT))


class GridTransport:
    """Übertragung des Live-Netzbezugs an die GrünLicht-API.

    Der Vertrag der API steht noch aus. Bis er hier eingetragen ist, gilt
    `ready = False`: Das Plugin sendet nichts, beendet nichts und meldet die
    Freigabe nicht in der Statusmeldung. Nach dem Vertrag zu füllen sind nur
    `ready`, `status_field`, `put` und `delete`; die Antworten wertet
    `GruenLichtClient.put_quarter_values` wie bei der Live-Erzeugung aus.

    Ein Intervall kommt hier an als
    {"start": "…Z", "import_kw": 1.234} und, wenn ein Sensor für die
    Netzeinspeisung gewählt ist, zusätzlich "export_kw".
    """

    ready = False
    status_field: str | None = None

    async def put(self, client: GruenLichtClient, consent_at: str, intervals: list[dict[str, Any]]) -> dict[str, Any]:
        raise NotImplementedError("Vertrag der API für den Live-Netzbezug fehlt noch")

    async def delete(self, client: GruenLichtClient) -> None:
        raise NotImplementedError("Vertrag der API für den Live-Netzbezug fehlt noch")


TRANSPORT = GridTransport()


class GridReporter(QuarterSharingReporter):
    """Sendet die Viertelstunden-Mittelwerte am Netzanschluss bzw. beendet die Freigabe."""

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
        roles = {"import": options[OPT_GRID_IMPORT]}
        if options.get(OPT_GRID_EXPORT):
            roles["export"] = options[OPT_GRID_EXPORT]
        return roles

    def interval(self, quarter: datetime, values: dict[str, float]) -> dict[str, Any]:
        interval = {"start": zulu(quarter), "import_kw": values["import"]}
        if "export" in values:
            interval["export_kw"] = values["export"]
        return interval

    async def async_put(self, options: dict[str, Any], intervals: list[dict[str, Any]]) -> dict[str, Any]:
        return await self.transport.put(self.client, zulu(parse_time(self.consent_at(options))), intervals)

    async def async_delete(self) -> None:
        await self.transport.delete(self.client)


def _sensor(hass: HomeAssistant, statistic_id: Any) -> str | None:
    """Nur Sensoren dieses Home Assistant, keine externen Statistiken."""
    if isinstance(statistic_id, str) and statistic_id.startswith("sensor.") and hass.states.get(statistic_id):
        return statistic_id
    return None


async def async_suggest_grid_sensors(hass: HomeAssistant) -> tuple[str | None, str | None]:
    """Netzbezug und Netzeinspeisung aus der Konfiguration des Energie-Dashboards vorschlagen.

    Bevorzugt zwei Leistungssensoren (je Richtung), sonst die Energiezähler.
    Ein einzelner Leistungssensor mit Vorzeichen eignet sich nicht.
    """
    try:
        from homeassistant.components.energy.data import async_get_manager

        prefs = (await async_get_manager(hass)).data or {}
    except Exception:  # noqa: BLE001 - Energie-Dashboard nicht eingerichtet oder anders aufgebaut
        _LOGGER.debug("Energie-Dashboard nicht lesbar, kein Vorschlag für den Netzbezug")
        return None, None
    for source in prefs.get("energy_sources") or []:
        if source.get("type") != "grid":
            continue
        # Bis 2026.10 hängen Leistung und Zähler in Listen („power“, „flow_from“, „flow_to“);
        # ab 2026.11 ist jeder Netzanschluss eine eigene Quelle mit den Feldern direkt daran.
        configs = [p.get("power_config") or {} for p in source.get("power") or []]
        configs.append(source.get("power_config") or {})
        for config in configs:
            import_sensor = _sensor(hass, config.get("stat_rate_from"))
            if import_sensor:
                return import_sensor, _sensor(hass, config.get("stat_rate_to"))
        flow_from = [_sensor(hass, f.get("stat_energy_from")) for f in source.get("flow_from") or []]
        flow_from.append(_sensor(hass, source.get("stat_energy_from")))
        flow_to = [_sensor(hass, f.get("stat_energy_to")) for f in source.get("flow_to") or []]
        flow_to.append(_sensor(hass, source.get("stat_energy_to")))
        import_sensor = next((s for s in flow_from if s), None)
        if import_sensor:
            return import_sensor, next((s for s in flow_to if s), None)
    return None, None
