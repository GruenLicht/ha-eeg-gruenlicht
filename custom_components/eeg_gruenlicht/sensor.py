"""Sensoren der Stufe 1: EEG, Mitgliedsnummer, Rolle, Zählpunkte, letzte Synchronisierung."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_SURPLUS_THRESHOLD, DEFAULT_SURPLUS_THRESHOLD
from .daily import DAILY_FIELDS, SCOPE_EEG, SCOPE_MEMBER
from .eeg_history import NAMES as EEG_HISTORY_NAMES
from .eeg_history import statistic_id as eeg_statistic_id
from .entity import GruenLichtEntity
from .grid import grid_configured
from .live import live_configured
from .profile import OPT_MEINE_ANGABEN, OPT_REPORT
from .results import LIVE_STATUSES, LIVE_WAITING, NOT_ENABLED, STATUSES, WITHDRAWN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    extra: list[SensorEntity] = [
        LiveResultSensor(coordinator),
        LiveResultSensor(coordinator, "grid_sharing_result", "grid", grid_configured),
    ]
    if coordinator.daily is not None:
        for scope in (SCOPE_MEMBER, SCOPE_EEG):
            extra += [DailySensor(coordinator, scope, metric, field) for metric, field in DAILY_FIELDS]
            extra.append(DailyShareSensor(coordinator, scope))
    if coordinator.forecast is not None:
        extra += [SurplusSensor(coordinator), NextSurplusWindowSensor(coordinator)]
    async_add_entities(extra)
    async_add_entities(
        [
            MemberFieldSensor(coordinator, "community", "community"),
            MemberFieldSensor(coordinator, "membership_no", "membershipNo"),
            MemberFieldSensor(coordinator, "role", "role"),
            MeterPointsSensor(coordinator),
            LastSyncSensor(coordinator),
            ImportedUntilSensor(coordinator),
            ProfileReportedSensor(coordinator),
            MeineAngabenReportedSensor(coordinator),
            ReportResultSensor(coordinator, "profile_result", "reporter", OPT_REPORT),
            ReportResultSensor(coordinator, "meine_angaben_result", "meine_angaben", OPT_MEINE_ANGABEN),
        ]
    )


class MemberFieldSensor(GruenLichtEntity, SensorEntity):
    """Ein Textfeld aus /api/me."""

    def __init__(self, coordinator, key: str, field: str) -> None:
        super().__init__(coordinator, key)
        self._field = field

    @property
    def native_value(self) -> str | None:
        value = self.member.get(self._field)
        return None if value in (None, "") else str(value)


class MeterPointsSensor(GruenLichtEntity, SensorEntity):
    """Anzahl der Zählpunkte, die Liste steht in den Attributen."""

    _attr_icon = "mdi:meter-electric-outline"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "meter_points")

    def _points(self) -> list[dict[str, Any]]:
        points = self.member.get("meterPoints") or []
        # Ältere API-Antworten liefern nur Nummern statt Objekten.
        return [p if isinstance(p, dict) else {"number": str(p)} for p in points]

    @property
    def native_value(self) -> int:
        return len(self._points())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"meter_points": self._points()}


class LastSyncSensor(GruenLichtEntity, SensorEntity):
    """Zeitpunkt der letzten erfolgreichen Abfrage bei der EEG."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "last_sync")

    @property
    def native_value(self) -> datetime | None:
        return (self.coordinator.data or {}).get("synced_at")


class ImportedUntilSensor(GruenLichtEntity, SensorEntity):
    """Letzter Tag mit echten Viertelstundenwerten in der Statistik (Stufe 2)."""

    _attr_device_class = SensorDeviceClass.DATE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "imported_until")

    @property
    def native_value(self) -> date | None:
        importer = self.coordinator.importer
        return importer.last_data_day if importer else None

    @property
    def extra_state_attributes(self) -> dict:
        importer = self.coordinator.importer
        if not importer:
            return {}
        return {
            "statistic_ids": list(importer.ids.values()),
            "last_loaded_day": importer.last_day.isoformat() if importer.last_day else None,
            "import_running": importer.running,
        }


class ProfileReportedSensor(GruenLichtEntity, SensorEntity):
    """Wann das Haushaltsprofil zuletzt an die EEG gemeldet wurde (Stufe 3)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "profile_reported")

    @property
    def native_value(self) -> datetime | None:
        reporter = self.coordinator.reporter
        if not reporter or not reporter.reported_at:
            return None
        return datetime.fromisoformat(reporter.reported_at)


class MeineAngabenReportedSensor(GruenLichtEntity, SensorEntity):
    """Wann die Geräte zuletzt an „Meine Angaben" gemeldet wurden."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "meine_angaben_reported")

    @property
    def native_value(self) -> datetime | None:
        reporter = self.coordinator.meine_angaben
        if not reporter or not reporter.reported_at:
            return None
        return datetime.fromisoformat(reporter.reported_at)


class ReportResultSensor(GruenLichtEntity, SensorEntity):
    """Ergebnis der letzten Meldung: angenommen, teilweise, abgelehnt, fehlgeschlagen, beendet."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = STATUSES

    def __init__(self, coordinator, key: str, reporter_attr: str, option: str) -> None:
        super().__init__(coordinator, key)
        self._reporter_attr = reporter_attr
        self._option = option

    def _result(self):
        reporter = getattr(self.coordinator, self._reporter_attr, None)
        result = reporter.result if reporter else None
        enabled = bool(self.coordinator.config_entry.options.get(self._option))
        if result is None or (not enabled and result.status != WITHDRAWN):
            return None
        return result

    @property
    def native_value(self) -> str:
        result = self._result()
        return result.status if result else NOT_ENABLED

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        result = self._result()
        if result is None:
            return {}
        return {"reason": result.reason, "rejected_fields": result.rejected, "at": result.at}


def threshold_kw(coordinator) -> float:
    value = coordinator.config_entry.options.get(CONF_SURPLUS_THRESHOLD)
    return float(value) if isinstance(value, (int, float)) and value > 0 else DEFAULT_SURPLUS_THRESHOLD


class LiveResultSensor(GruenLichtEntity, SensorEntity):
    """Stand der Freigabe „Live-Erzeugung teilen“."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = LIVE_STATUSES

    def __init__(self, coordinator, key: str = "live_generation_result", attr: str = "live",
                 configured=live_configured) -> None:
        super().__init__(coordinator, key)
        self._attr_name_key = attr
        self._configured = configured

    @property
    def _reporter(self):
        return getattr(self.coordinator, self._attr_name_key, None)

    def _result(self):
        live = self._reporter
        result = live.result if live else None
        if result is None or (not self._configured(dict(self.coordinator.config_entry.options)) and result.status != WITHDRAWN):
            return None
        return result

    def _waiting(self) -> bool:
        """Eingewilligt, aber für diese Einwilligung ist noch nichts gesendet."""
        live = self._reporter
        if live is None or not live.ready() or not self._configured(dict(self.coordinator.config_entry.options)):
            return False
        result = live.result
        return result is None or result.status in (NOT_ENABLED, WITHDRAWN)

    @property
    def native_value(self) -> str:
        if self._waiting():
            return LIVE_WAITING
        result = self._result()
        return result.status if result else NOT_ENABLED

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        live = self._reporter
        result = self._result()
        if live is None or result is None or self._waiting():
            return {}
        return {
            "reason": result.reason,
            "last_sent_at": live.data.get("sent_at"),
            "accepted_total": int(live.data.get("accepted_total", 0)),
            "rejected_total": int(live.data.get("rejected_total", 0)),
            "rejected_by_reason": dict(live.data.get("rejected_by_reason") or {}),
            "buffered_quarters": live.buffered_quarters(),
        }


class DailySensor(GruenLichtEntity, SensorEntity):
    """Ein Tageswert des letzten vollständigen Tages (eigenes Konto oder ganze EEG)."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator, scope: str, metric: str, field: str) -> None:
        prefix = "eeg_daily" if scope == SCOPE_EEG else "daily"
        super().__init__(coordinator, f"{prefix}_{metric}")
        self._scope = scope
        self._field = field
        self._metric = metric

    def _day(self) -> dict[str, Any] | None:
        daily = self.coordinator.daily
        return daily.last_complete_day(self._scope) if daily else None

    @property
    def native_value(self) -> float | None:
        value = (self._day() or {}).get(self._field)
        return float(value) if isinstance(value, (int, float)) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        day = self._day()
        attrs: dict[str, Any] = {"date": day["date"]} if day else {}
        history = getattr(self.coordinator, "eeg_history", None)
        if self._scope == SCOPE_EEG and history is not None and history.key and self._metric in EEG_HISTORY_NAMES:
            # Name der Statistik mit dem Verlauf, für die Karte „Statistics graph“.
            attrs["statistic_id"] = eeg_statistic_id(history.key, self._metric)
        return attrs


class DailyShareSensor(DailySensor):
    """Anteil aus der EEG am Verbrauch des letzten vollständigen Tages, in Prozent."""

    _attr_device_class = None
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:percent-circle-outline"

    def __init__(self, coordinator, scope: str) -> None:
        super().__init__(coordinator, scope, "eeg_share", "eegShare")

    @property
    def native_value(self) -> float | None:
        share = (self._day() or {}).get("eegShare")
        # Ohne Verbrauch liefert die API null: dann „unbekannt“, nicht 0.
        return round(float(share) * 100, 2) if isinstance(share, (int, float)) else None


class _ForecastEntity(GruenLichtEntity):
    @property
    def available(self) -> bool:
        forecast = self.coordinator.forecast
        return bool(forecast and forecast.valid())


def _point(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "start": p["_start"].isoformat(),
        "surplus_kw": p.get("surplusKw"),
        "production_kw": p.get("productionKw"),
        "consumption_kw": p.get("consumptionKw"),
    }


class SurplusSensor(_ForecastEntity, SensorEntity):
    """„EEG-Überschuss“: erwarteter Überschuss der ganzen EEG in der laufenden Viertelstunde."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_suggested_display_precision = 1
    # Die Vorschau bis übermorgen ist für die Datenbank zu groß und ändert sich laufend.
    _unrecorded_attributes = frozenset({"forecast"})

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "eeg_surplus")

    @property
    def native_value(self) -> float | None:
        point = self.coordinator.forecast.current() if self.coordinator.forecast else None
        value = (point or {}).get("surplusKw")
        return float(value) if isinstance(value, (int, float)) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        forecast = self.coordinator.forecast
        if forecast is None or not forecast.valid():
            return {}
        point = forecast.current() or {}
        return {
            "production_kw": point.get("productionKw"),
            "consumption_kw": point.get("consumptionKw"),
            "method": point.get("method"),
            "source": point.get("source"),
            "generated_at": (forecast.data or {}).get("generatedAt"),
            "until": (forecast.data or {}).get("until"),
            "forecast": [_point(p) for p in forecast.points()],
        }


class NextSurplusWindowSensor(_ForecastEntity, SensorEntity):
    """„Nächstes Überschuss-Fenster“: Beginn des nächsten Fensters über der Schwelle (auch das laufende)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "next_surplus_window")

    def _window(self) -> dict[str, Any] | None:
        forecast = self.coordinator.forecast
        return forecast.next_window(threshold_kw(self.coordinator)) if forecast else None

    @property
    def native_value(self):
        window = self._window()
        return window["start"] if window else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        window = self._window()
        attrs: dict[str, Any] = {"threshold_kw": threshold_kw(self.coordinator)}
        if window:
            attrs.update(end=window["end"].isoformat(), expected_kw=window["expected_kw"])
        return attrs
