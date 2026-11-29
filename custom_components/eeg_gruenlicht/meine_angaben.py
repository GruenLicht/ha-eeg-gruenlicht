"""Freigabe „Geräte in Meine Angaben" (ab 0.4.0).

Unabhängig vom Haushaltsprofil: Das Plugin meldet, welche Energiegeräte im
Haushalt stehen, als feste Felder an die GrünLicht-API. Die API trägt sie
über die Abrechnung in „Meine Angaben" ein (Herkunft „aus Home Assistant").
Was das Mitglied dort selbst eingetragen hat, bleibt; abweichende Werte
erscheinen als Vorschlag zum Übernehmen.

Gemeldet wird nur, was Home Assistant weiß oder im Dialog steht — nie ein
„nein". Fehlt ein Gerät später, meldet die API den Wert als zurückgezogen.
Schaltet das Mitglied die Freigabe ab, bleiben die Werte in „Meine Angaben"
stehen und werden nicht mehr geändert.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import GruenLichtAuthError, GruenLichtClient, GruenLichtError, GruenLichtRejected
from .const import DOMAIN
from .profile import (
    BATTERY,
    EV,
    HEAT_PUMP,
    INVERTER,
    OPT_BATTERY_KWH,
    OPT_HAS_EV,
    OPT_HEAT_PUMP_KW,
    OPT_MEINE_ANGABEN,
    OPT_PV_KWP,
    OPT_WALLBOX_KW,
    WALLBOX,
    selected_devices,
)
from .results import (
    ACCEPTED,
    FAILED,
    KIND_MEINE_ANGABEN,
    PARTIALLY_ACCEPTED,
    PENDING,
    REASON_PROXY,
    REASON_UNREACHABLE,
    REJECTED,
    WITHDRAWN,
    ReportResult,
    notify,
    signature,
)

_LOGGER = logging.getLogger(__name__)

# Wertebereiche von „Meine Angaben"; Werte außerhalb weist eeg-stack ab.
RANGES: dict[str, tuple[float, float]] = {
    "pv_kwp": (0.1, 100),
    "battery_kwh": (0.5, 200),
    "heat_pump_kw": (0.3, 20),
    "wallbox_kw": (1, 22),
}


def _number(key: str, value: Any) -> float | None:
    try:
        number = round(float(value), 2)
    except (TypeError, ValueError):
        return None
    low, high = RANGES[key]
    return number if low <= number <= high else None


def build_fields(hass: HomeAssistant, options: dict[str, Any]) -> dict[str, Any]:
    """Felder für „Meine Angaben" aus gewählten Geräten und Dialog-Angaben."""
    devices = selected_devices(hass, options)
    types = {d.type for d in devices}

    pv_kwp = _number("pv_kwp", options.get(OPT_PV_KWP))
    battery_kwh = _number("battery_kwh", options.get(OPT_BATTERY_KWH))
    if battery_kwh is None:
        detected = [d.attributes.get("capacityKwh") for d in devices if d.type == BATTERY]
        total = sum(c for c in detected if isinstance(c, (int, float)))
        battery_kwh = _number("battery_kwh", total) if total else None
    heat_pump_kw = _number("heat_pump_kw", options.get(OPT_HEAT_PUMP_KW))
    wallbox_kw = _number("wallbox_kw", options.get(OPT_WALLBOX_KW))

    fields: dict[str, Any] = {}
    if INVERTER in types or pv_kwp:
        fields["pv_system"] = True
        if pv_kwp:
            fields["pv_kwp"] = pv_kwp
    if BATTERY in types or battery_kwh:
        fields["battery_storage"] = True
        if battery_kwh:
            fields["battery_kwh"] = battery_kwh
    if HEAT_PUMP in types or heat_pump_kw:
        fields["heat_pump"] = True
        if heat_pump_kw:
            fields["heat_pump_kw"] = heat_pump_kw
    if EV in types or WALLBOX in types or options.get(OPT_HAS_EV) or wallbox_kw:
        fields["electric_vehicle"] = True
        if wallbox_kw:
            fields["wallbox_kw"] = wallbox_kw
    return fields


def _result(response: dict[str, Any] | None) -> ReportResult:
    """Antwort der API auf eine Meldung für „Meine Angaben“ einordnen."""
    response = response or {}
    if response.get("blocked"):
        return ReportResult(REJECTED, reason=REASON_PROXY)
    if response.get("unreachable"):
        # Die API merkt sich die angekommenen Felder; die nächste Meldung trägt den Rest mit.
        return ReportResult(PENDING, reason=REASON_UNREACHABLE)
    rejected = [
        str(r.get("field") if isinstance(r, dict) else r)
        for r in response.get("rejected") or []
    ]
    if rejected:
        return ReportResult(PARTIALLY_ACCEPTED, rejected=rejected)
    return ReportResult(ACCEPTED)


# Nach einem Fehler oder „wird nachgereicht“ etwa eine Stunde später erneut melden.
RETRY_SECONDS = 3600


class MeineAngabenReporter:
    """Meldet die Geräte bzw. beendet die Freigabe bei der EEG."""

    def __init__(self, hass: HomeAssistant, client: GruenLichtClient, entry: ConfigEntry) -> None:
        self.hass = hass
        self.client = client
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.meine_angaben")
        self.reported_at: str | None = None
        self.result: ReportResult | None = None
        self.retry_in: float | None = None  # Sekunden bis zum nächsten Versuch, wenn nötig

    async def async_load(self) -> dict[str, Any]:
        data = await self._store.async_load() or {}
        self.reported_at = data.get("reported_at")
        self.result = ReportResult.from_dict(data.get("result"))
        return data

    async def _async_record(self, data: dict[str, Any], result: ReportResult, content: Any = None) -> None:
        """Ergebnis speichern; Meldung in Home Assistant nur bei neuem Ergebnis oder Inhalt."""
        self.result = result
        sig = signature(result, content)
        if result.status not in (FAILED, PENDING) and sig != data.get("signature"):
            notify(self.hass, self.entry, KIND_MEINE_ANGABEN, result)
            data["signature"] = sig
        data["result"] = result.as_dict()
        data["reported_at"] = self.reported_at
        await self._store.async_save(data)

    async def async_sync(self) -> None:
        data = await self.async_load()
        self.retry_in = None
        if self.entry.options.get(OPT_MEINE_ANGABEN):
            fields = build_fields(self.hass, dict(self.entry.options))
            try:
                response = await self.client.put_meine_angaben(fields)
            except GruenLichtAuthError:
                raise
            except GruenLichtRejected as err:
                _LOGGER.warning("Meine Angaben: von der EEG abgelehnt (%s)", err.reason)
                await self._async_record(data, ReportResult(REJECTED, reason=err.reason), fields)
                return
            except GruenLichtError as err:
                self.retry_in = getattr(err, "retry_after", None) or RETRY_SECONDS
                await self._async_record(data, ReportResult(FAILED, reason=str(err)), fields)
                raise
            self.reported_at = dt_util.utcnow().isoformat()
            result = _result(response)
            if result.status == PENDING:
                self.retry_in = RETRY_SECONDS
            await self._async_record(data, result, fields)
            _LOGGER.info(
                "Meine Angaben: %d Felder bekannt, %s neu gemeldet",
                len(fields), (response or {}).get("reported", "?"),
            )
            if result.reason == REASON_PROXY:
                _LOGGER.warning("Meine Angaben: Für dieses Mitgliedskonto nimmt die EEG keine Meldungen an")
        elif data.get("reported_at"):
            await self.client.delete_meine_angaben()
            self.reported_at = None
            await self._async_record(data, ReportResult(WITHDRAWN))
            _LOGGER.info("Freigabe „Meine Angaben“ beendet")

    async def async_remove(self) -> None:
        """Beim Entfernen der Integration: Freigabe beenden (vor dem Abmelden)."""
        data = await self._store.async_load() or {}
        if data.get("reported_at"):
            try:
                await self.client.delete_meine_angaben()
            except GruenLichtError:
                _LOGGER.info("Freigabe „Meine Angaben“ konnte nicht beendet werden")
        await self._store.async_remove()
