"""Ergebnis der Meldungen an die EEG: für den Diagnose-Sensor und als Meldung in Home Assistant.

Je Freigabe („Haushaltsprofil“, „Meine Angaben“) merkt sich das Plugin das
Ergebnis der letzten Meldung. Eine Meldung in Home Assistant erscheint, wenn
sich das Ergebnis oder der gemeldete Inhalt geändert hat – der tägliche
Abgleich ohne Änderung bleibt still. Fehlgeschlagene Verbindungen erscheinen
nur im Sensor, weil das Plugin sie ohnehin wiederholt.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import DOMAIN

# Zustände des Diagnose-Sensors
NOT_ENABLED = "not_enabled"
ACCEPTED = "accepted"
PARTIALLY_ACCEPTED = "partially_accepted"
REJECTED = "rejected"
FAILED = "failed"
PENDING = "pending"          # die API reicht die Meldung nach („wird nachgereicht“)
WITHDRAWN = "withdrawn"
STATUSES = [NOT_ENABLED, ACCEPTED, PARTIALLY_ACCEPTED, REJECTED, FAILED, PENDING, WITHDRAWN]

# Zustände des Diagnose-Sensors „Live-Erzeugung“
LIVE_ACTIVE = "active"              # zuletzt gesendet und angenommen
LIVE_BUFFERING = "buffering"        # EEG nicht erreichbar, Werte werden nachgereicht
LIVE_OTHER_SESSION = "other_session"  # eine andere Instanz hält die Freigabe
LIVE_WAITING = "waiting"  # eingewilligt, die erste Viertelstunde ist noch nicht gesendet
LIVE_STATUSES = [NOT_ENABLED, LIVE_WAITING, LIVE_ACTIVE, LIVE_BUFFERING, LIVE_OTHER_SESSION, REJECTED, WITHDRAWN]

# Gründe, die das Plugin selbst kennt; alles andere wird so angezeigt, wie die API es nennt.
REASON_PROXY = "proxy"
REASON_UNREACHABLE = "unreachable"

KIND_PROFILE = "profile"
KIND_MEINE_ANGABEN = "meine_angaben"
KIND_LIVE = "live_generation"
KIND_GRID = "grid_sharing"

FIELD_LABELS = {
    "de": {
        "pv_system": "PV-Anlage", "pv_kwp": "Leistung der PV-Anlage",
        "battery_storage": "Batteriespeicher", "battery_kwh": "Kapazität des Batteriespeichers",
        "heat_pump": "Wärmepumpe", "heat_pump_kw": "Leistung der Wärmepumpe",
        "electric_vehicle": "E-Auto", "wallbox_kw": "Ladeleistung der Wallbox",
    },
    "en": {
        "pv_system": "PV system", "pv_kwp": "PV power",
        "battery_storage": "Battery", "battery_kwh": "Battery capacity",
        "heat_pump": "Heat pump", "heat_pump_kw": "Heat pump power",
        "electric_vehicle": "Electric vehicle", "wallbox_kw": "Wallbox charging power",
    },
}

_TEXTS = {
    "de": {
        "title": {KIND_PROFILE: "EEG GrünLicht: Haushaltsprofil", KIND_MEINE_ANGABEN: "EEG GrünLicht: Meine Angaben",
                  KIND_LIVE: "EEG GrünLicht: Live-Erzeugung", KIND_GRID: "EEG GrünLicht: Live-Netzbezug"},
        ACCEPTED: {
            KIND_PROFILE: "Die EEG hat Ihr Haushaltsprofil angenommen.",
            KIND_MEINE_ANGABEN: "Die EEG hat die Meldung für „Meine Angaben“ angenommen.",
            KIND_LIVE: "Die EEG nimmt die Werte Ihrer PV-Leistung an.",
            KIND_GRID: "Die EEG nimmt die Werte Ihres Netzbezugs an.",
        },
        PARTIALLY_ACCEPTED: "Die EEG hat die Meldung angenommen, bis auf: {fields}.",
        LIVE_OTHER_SESSION: "Eine andere Home-Assistant-Instanz Ihres Mitgliedskontos teilt diese Werte bereits. Diese Instanz sendet deshalb nichts mehr. Schalten Sie die Freigabe hier ab oder beenden Sie sie auf der anderen Instanz und speichern Sie sie hier neu.",
        REJECTED: "Die EEG hat die Meldung abgelehnt. Grund: {reason}",
        WITHDRAWN: {
            KIND_PROFILE: "Home Assistant hat Ihr Haushaltsprofil bei der EEG gelöscht.",
            KIND_MEINE_ANGABEN: "Die Freigabe für „Meine Angaben“ ist beendet. Die Angaben bleiben dort stehen und werden nicht mehr aktualisiert.",
            KIND_LIVE: "Die Freigabe „Live-Erzeugung teilen“ ist beendet. Die EEG löscht die übermittelten Werte.",
            KIND_GRID: "Die Freigabe „Live-Netzbezug teilen“ ist beendet.",
        },
        "reasons": {
            REASON_PROXY: "Für Stellvertreter-Konten nimmt die EEG keine Meldungen an.",
            "field": "Ein Wert liegt außerhalb des erlaubten Bereichs ({field}).",
        },
    },
    "en": {
        "title": {KIND_PROFILE: "EEG GrünLicht: household profile", KIND_MEINE_ANGABEN: "EEG GrünLicht: Meine Angaben",
                  KIND_LIVE: "EEG GrünLicht: live generation", KIND_GRID: "EEG GrünLicht: live grid import"},
        ACCEPTED: {
            KIND_PROFILE: "The energy community accepted your household profile.",
            KIND_MEINE_ANGABEN: "The energy community accepted the report for “Meine Angaben”.",
            KIND_LIVE: "The energy community accepts the values of your PV power.",
            KIND_GRID: "The energy community accepts the values of your grid import.",
        },
        PARTIALLY_ACCEPTED: "The energy community accepted the report except for: {fields}.",
        LIVE_OTHER_SESSION: "Another Home Assistant instance of your member account already shares these values. This instance therefore stops sending. Turn the consent off here, or end it on the other instance and save it here again.",
        REJECTED: "The energy community rejected the report. Reason: {reason}",
        WITHDRAWN: {
            KIND_PROFILE: "Home Assistant deleted your household profile at the energy community.",
            KIND_MEINE_ANGABEN: "The consent for “Meine Angaben” has ended. The values stay there and are no longer updated.",
            KIND_LIVE: "The consent “Share live generation” has ended. The energy community deletes the transmitted values.",
            KIND_GRID: "The consent “Share live grid import” has ended.",
        },
        "reasons": {
            REASON_PROXY: "The energy community does not accept reports for proxy accounts.",
            "field": "A value is outside the allowed range ({field}).",
        },
    },
}


@dataclass
class ReportResult:
    """Ergebnis einer Meldung."""

    status: str
    reason: str | None = None
    rejected: list[str] = field(default_factory=list)
    at: str = field(default_factory=lambda: dt_util.utcnow().isoformat())

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ReportResult | None:
        if not isinstance(data, dict) or data.get("status") not in {*STATUSES, *LIVE_STATUSES}:
            return None
        return cls(
            status=data["status"],
            reason=data.get("reason"),
            rejected=list(data.get("rejected") or []),
            at=data.get("at") or dt_util.utcnow().isoformat(),
        )


def signature(result: ReportResult, content: Any = None) -> str:
    """Kennung aus Ergebnis und Inhalt: gleiche Kennung = keine neue Meldung nötig."""
    raw = json.dumps([result.status, result.reason, result.rejected, content], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _lang(hass: HomeAssistant) -> str:
    return "de" if (hass.config.language or "").startswith("de") else "en"


def reason_text(hass: HomeAssistant, reason: str | None) -> str:
    texts = _TEXTS[_lang(hass)]["reasons"]
    if not reason:
        return "–"
    if reason in texts:
        return texts[reason]
    if reason.startswith("field:"):
        name = reason.split(":", 1)[1]
        return texts["field"].format(field=FIELD_LABELS[_lang(hass)].get(name, name))
    return reason


def message(hass: HomeAssistant, kind: str, result: ReportResult) -> str | None:
    texts = _TEXTS[_lang(hass)]
    if result.status in (ACCEPTED, WITHDRAWN):
        return texts[result.status][kind]
    if result.status == LIVE_ACTIVE:
        return texts[ACCEPTED][kind]
    if result.status == LIVE_OTHER_SESSION:
        return texts[LIVE_OTHER_SESSION]
    if result.status == PARTIALLY_ACCEPTED:
        labels = FIELD_LABELS[_lang(hass)]
        return texts[PARTIALLY_ACCEPTED].format(fields=", ".join(labels.get(f, f) for f in result.rejected))
    if result.status == REJECTED:
        return texts[REJECTED].format(reason=reason_text(hass, result.reason))
    return None  # FAILED, PENDING, BUFFERING, NOT_ENABLED: nur im Sensor


def notify(hass: HomeAssistant, entry: ConfigEntry, kind: str, result: ReportResult) -> None:
    """Meldung in Home Assistant; ersetzt die vorige Meldung derselben Freigabe."""
    text = message(hass, kind, result)
    if text is None:
        return
    persistent_notification.async_create(
        hass,
        text,
        title=_TEXTS[_lang(hass)]["title"][kind],
        notification_id=f"{DOMAIN}_{entry.entry_id}_{kind}",
    )
