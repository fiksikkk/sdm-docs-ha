"""Связь с сервисом: последняя отправка прошла (или сервис попросил подождать). Причина — в атрибуте `problem`."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SdmDocsEntry
from .entity import SdmDocsEntity


async def async_setup_entry(hass: HomeAssistant, entry: SdmDocsEntry, add: AddEntitiesCallback) -> None:
    add([Connected(entry.runtime_data, "connected")])


class Connected(SdmDocsEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    @property
    def is_on(self) -> bool | None:
        return self.manager.connected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"problem": self.manager.problem}
