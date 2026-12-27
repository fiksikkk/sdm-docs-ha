"""Кнопки: отправить состав сейчас; запросить карту сети Zigbee2MQTT (тяжёлый запрос, до 3 мин)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SdmDocsEntry
from .entity import SdmDocsEntity


async def async_setup_entry(hass: HomeAssistant, entry: SdmDocsEntry, add: AddEntitiesCallback) -> None:
    m = entry.runtime_data
    add([SendRegistry(m, "send_registry"), Networkmap(m, "networkmap")])


class SendRegistry(SdmDocsEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.manager.send_registry(force=True)


class Networkmap(SdmDocsEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.manager.request_networkmap()
