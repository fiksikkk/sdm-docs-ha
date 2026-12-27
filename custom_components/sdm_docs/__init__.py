"""Документация объекта (sdm-docs): HA сам шлёт в сервис состав и статусы выбранных устройств.

У сервиса нет ни токена HA, ни пути в HA — интеграция только отправляет. Проект — network-docs,
design/ha-integration.md.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .manager import Manager, ensure_labels

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]

type SdmDocsEntry = ConfigEntry[Manager]


async def async_setup_entry(hass: HomeAssistant, entry: SdmDocsEntry) -> bool:
    labels = await ensure_labels(hass, entry)
    manager = Manager(hass, entry, labels)
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await manager.async_start()
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SdmDocsEntry) -> bool:
    await entry.runtime_data.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _options_updated(hass: HomeAssistant, entry: SdmDocsEntry) -> None:
    """Выбор или топик поменялись — запись заново: подписки и состав по новым настройкам."""
    await hass.config_entries.async_reload(entry.entry_id)
