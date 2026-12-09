"""Tageswerte der ganzen EEG als Langzeitstatistik (nur Empfang, nur Summen der Gemeinschaft).

Je Kennzahl eine externe Statistik mit einem Eintrag je vollständigem Wiener Kalendertag,
eingetragen zu Beginn des Tages (Mitternacht Wiener Zeit, auch an den Tagen mit 23 und
25 Stunden), mit fortlaufender Summe.

- Die Kennung der Statistik enthält die Kennung der EEG, nicht die des Mitglieds:
  Wechselt das Mitglied in eine andere EEG, beginnt eine neue Reihe; koppelt es sich in
  derselben EEG neu, setzt die Integration die bestehende Reihe fort.
- Beim ersten Lauf holt die Integration bis zu 12 Monate nach, in Abschnitten zu
  höchstens 62 Tagen, einen nach dem anderen mit Pause. Bei einem Fehler hält sie an und
  setzt beim nächsten Lauf (auch nach einem Neustart) an derselben Stelle fort.
- Tage ohne vollständige Werte (complete: false), auch die Tage mit Nullen vor dem ersten
  Tag mit Werten der EEG, lässt sie aus; die Reihe beginnt mit dem ersten vollständigen Tag.
- Danach nimmt sie bei jedem Lauf die letzten 30 Tage aus dem Abruf der Tageswerte neu
  und baut die Summen ab dem Tag davor neu auf. So stimmen die Summen aller späteren Tage,
  wenn ein früherer Tag korrigiert wird oder verspätet vollständig wird.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import GruenLichtAuthError, GruenLichtClient, GruenLichtError, GruenLichtRejected
from .const import DOMAIN, TIMEZONE
from .daily import DAILY_FIELDS, SCOPE_EEG
from .statistics import _MEAN

_LOGGER = logging.getLogger(__name__)

HISTORY_DAYS = 365        # so weit holt der erste Lauf höchstens zurück (12 Monate)
CHUNK_DAYS = 62           # höchstens so viele Tage je Abfrage (Grenze der Schnittstelle)
CHUNK_PAUSE = 30.0        # Sekunden zwischen zwei Abschnitten beim Nachholen
REFRESH_DAYS = 30         # diese Tage nimmt jeder Lauf neu (wie der Abruf der Tageswerte)
LOOKBACK_FOR_SUM = 400    # so weit zurück sucht die Integration die Summe vor einem Abschnitt

STORE_VERSION = 1

# Stand der Regeln, nach denen der Verlauf aufgebaut ist. Wird er erhöht, baut jede
# Installation ihren Verlauf einmal neu auf: Statistik leeren, 12 Monate neu holen.
# 2: Die Schnittstelle meldet Tage nach einer strengeren Regel als vollständig; Tage,
#    die vorher als unvollständig fehlten, kommen dazu, andere fallen heraus.
HISTORY_REVISION = 2

NAMES = {
    "consumption": "Verbrauch",
    "from_eeg": "Bezug aus der EEG",
    "from_grid": "Bezug aus dem Netz",
    "production": "Erzeugung",
    "to_eeg": "Einspeisung in die EEG",
    "to_grid": "Einspeisung ins Netz",
}

# Feld der Antwort von GET /energy/daily?scope=eeg mit der Kennung der EEG: stabil je EEG,
# ohne Bezug zu Mitgliedern. Fehlt es (ältere Schnittstelle) oder ist es null (keiner EEG
# zugeordnet), legt die Integration keine Statistik an.
EEG_KEY_FIELD = "eegKey"


def eeg_key(response: dict[str, Any] | None) -> str | None:
    """Kennung der EEG aus der Antwort der Tageswerte; None, solange sie nicht bekannt ist."""
    if not isinstance(response, dict):
        return None
    value = response.get(EEG_KEY_FIELD)
    return str(value) if value not in (None, "") else None


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "eeg"


def statistic_id(key: str, metric: str) -> str:
    """z. B. eeg_gruenlicht:eeg_<kennung>_consumption"""
    return f"{DOMAIN}:eeg_{_slug(key)}_{metric}"


def day_start(day: date) -> datetime:
    """Beginn eines Wiener Kalendertags in UTC (an den Tagen der Zeitumstellung 23 bzw. 25 Stunden lang)."""
    return dt_util.as_utc(datetime.combine(day, datetime.min.time(), dt_util.get_time_zone(TIMEZONE)))


def complete_days(response: dict[str, Any] | None) -> dict[date, dict[str, float]]:
    """Vollständige Tage der Antwort mit ihren Werten in kWh."""
    days: dict[date, dict[str, float]] = {}
    for item in (response or {}).get("days") or []:
        if not isinstance(item, dict) or not item.get("complete"):
            continue
        try:
            day = date.fromisoformat(str(item.get("date"))[:10])
        except ValueError:
            continue
        days[day] = {metric: float(item.get(field) or 0.0) for metric, field in DAILY_FIELDS}
    return days


class EegHistory:
    """Schreibt die Tageswerte der ganzen EEG als Statistik und holt sie nach."""

    def __init__(self, hass: HomeAssistant, client: GruenLichtClient, entry_id: str) -> None:
        self.hass = hass
        self.client = client
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{DOMAIN}.{entry_id}.eeg_history")
        self._lock = asyncio.Lock()
        self.data: dict[str, Any] = {}
        # Summen am Ende des zuletzt geschriebenen Abschnitts: (Kennung, nächster Tag, Summen).
        # Home Assistant schreibt Statistik verzögert; der direkt folgende Abschnitt nimmt
        # seine Anfangssumme deshalb von hier statt aus der Datenbank.
        self._carry: tuple[str, date, dict[str, float]] | None = None

    async def async_load(self) -> None:
        self.data = await self._store.async_load() or {}

    async def async_remove_store(self) -> None:
        await self._store.async_remove()

    async def _async_save(self) -> None:
        await self._store.async_save(self.data)

    @property
    def key(self) -> str | None:
        return self.data.get("eeg")

    @property
    def cursor(self) -> date | None:
        """Erster Tag, der noch nicht abgedeckt ist; None vor dem ersten Lauf."""
        value = self.data.get("cursor")
        return date.fromisoformat(value) if value else None

    def ids(self, key: str) -> dict[str, str]:
        return {metric: statistic_id(key, metric) for metric in NAMES}

    async def async_run(self, recent: dict[str, Any] | None, today: date | None = None) -> None:
        """Einen Lauf ausführen. recent: Antwort des Abrufs der Tageswerte (scope=eeg, letzte 30 Tage)."""
        if self._lock.locked():
            return
        async with self._lock:
            await self._async_run(recent, today or dt_util.now(dt_util.get_time_zone(TIMEZONE)).date())

    async def _async_run(self, recent: dict[str, Any] | None, today: date) -> None:
        key = eeg_key(recent)
        if key is None:
            _LOGGER.debug("Kennung der EEG nicht bekannt, kein Verlauf der Tageswerte")
            return
        if key != self.key:
            # Erster Lauf oder andere EEG: neue Reihe, Nachholen von vorn.
            self.data = {"eeg": key, "cursor": None, "revision": HISTORY_REVISION}
            self._carry = None
        elif self.data.get("revision", 1) < HISTORY_REVISION:
            # Einmal neu aufbauen: bisherige Einträge löschen (auch Tage, die nach der neuen
            # Regel nicht mehr vollständig sind) und die 12 Monate neu holen. Der Stand wird
            # sofort gespeichert, damit ein unterbrochener Neuaufbau nicht noch einmal löscht.
            _LOGGER.info("Verlauf der Tageswerte der EEG wird einmal neu aufgebaut")
            get_instance(self.hass).async_clear_statistics(list(self.ids(key).values()))
            self.data = {"eeg": key, "cursor": None, "revision": HISTORY_REVISION}
            self._carry = None
            await self._async_save()
        cursor = self.cursor or today - timedelta(days=HISTORY_DAYS - 1)
        refresh_from = today - timedelta(days=REFRESH_DAYS - 1)

        # 1) Nachholen bis zum Fenster der letzten 30 Tage, Abschnitt für Abschnitt.
        first = True
        while cursor < refresh_from:
            end = min(cursor + timedelta(days=CHUNK_DAYS - 1), refresh_from - timedelta(days=1))
            if not first:
                await asyncio.sleep(CHUNK_PAUSE)
            first = False
            try:
                response = await self.client.energy_daily(cursor.isoformat(), end.isoformat(), SCOPE_EEG)
            except GruenLichtAuthError:
                raise
            except GruenLichtRejected as err:
                # Die Schnittstelle liefert diesen Zeitraum nicht: überspringen und merken.
                _LOGGER.info("Tageswerte der EEG %s bis %s nicht geliefert: %s", cursor, end, err.reason)
                self.data["skipped_until"] = end.isoformat()
                self.data["skipped_reason"] = err.reason
                await self._async_write(key, cursor, end, {})
            except GruenLichtError as err:
                # Später an derselben Stelle fortsetzen.
                _LOGGER.info("Nachholen der Tageswerte der EEG unterbrochen bei %s: %s", cursor, err)
                self.data["cursor"] = cursor.isoformat()
                await self._async_save()
                return
            else:
                if eeg_key(response) != key:
                    # Kennung hat sich geändert oder fehlt: nichts vermischen. Stand verwerfen;
                    # der nächste Lauf beginnt mit der Kennung, die er dann bekommt, eine neue Reihe.
                    _LOGGER.warning("Kennung der EEG hat sich beim Nachholen geändert, Nachholen abgebrochen")
                    self.data = {}
                    self._carry = None
                    await self._async_save()
                    return
                await self._async_write(key, cursor, end, complete_days(response))
            cursor = end + timedelta(days=1)
            self.data["cursor"] = cursor.isoformat()
            await self._async_save()

        # 2) Letzte 30 Tage aus dem regelmäßigen Abruf neu schreiben (keine zusätzliche Abfrage).
        await self._async_write(key, refresh_from, today, complete_days(recent))
        # Bis heute abgedeckt; der nächste Lauf holt nur nach, wenn eine Lücke vor seinem
        # 30-Tage-Fenster entstanden ist (Home Assistant war länger aus).
        self.data["cursor"] = (today + timedelta(days=1)).isoformat()
        self.data["refreshed"] = today.isoformat()
        await self._async_save()

    async def _async_write(self, key: str, start: date, end: date, days: dict[date, dict[str, float]]) -> None:
        """Tage start bis end schreiben; Summen ab dem letzten Eintrag vor start fortgeführt."""
        days = {d: v for d, v in days.items() if start <= d <= end}
        if self._carry and self._carry[0] == key and self._carry[1] == start:
            sums = dict(self._carry[2])
        else:
            sums = await self._async_sums_before(key, start)
        self._carry = (key, end + timedelta(days=1), sums)
        if not days:
            return
        rows: dict[str, list[dict[str, Any]]] = {metric: [] for metric in NAMES}
        for day in sorted(days):
            begin = day_start(day)
            for metric in NAMES:
                value = days[day][metric]
                sums[metric] += value
                rows[metric].append({"start": begin, "state": round(value, 3), "sum": round(sums[metric], 3)})
        for metric, name in NAMES.items():
            metadata = {
                **_MEAN,
                "has_sum": True,
                "name": f"EEG GrünLicht EEG gesamt: {name}",
                "source": DOMAIN,
                "statistic_id": statistic_id(key, metric),
                "unit_of_measurement": "kWh",
            }
            async_add_external_statistics(self.hass, metadata, rows[metric])

    async def _async_sums_before(self, key: str, start: date) -> dict[str, float]:
        """Summe je Kennzahl im letzten Eintrag vor dem Tag start (0, wenn es keinen gibt)."""
        begin = day_start(start)
        ids = self.ids(key)
        # Eben übergebene Werte (auch von einem anderen Eintrag) erst schreiben lassen, sonst fehlen sie in der Summe.
        await get_instance(self.hass).async_block_till_done()
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            begin - timedelta(days=LOOKBACK_FOR_SUM),
            begin,
            set(ids.values()),
            "hour",
            None,
            {"sum"},
        )
        sums: dict[str, float] = {}
        for metric, sid in ids.items():
            rows = stats.get(sid) or []
            sums[metric] = float(rows[-1].get("sum") or 0.0) if rows else 0.0
        return sums
