"""Gemeinsame Grundlage der Live-Freigaben (Live-Erzeugung, Live-Netzbezug).

Je abgeschlossener Viertelstunde bildet das Plugin aus den 5-Minuten-Statistiken
von Home Assistant den Mittelwert der Leistung in kW (drei Nachkommastellen) und
sendet ihn ab dem Zeitpunkt der Einwilligung. Leistungssensoren (W, kW, MW)
liefern Mittelwerte, Energiezähler (Wh, kWh, MWh) die Energie je 5 Minuten; aus
ihr ergibt sich der Mittelwert der Viertelstunde.

Als Puffer dient die Statistik von Home Assistant selbst: Das Plugin merkt sich,
bis wohin es gesendet hat, und holt nach einem Ausfall bis zu 24 Stunden nach.
Abgelehnte Viertelstunden sendet es nicht erneut, zählt sie aber. Was genau
übertragen wird, legt die jeweilige Unterklasse fest.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import (
    GruenLichtAuthError,
    GruenLichtClient,
    GruenLichtConflict,
    GruenLichtError,
    GruenLichtRejected,
    GruenLichtTooLarge,
)
from .const import DOMAIN
from .results import (
    LIVE_ACTIVE,
    LIVE_BUFFERING,
    LIVE_OTHER_SESSION,
    REJECTED,
    WITHDRAWN,
    ReportResult,
    notify,
    signature,
)

_LOGGER = logging.getLogger(__name__)

QUARTER = timedelta(minutes=15)
BUFFER = timedelta(hours=24)
MAX_INTERVALS = 96
# Fehlen einer Viertelstunde nach einer Stunde noch 5-Minuten-Werte, kommen sie nicht mehr.
GIVE_UP_AFTER = timedelta(hours=1)
# Senden drei Minuten nach jeder Viertelstunde, wenn die 5-Minuten-Statistik fertig ist.
LIVE_MINUTES = [3, 18, 33, 48]

POWER_TO_KW = {"W": 0.001, "kW": 1.0, "MW": 1000.0}
ENERGY_TO_KWH = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}
POWER_UNITS = tuple(POWER_TO_KW)
ENERGY_UNITS = tuple(ENERGY_TO_KWH)


def floor_quarter(moment: datetime) -> datetime:
    moment = dt_util.as_utc(moment)
    return moment.replace(minute=moment.minute - moment.minute % 15, second=0, microsecond=0)


def ceil_quarter(moment: datetime) -> datetime:
    floor = floor_quarter(moment)
    return floor if floor == dt_util.as_utc(moment) else floor + QUARTER


def zulu(moment: datetime) -> str:
    return dt_util.as_utc(moment).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: Any) -> datetime | None:
    parsed = dt_util.parse_datetime(value) if isinstance(value, str) else None
    return dt_util.as_utc(parsed) if parsed else None


def sensor_problem(hass: HomeAssistant, entity_id: str | None, allow_energy: bool) -> str | None:
    """Fehlerschlüssel für den Dialog, wenn der Sensor keine nutzbare Statistik hat."""
    state = hass.states.get(entity_id or "")
    unit = state.attributes.get("unit_of_measurement") if state else None
    state_class = state.attributes.get("state_class") if state else None
    if unit in POWER_UNITS:
        # Ohne state_class führt Home Assistant keine 5-Minuten-Statistik.
        return None if state_class == "measurement" else "no_statistics"
    if allow_energy and unit in ENERGY_UNITS:
        return None if state_class in ("total_increasing", "total") else "no_statistics"
    return "not_energy_sensor" if allow_energy else "not_power_sensor"


class QuarterSharingReporter:
    """Sendet Viertelstunden-Mittelwerte bzw. beendet eine Live-Freigabe."""

    store_name = ""
    kind = ""
    label = ""

    def __init__(self, hass: HomeAssistant, client: GruenLichtClient, entry: ConfigEntry) -> None:
        self.hass = hass
        self.client = client
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.{self.store_name}")
        self.data: dict[str, Any] = {}
        self.result: ReportResult | None = None

    # --- von der Unterklasse festgelegt ----------------------------------------

    def ready(self) -> bool:
        """Ist die Übertragung nach dem Vertrag der API bereit?"""
        return True

    def configured(self, options: dict[str, Any]) -> bool:
        raise NotImplementedError

    def consent_at(self, options: dict[str, Any]) -> str:
        raise NotImplementedError

    def roles(self, options: dict[str, Any]) -> dict[str, str]:
        """Rolle → Sensor; jede genannte Rolle muss für eine Viertelstunde vollständig sein."""
        raise NotImplementedError

    def config_key(self, options: dict[str, Any]) -> str:
        return "|".join([self.consent_at(options), *sorted(f"{k}={v}" for k, v in self.roles(options).items())])

    def interval(self, quarter: datetime, values: dict[str, float]) -> dict[str, Any]:
        raise NotImplementedError

    async def async_put(self, options: dict[str, Any], intervals: list[dict[str, Any]]) -> dict[str, Any]:
        raise NotImplementedError

    async def async_delete(self) -> None:
        raise NotImplementedError

    # --- Werte aus der Statistik ----------------------------------------------

    async def _async_rows(self, entity_id: str, start: datetime, end: datetime, kind: str) -> list[dict[str, Any]]:
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, start, end, {entity_id}, "5minute", None, {kind}
        )
        return rows.get(entity_id, [])

    def _by_quarter(self, rows: list[dict[str, Any]], key: str, factor: float) -> dict[datetime, list[float]]:
        quarters: dict[datetime, list[float]] = {}
        for row in rows:
            begin = row.get("start")
            begin = dt_util.utc_from_timestamp(begin) if isinstance(begin, (int, float)) else parse_time(str(begin))
            if begin is None or row.get(key) is None:
                continue
            quarters.setdefault(floor_quarter(begin), []).append(float(row[key]) * factor)
        return quarters

    async def async_quarter_means(self, entity_id: str, start: datetime, end: datetime) -> dict[datetime, list[float]]:
        """5-Minuten-Mittelwerte eines Leistungssensors in kW, je Viertelstunde gesammelt."""
        state = self.hass.states.get(entity_id)
        factor = POWER_TO_KW.get((state.attributes.get("unit_of_measurement") if state else None) or "")
        if factor is None:
            _LOGGER.warning("%s: %s hat keine Leistungseinheit (W, kW oder MW)", self.label, entity_id)
            return {}
        return self._by_quarter(await self._async_rows(entity_id, start, end, "mean"), "mean", factor)

    async def async_quarter_energy(self, entity_id: str, start: datetime, end: datetime) -> dict[datetime, list[float]]:
        """Energie je 5 Minuten eines Zählers in kWh, je Viertelstunde gesammelt."""
        state = self.hass.states.get(entity_id)
        factor = ENERGY_TO_KWH.get((state.attributes.get("unit_of_measurement") if state else None) or "", 1.0)
        return self._by_quarter(await self._async_rows(entity_id, start, end, "change"), "change", factor)

    async def _async_role_means(self, entity_id: str, start: datetime, end: datetime) -> dict[datetime, float | None]:
        """Mittelwert in kW je Viertelstunde; None, wenn sie (noch) nicht vollständig ist."""
        state = self.hass.states.get(entity_id)
        unit = (state.attributes.get("unit_of_measurement") if state else None) or ""
        if unit in ENERGY_UNITS:
            energy = await self.async_quarter_energy(entity_id, start, end)
            # Energie einer Viertelstunde in kWh mal 4 = mittlere Leistung in kW
            return {q: (sum(v) * 4 if len(v) >= 3 else None) for q, v in energy.items()}
        means = await self.async_quarter_means(entity_id, start, end)
        return {q: (sum(v) / len(v) if len(v) >= 3 else None) for q, v in means.items()}

    async def async_role_values(self, options: dict[str, Any], start: datetime,
                                end: datetime) -> dict[str, dict[datetime, float | None]]:
        """Je Rolle die Mittelwerte in kW je Viertelstunde."""
        return {role: await self._async_role_means(entity, start, end) for role, entity in self.roles(options).items()}

    def _intervals(self, per_role: dict[str, dict[datetime, float | None]], start: datetime, end: datetime,
                   now: datetime) -> tuple[list[dict[str, Any]], datetime]:
        """Fertige Viertelstunden ab start; dazu, bis wohin der Stand danach reicht."""
        intervals: list[dict[str, Any]] = []
        cursor = start
        quarter = start
        while quarter < end:
            values = {role: means.get(quarter) for role, means in per_role.items()}
            if values and all(v is not None for v in values.values()):
                # Kleine negative Werte (Eigenverbrauch, Messrauschen) gelten als 0.
                clean = {role: round(max(0.0, float(v)), 3) for role, v in values.items()}
                intervals.append(self.interval(quarter, clean))
                cursor = quarter + QUARTER
            elif now - (quarter + QUARTER) > GIVE_UP_AFTER:
                cursor = quarter + QUARTER  # diese Viertelstunde wird nicht mehr vollständig
            else:
                break
            quarter += QUARTER
        return intervals, cursor

    # --- Senden ---------------------------------------------------------------

    async def async_load(self) -> dict[str, Any]:
        self.data = await self._store.async_load() or {}
        self.result = ReportResult.from_dict(self.data.get("result"))
        return self.data

    async def _async_set(self, result: ReportResult) -> None:
        self.result = result
        sig = signature(result)
        if result.status != LIVE_BUFFERING and sig != self.data.get("signature"):
            notify(self.hass, self.entry, self.kind, result)
            self.data["signature"] = sig
        self.data["result"] = result.as_dict()
        await self._store.async_save(self.data)

    def _count_rejected(self, reason: str) -> None:
        self.data["rejected_total"] = int(self.data.get("rejected_total", 0)) + 1
        by_reason = self.data.setdefault("rejected_by_reason", {})
        by_reason[reason] = int(by_reason.get(reason, 0)) + 1

    async def _async_send(self, options: dict[str, Any], intervals: list[dict[str, Any]]) -> None:
        """Ein Paket senden; bei 413 in kleinere Pakete teilen."""
        try:
            response = await self.async_put(options, intervals)
        except GruenLichtTooLarge:
            if len(intervals) == 1:
                self._count_rejected("too_large")
                return
            half = len(intervals) // 2
            await self._async_send(options, intervals[:half])
            await self._async_send(options, intervals[half:])
            return
        self.data["accepted_total"] = int(self.data.get("accepted_total", 0)) + int(response.get("accepted") or 0)
        for item in response.get("rejected") or []:
            self._count_rejected(str((item or {}).get("reason") or "unknown"))

    async def async_sync(self, now: datetime | None = None) -> None:
        if not self.ready():
            return  # Übertragung noch nicht nach Vertrag gefüllt: nichts senden, nichts beenden
        await self.async_load()
        options = dict(self.entry.options)
        if not self.configured(options):
            if self.data.get("consent_at"):
                await self.async_delete()
                self.data = {"signature": self.data.get("signature")}
                await self._async_set(ReportResult(WITHDRAWN))
                _LOGGER.info("%s: Freigabe beendet", self.label)
            return
        if self.hass.state is not CoreState.running:
            # Beim Start von Home Assistant fehlen die Sensoren anderer Integrationen noch;
            # die Werte holt der nächste Lauf (spätestens in 15 Minuten) nach.
            _LOGGER.debug("%s: Home Assistant startet noch, Abgleich beim nächsten Lauf", self.label)
            return

        key = self.config_key(options)
        if self.data.get("blocked_for") == key:
            return  # andere Instanz hält die Freigabe oder Ablehnung: erst nach neuer Einwilligung weiter
        if self.data.get("consent_at") != self.consent_at(options):
            self.data["cursor"] = None  # neue Einwilligung: erst ab dann senden
        self.data.pop("blocked_for", None)
        self.data["consent_at"] = self.consent_at(options)

        now = dt_util.as_utc(now or dt_util.utcnow())
        end = floor_quarter(now)
        candidates = [ceil_quarter(parse_time(self.consent_at(options)) or now), end - BUFFER]
        if cursor := parse_time(self.data.get("cursor")):
            candidates.append(cursor)
        start = max(candidates)
        if start >= end:
            await self._store.async_save(self.data)
            return

        per_role = await self.async_role_values(options, start, end)
        intervals, cursor = self._intervals(per_role, start, end, now)
        sent_until = start
        try:
            for index in range(0, len(intervals), MAX_INTERVALS):
                chunk = intervals[index:index + MAX_INTERVALS]
                await self._async_send(options, chunk)
                sent_until = parse_time(chunk[-1]["start"]) + QUARTER
        except GruenLichtAuthError:
            raise
        except GruenLichtConflict as err:
            self.data["blocked_for"] = key
            await self._async_set(ReportResult(LIVE_OTHER_SESSION, reason=err.reason))
            _LOGGER.warning("%s: Eine andere Instanz hält die Freigabe, es wird nichts mehr gesendet", self.label)
            return
        except GruenLichtRejected as err:
            self.data["blocked_for"] = key
            await self._async_set(ReportResult(REJECTED, reason=err.reason))
            _LOGGER.warning("%s: von der EEG abgelehnt (%s)", self.label, err.reason)
            return
        except GruenLichtError as err:
            # Ab hier nachreichen; zählt auch für die Anzeige „buffered_quarters“.
            self.data["cursor"] = sent_until.isoformat()
            await self._async_set(ReportResult(LIVE_BUFFERING, reason=str(err)))
            _LOGGER.debug("%s: EEG nicht erreichbar, wird nachgereicht: %s", self.label, err)
            return
        self.data["cursor"] = cursor.isoformat()
        if intervals:
            self.data["sent_at"] = dt_util.utcnow().isoformat()
            await self._async_set(ReportResult(LIVE_ACTIVE))
        else:
            await self._store.async_save(self.data)

    def buffered_quarters(self, now: datetime | None = None) -> int:
        cursor = parse_time(self.data.get("cursor"))
        if cursor is None or (self.result and self.result.status != LIVE_BUFFERING):
            return 0
        end = floor_quarter(now or dt_util.utcnow())
        return max(0, int((end - cursor) / QUARTER))

    async def async_remove(self) -> None:
        """Beim Entfernen der Integration: Freigabe beenden, die API löscht die Werte."""
        data = await self._store.async_load() or {}
        if data.get("consent_at") and self.ready():
            try:
                await self.async_delete()
            except GruenLichtError:
                _LOGGER.info("%s: Freigabe konnte nicht beendet werden", self.label)
        await self._store.async_remove()
