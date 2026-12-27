"""Когда последний раз ушли состав и статусы — видно поломку на стороне HA."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SdmDocsEntry
from .entity import SdmDocsEntity


async def async_setup_entry(hass: HomeAssistant, entry: SdmDocsEntry, add: AddEntitiesCallback) -> None:
    m = entry.runtime_data
    add([LastSent(m, "last_registry"), LastSent(m, "last_report")])


class LastSent(SdmDocsEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        return getattr(self.manager, self._attr_translation_key or "")
