"""Freigabe „Live-Erzeugung teilen“ (Ziel „EEG-Prognose“).

Je abgeschlossener Viertelstunde sendet das Plugin den Mittelwert der
PV-Leistung aus den 5-Minuten-Statistiken von Home Assistant, in kW mit drei
Nachkommastellen, dazu die kWp der Anlage und den Zeitpunkt der Einwilligung.
Sonst nichts: kein Verbrauch, keine Werte vor der Einwilligung.

Als Puffer dient die Statistik von Home Assistant selbst: Das Plugin merkt
sich, bis wohin es gesendet hat, und holt nach einem Ausfall bis zu 24 Stunden
nach. Abgelehnte Viertelstunden sendet es nicht erneut, zählt sie aber.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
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
from .profile import INVERTER, OPT_MANUAL, detect_devices
from .results import (
    KIND_LIVE,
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

OPT_LIVE = "live_generation"
OPT_LIVE_SENSOR = "live_power_sensor"
OPT_LIVE_KWP = "live_pv_kwp"
OPT_LIVE_CONSENT = "live_consent"
OPT_LIVE_CONSENT_AT = "live_consent_at"

QUARTER = timedelta(minutes=15)
BUFFER = timedelta(hours=24)
MAX_INTERVALS = 96
# Fehlen einer Viertelstunde nach einer Stunde noch 5-Minuten-Werte, kommen sie nicht mehr.
GIVE_UP_AFTER = timedelta(hours=1)
# Senden drei Minuten nach jeder Viertelstunde, wenn die 5-Minuten-Statistik fertig ist.
LIVE_MINUTES = [3, 18, 33, 48]
KWP_RANGE = (0.1, 100.0)

_UNIT_TO_KW = {"W": 0.001, "kW": 1.0, "MW": 1000.0}
POWER_UNITS = tuple(_UNIT_TO_KW)


def floor_quarter(moment: datetime) -> datetime:
    moment = dt_util.as_utc(moment)
    return moment.replace(minute=moment.minute - moment.minute % 15, second=0, microsecond=0)


def ceil_quarter(moment: datetime) -> datetime:
    floor = floor_quarter(moment)
    return floor if floor == dt_util.as_utc(moment) else floor + QUARTER


def zulu(moment: datetime) -> str:
    return dt_util.as_utc(moment).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(value: Any) -> datetime | None:
    parsed = dt_util.parse_datetime(value) if isinstance(value, str) else None
    return dt_util.as_utc(parsed) if parsed else None


def live_configured(options: dict[str, Any]) -> bool:
    return bool(
        options.get(OPT_LIVE) and options.get(OPT_LIVE_SENSOR)
        and options.get(OPT_LIVE_KWP) and options.get(OPT_LIVE_CONSENT_AT)
    )


class LiveGenerationReporter:
    """Sendet die Viertelstunden-Mittelwerte bzw. beendet die Freigabe."""

    def __init__(self, hass: HomeAssistant, client: GruenLichtClient, entry: ConfigEntry) -> None:
        self.hass = hass
        self.client = client
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.live_generation")
        self.data: dict[str, Any] = {}
        self.result: ReportResult | None = None

    async def async_load(self) -> dict[str, Any]:
        self.data = await self._store.async_load() or {}
        self.result = ReportResult.from_dict(self.data.get("result"))
        return self.data

    def _config_key(self, options: dict[str, Any]) -> str:
        return f"{options.get(OPT_LIVE_CONSENT_AT)}|{options.get(OPT_LIVE_SENSOR)}|{options.get(OPT_LIVE_KWP)}"

    async def _async_set(self, result: ReportResult) -> None:
        self.result = result
        sig = signature(result)
        if result.status != LIVE_BUFFERING and sig != self.data.get("signature"):
            notify(self.hass, self.entry, KIND_LIVE, result)
            self.data["signature"] = sig
        self.data["result"] = result.as_dict()
        await self._store.async_save(self.data)

    async def async_quarter_means(self, entity_id: str, start: datetime, end: datetime) -> dict[datetime, list[float]]:
        """5-Minuten-Mittelwerte der Leistung in kW, je Viertelstunde gesammelt."""
        state = self.hass.states.get(entity_id)
        factor = _UNIT_TO_KW.get((state.attributes.get("unit_of_measurement") if state else None) or "")
        if factor is None:
            _LOGGER.warning("Live-Erzeugung: %s hat keine Leistungseinheit (W, kW oder MW)", entity_id)
            return {}
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, start, end, {entity_id}, "5minute", None, {"mean"}
        )
        quarters: dict[datetime, list[float]] = {}
        for row in rows.get(entity_id, []):
            begin = row.get("start")
            begin = dt_util.utc_from_timestamp(begin) if isinstance(begin, (int, float)) else _parse(str(begin))
            if begin is None or row.get("mean") is None:
                continue
            quarters.setdefault(floor_quarter(begin), []).append(float(row["mean"]) * factor)
        return quarters

    def _intervals(self, quarters: dict[datetime, list[float]], start: datetime, end: datetime,
                   now: datetime) -> tuple[list[dict[str, Any]], datetime]:
        """Fertige Viertelstunden ab start; dazu, bis wohin der Stand danach reicht."""
        intervals: list[dict[str, Any]] = []
        cursor = start
        quarter = start
        while quarter < end:
            values = quarters.get(quarter, [])
            if len(values) >= 3:
                # Kleine negative Werte (Eigenverbrauch des Wechselrichters nachts) gelten als 0.
                mean = max(0.0, sum(values) / len(values))
                intervals.append({"start": zulu(quarter), "avgPowerKw": round(mean, 3)})
                cursor = quarter + QUARTER
            elif now - (quarter + QUARTER) > GIVE_UP_AFTER:
                cursor = quarter + QUARTER  # diese Viertelstunde wird nicht mehr vollständig
            else:
                break
            quarter += QUARTER
        return intervals, cursor

    async def _async_put(self, base: dict[str, Any], intervals: list[dict[str, Any]]) -> None:
        """Ein Paket senden; bei 413 in kleinere Pakete teilen."""
        try:
            response = await self.client.put_live_generation({**base, "intervals": intervals})
        except GruenLichtTooLarge:
            if len(intervals) == 1:
                self._count_rejected("too_large")
                return
            half = len(intervals) // 2
            await self._async_put(base, intervals[:half])
            await self._async_put(base, intervals[half:])
            return
        self.data["accepted_total"] = int(self.data.get("accepted_total", 0)) + int(response.get("accepted") or 0)
        for item in response.get("rejected") or []:
            self._count_rejected(str((item or {}).get("reason") or "unknown"))

    def _count_rejected(self, reason: str) -> None:
        self.data["rejected_total"] = int(self.data.get("rejected_total", 0)) + 1
        by_reason = self.data.setdefault("rejected_by_reason", {})
        by_reason[reason] = int(by_reason.get(reason, 0)) + 1

    async def async_sync(self, now: datetime | None = None) -> None:
        await self.async_load()
        options = dict(self.entry.options)
        if not live_configured(options):
            if self.data.get("consent_at"):
                await self.client.delete_live_generation()
                self.data = {"signature": self.data.get("signature")}
                await self._async_set(ReportResult(WITHDRAWN))
                _LOGGER.info("Freigabe „Live-Erzeugung teilen“ beendet, die EEG löscht die Werte")
            return

        key = self._config_key(options)
        if self.data.get("blocked_for") == key:
            return  # andere Instanz hält die Freigabe oder Ablehnung: erst nach neuer Einwilligung weiter
        if self.data.get("consent_at") != options[OPT_LIVE_CONSENT_AT]:
            self.data["cursor"] = None  # neue Einwilligung: erst ab dann senden
        self.data.pop("blocked_for", None)
        self.data["consent_at"] = options[OPT_LIVE_CONSENT_AT]

        now = dt_util.as_utc(now or dt_util.utcnow())
        end = floor_quarter(now)
        candidates = [ceil_quarter(_parse(options[OPT_LIVE_CONSENT_AT]) or now), end - BUFFER]
        if cursor := _parse(self.data.get("cursor")):
            candidates.append(cursor)
        start = max(candidates)
        if start >= end:
            await self._store.async_save(self.data)
            return

        quarters = await self.async_quarter_means(options[OPT_LIVE_SENSOR], start, end)
        intervals, cursor = self._intervals(quarters, start, end, now)
        base = {"consentAt": zulu(_parse(options[OPT_LIVE_CONSENT_AT])), "pvKwp": float(options[OPT_LIVE_KWP])}
        sent_until = start
        try:
            for index in range(0, len(intervals), MAX_INTERVALS):
                chunk = intervals[index:index + MAX_INTERVALS]
                await self._async_put(base, chunk)
                sent_until = _parse(chunk[-1]["start"]) + QUARTER
        except GruenLichtAuthError:
            raise
        except GruenLichtConflict as err:
            self.data["blocked_for"] = key
            await self._async_set(ReportResult(LIVE_OTHER_SESSION, reason=err.reason))
            _LOGGER.warning("Live-Erzeugung: Eine andere Instanz hält die Freigabe, es wird nichts mehr gesendet")
            return
        except GruenLichtRejected as err:
            self.data["blocked_for"] = key
            await self._async_set(ReportResult(REJECTED, reason=err.reason))
            _LOGGER.warning("Live-Erzeugung: von der EEG abgelehnt (%s)", err.reason)
            return
        except GruenLichtError as err:
            if sent_until > start:
                self.data["cursor"] = sent_until.isoformat()
            await self._async_set(ReportResult(LIVE_BUFFERING, reason=str(err)))
            _LOGGER.debug("Live-Erzeugung: EEG nicht erreichbar, wird nachgereicht: %s", err)
            return
        self.data["cursor"] = cursor.isoformat()
        if intervals:
            self.data["sent_at"] = dt_util.utcnow().isoformat()
            await self._async_set(ReportResult(LIVE_ACTIVE))
        else:
            await self._store.async_save(self.data)

    def buffered_quarters(self, now: datetime | None = None) -> int:
        cursor = _parse(self.data.get("cursor"))
        if cursor is None or (self.result and self.result.status != LIVE_BUFFERING):
            return 0
        end = floor_quarter(now or dt_util.utcnow())
        return max(0, int((end - cursor) / QUARTER))

    async def async_remove(self) -> None:
        """Beim Entfernen der Integration: Freigabe beenden, die API löscht die Werte."""
        data = await self._store.async_load() or {}
        if data.get("consent_at"):
            try:
                await self.client.delete_live_generation()
            except GruenLichtError:
                _LOGGER.info("Freigabe „Live-Erzeugung teilen“ konnte nicht beendet werden")
        await self._store.async_remove()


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
