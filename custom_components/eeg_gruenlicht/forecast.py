"""Überschuss-Vorschau der EEG (nur Empfang, nur Summen der ganzen Gemeinschaft).

Das Plugin fragt eine Minute nach jeder Viertelstunde nach, mit dem zuletzt
erhaltenen ETag; 304 heißt unverändert. Ist die Vorschau nicht erreichbar,
bleibt die letzte bis zu ihrem Ende („until“) gültig. Gibt es keine (404),
sind die Sensoren nicht verfügbar.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .api import GruenLichtAuthError, GruenLichtClient, GruenLichtError

_LOGGER = logging.getLogger(__name__)

QUARTER = timedelta(minutes=15)
# Abfrage eine Minute nach jeder Viertelstunde
FORECAST_MINUTES = [1, 16, 31, 46]


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    parsed = dt_util.parse_datetime(value)
    return dt_util.as_utc(parsed) if parsed else None


class SurplusForecast:
    """Die zuletzt erhaltene Vorschau und was sich daraus für „jetzt“ ergibt."""

    def __init__(self, client: GruenLichtClient) -> None:
        self.client = client
        self.etag: str | None = None
        self.data: dict[str, Any] | None = None
        self.exists = True  # False nach 404 no_forecast

    async def async_refresh(self) -> None:
        try:
            kind, data, etag = await self.client.surplus_forecast(self.etag)
        except GruenLichtAuthError:
            raise
        except GruenLichtError as err:
            _LOGGER.debug("Überschuss-Vorschau nicht geladen, die letzte bleibt gültig: %s", err)
            return
        if kind == "ok":
            self.data, self.etag, self.exists = data, etag, True
        elif kind == "none":
            self.data, self.etag, self.exists = None, None, False

    @property
    def until(self) -> datetime | None:
        return _time((self.data or {}).get("until"))

    def valid(self, now: datetime | None = None) -> bool:
        now = now or dt_util.utcnow()
        return bool(self.exists and self.data and self.until and now < self.until)

    def points(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Die Viertelstunden ab der laufenden, mit Beginn als datetime unter „_start“."""
        if not self.valid(now):
            return []
        now = now or dt_util.utcnow()
        step = timedelta(minutes=int((self.data or {}).get("intervalMinutes") or 15))
        result = []
        for point in (self.data or {}).get("points") or []:
            start = _time(point.get("start")) if isinstance(point, dict) else None
            if start is None or start + step <= now:
                continue
            result.append({**point, "_start": start, "_end": start + step})
        return sorted(result, key=lambda p: p["_start"])

    def current(self, now: datetime | None = None) -> dict[str, Any] | None:
        now = now or dt_util.utcnow()
        for point in self.points(now):
            if point["_start"] <= now < point["_end"]:
                return point
        return None

    def next_window(self, threshold_kw: float, now: datetime | None = None) -> dict[str, Any] | None:
        """Erstes zusammenhängendes Fenster ab jetzt mit Überschuss ≥ Schwelle (auch das laufende)."""
        window: list[dict[str, Any]] = []
        for point in self.points(now):
            surplus = point.get("surplusKw")
            above = isinstance(surplus, (int, float)) and surplus >= threshold_kw
            if above and (not window or window[-1]["_end"] == point["_start"]):
                window.append(point)
            elif window:
                break
        if not window:
            return None
        return {
            "start": window[0]["_start"],
            "end": window[-1]["_end"],
            "expected_kw": round(sum(p["surplusKw"] for p in window) / len(window), 2),
        }
