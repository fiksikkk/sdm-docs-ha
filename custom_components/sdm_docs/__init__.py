"""Документация объекта (sdm-docs): HA сам шлёт в сервис состав и статусы выбранных устройств.

У сервиса нет ни токена HA, ни пути в HA — интеграция только отправляет. Проект — network-docs,
design/ha-integration.md. Каркас: отправка состава и статусов — задача И2.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Запись настроена: отправка — в И2."""
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Запись выгружена: подписок пока нет."""
    return True
