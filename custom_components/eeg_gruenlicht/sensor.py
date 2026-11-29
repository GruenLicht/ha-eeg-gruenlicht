"""Sensoren der Stufe 1: EEG, Mitgliedsnummer, Rolle, Zählpunkte, letzte Synchronisierung."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import GruenLichtEntity
from .profile import OPT_MEINE_ANGABEN, OPT_REPORT
from .results import NOT_ENABLED, STATUSES, WITHDRAWN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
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
