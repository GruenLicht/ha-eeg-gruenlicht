"""Verbindungsstatus zur EEG."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import GruenLichtEntity
from .sensor import threshold_kw


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [ConnectionSensor(coordinator)]
    if coordinator.forecast is not None:
        entities.append(SurplusNowSensor(coordinator))
    async_add_entities(entities)


class ConnectionSensor(GruenLichtEntity, BinarySensorEntity):
    """An = letzte Abfrage bei der EEG erfolgreich."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "connection")

    @property
    def available(self) -> bool:
        # Bleibt sichtbar und zeigt „getrennt", statt „nicht verfügbar".
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.last_update_success


class SurplusNowSensor(GruenLichtEntity, BinarySensorEntity):
    """„EEG-Überschuss jetzt“: an, wenn der erwartete Überschuss der EEG die Schwelle erreicht."""

    _attr_icon = "mdi:solar-power-variant"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "eeg_surplus_now")

    def _surplus(self) -> float | None:
        forecast = self.coordinator.forecast
        point = forecast.current() if forecast else None
        value = (point or {}).get("surplusKw")
        return float(value) if isinstance(value, (int, float)) else None

    @property
    def available(self) -> bool:
        forecast = self.coordinator.forecast
        return bool(forecast and forecast.valid() and self._surplus() is not None)

    @property
    def is_on(self) -> bool:
        surplus = self._surplus()
        return surplus is not None and surplus >= threshold_kw(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict:
        return {"threshold_kw": threshold_kw(self.coordinator), "surplus_kw": self._surplus()}
