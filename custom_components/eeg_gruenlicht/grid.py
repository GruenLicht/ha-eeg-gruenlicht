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
OPT_GRID_SIGNED = "grid_signed"  # ein Leistungssensor: Bezug positiv, Einspeisung negativ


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

# Absatz im ersten Schritt des Dialogs; nur solange die Übertragung möglich ist.
INIT_PARAGRAPH = {
    "de": "\n\n**Live-Netzbezug teilen** · EEG-Prognose: Je Viertelstunde der Mittelwert deines Netzbezugs und, "
          "wenn vorhanden, deiner Netzeinspeisung, gemessen am Netzanschluss, damit die EEG den Verbrauch früher "
          "kennt und ihre Vorschau verbessern kann. Eigene Freigabe, unabhängig von der Live-Erzeugung.",
    "en": "\n\n**Share live grid import** · community forecast: Per quarter hour the average of your grid import "
          "and, if present, your grid export, measured at the grid connection, so the community knows consumption "
          "earlier and can improve its preview. A separate consent, independent of live generation.",
}


def grid_available() -> bool:
    """Die Freigabe erscheint im Dialog erst, wenn die EEG die Werte annimmt."""
    return bool(TRANSPORT.ready)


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
        if options.get(OPT_GRID_SIGNED):
            return {"import": options[OPT_GRID_IMPORT], "export": f"{options[OPT_GRID_IMPORT]} (negativ)"}
        roles = {"import": options[OPT_GRID_IMPORT]}
        if options.get(OPT_GRID_EXPORT):
            roles["export"] = options[OPT_GRID_EXPORT]
        return roles

    async def async_role_values(self, options: dict[str, Any], start: datetime,
                                end: datetime) -> dict[str, dict[datetime, float | None]]:
        if not options.get(OPT_GRID_SIGNED):
            return await super().async_role_values(options, start, end)
        # Ein Sensor für beide Richtungen: Bezug aus den positiven, Einspeisung aus den
        # negativen 5-Minuten-Mittelwerten, je Viertelstunde gemittelt.
        means = await self.async_quarter_means(options[OPT_GRID_IMPORT], start, end)

        def part(values: list[float], sign: int) -> float | None:
            return sum(max(0.0, sign * v) for v in values) / len(values) if len(values) >= 3 else None

        return {
            "import": {q: part(v, 1) for q, v in means.items()},
            "export": {q: part(v, -1) for q, v in means.items()},
        }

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


async def async_suggest_grid_sensors(hass: HomeAssistant) -> tuple[str | None, str | None, bool]:
    """Netzbezug und Netzeinspeisung aus der Konfiguration des Energie-Dashboards vorschlagen.

    Bevorzugt zwei Leistungssensoren (je Richtung), dann die Energiezähler, zuletzt
    einen Leistungssensor für beide Richtungen (Bezug positiv). Der dritte Wert sagt,
    ob es dieser eine Sensor mit Vorzeichen ist.
    """
    try:
        from homeassistant.components.energy.data import async_get_manager

        prefs = (await async_get_manager(hass)).data or {}
    except Exception:  # noqa: BLE001 - Energie-Dashboard nicht eingerichtet oder anders aufgebaut
        _LOGGER.debug("Energie-Dashboard nicht lesbar, kein Vorschlag für den Netzbezug")
        return None, None, False
    signed: str | None = None
    for source in prefs.get("energy_sources") or []:
        if source.get("type") != "grid":
            continue
        # Bis 2026.10 hängen Leistung und Zähler in Listen („power“, „flow_from“, „flow_to“);
        # ab 2026.11 ist jeder Netzanschluss eine eigene Quelle mit den Feldern direkt daran.
        configs = [p.get("power_config") or {"stat_rate": p.get("stat_rate")} for p in source.get("power") or []]
        configs.append(source.get("power_config") or {"stat_rate": source.get("stat_rate")})
        for config in configs:
            import_sensor = _sensor(hass, config.get("stat_rate_from"))
            if import_sensor:
                return import_sensor, _sensor(hass, config.get("stat_rate_to")), False
            signed = signed or _sensor(hass, config.get("stat_rate"))
        flow_from = [_sensor(hass, f.get("stat_energy_from")) for f in source.get("flow_from") or []]
        flow_from.append(_sensor(hass, source.get("stat_energy_from")))
        flow_to = [_sensor(hass, f.get("stat_energy_to")) for f in source.get("flow_to") or []]
        flow_to.append(_sensor(hass, source.get("stat_energy_to")))
        import_sensor = next((s for s in flow_from if s), None)
        if import_sensor:
            return import_sensor, next((s for s in flow_to if s), None), False
    if signed:
        return signed, None, True
    return None, None, False
