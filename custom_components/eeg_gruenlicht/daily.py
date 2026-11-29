"""Tageswerte der EEG: das eigene Mitgliedskonto und die ganze eigene EEG (nur Empfang).

Alle 12 Stunden holt das Plugin die letzten 30 Wiener Kalendertage. Die
Sensoren zeigen den letzten vollständigen Tag. Sie haben bewusst keine
state_class: Ein Tageswert eines vergangenen Tages ist kein Zähler, und die
Langzeitstatistik der Viertelstundenwerte gibt es schon (Stufe 2).
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .api import GruenLichtAuthError, GruenLichtClient, GruenLichtError
from .const import TIMEZONE

_LOGGER = logging.getLogger(__name__)

DAILY_INTERVAL = timedelta(hours=12)
DAILY_DAYS = 30

SCOPE_MEMBER = "member"
SCOPE_EEG = "eeg"

# (Schlüssel der Entität, Feld in der Antwort)
DAILY_FIELDS: list[tuple[str, str]] = [
    ("consumption", "consumptionKwh"),
    ("from_eeg", "fromEegKwh"),
    ("from_grid", "fromGridKwh"),
    ("production", "productionKwh"),
    ("to_eeg", "toEegKwh"),
    ("to_grid", "toGridKwh"),
]


class DailyValues:
    """Hält die Tageswerte je Bereich (eigenes Konto, ganze EEG)."""

    def __init__(self, client: GruenLichtClient) -> None:
        self.client = client
        self.data: dict[str, dict[str, Any]] = {}

    async def async_refresh(self) -> None:
        today = dt_util.now(dt_util.get_time_zone(TIMEZONE)).date()
        day_from = (today - timedelta(days=DAILY_DAYS - 1)).isoformat()
        for scope in (SCOPE_MEMBER, SCOPE_EEG):
            try:
                self.data[scope] = await self.client.energy_daily(
                    day_from, today.isoformat(), SCOPE_EEG if scope == SCOPE_EEG else None
                )
            except GruenLichtAuthError:
                raise
            except GruenLichtError as err:
                # Bisherige Werte behalten; der nächste Lauf versucht es erneut.
                _LOGGER.warning("Tageswerte (%s) nicht geladen: %s", scope, err)

    def last_complete_day(self, scope: str) -> dict[str, Any] | None:
        days = (self.data.get(scope) or {}).get("days") or []
        complete = [d for d in days if isinstance(d, dict) and d.get("complete") and d.get("date")]
        return max(complete, key=lambda d: d["date"]) if complete else None
