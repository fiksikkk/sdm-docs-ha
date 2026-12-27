"""Сущности здоровья выбранных устройств — что уходит в статусы (network-docs, design/monitoring.md).

Только `sensor` и `binary_sensor`: доступность, «на связи», батарея, качество связи, последнее появление, IP. По
`device_class` (у HA он есть) и по окончанию id — как отбирает сервис (`haHealth.ts`): сервис принимает сущности из
модели по окончанию id, а `device_class` ловит переименованные. Лишнее сервис не сохраняет и перечисляет в ответе.
Двери, движение, охрана, присутствие, камеры — не здоровье: не уходят.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

HEALTH_RE = re.compile(
    r"^(sensor|binary_sensor)\.[a-z0-9_]+?_(battery|battery_low|linkquality|link_quality|last_seen|rssi|"
    r"signal_strength|wifi_signal|wifi_strength|connection_state|connectivity|connected|online|ip|ip_address)(_\d+)?$"
)
CLASSES = {"binary_sensor": {"connectivity", "battery"}, "sensor": {"battery", "signal_strength"}}
# Battery Notes — производная: недоступной вместе с устройством не становится
SKIP_PLATFORMS = {"battery_notes"}


def _cls(e: Any) -> str | None:
    v = e.device_class or e.original_device_class
    return str(getattr(v, "value", v)) if v else None


def is_health(e: Any) -> bool:
    domain = e.entity_id.split(".", 1)[0]
    if domain not in CLASSES or e.platform in SKIP_PLATFORMS or e.entity_id.endswith("_battery_plus"):
        return False
    if HEALTH_RE.match(e.entity_id):
        return True
    cls = _cls(e)
    if cls in CLASSES[domain]:
        return True
    # последнее появление: время с «last_seen» в id сущности или исходном имени
    return domain == "sensor" and cls == "timestamp" and "last_seen" in f"{e.entity_id} {e.original_name or ''}".lower()


def health_entities(entities: Iterable[Any], device_ids: set[str]) -> list[str]:
    """Сущности здоровья выбранных устройств, по порядку."""
    return sorted(e.entity_id for e in entities if e.device_id in device_ids and not e.disabled_by and is_health(e))
