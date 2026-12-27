"""Выгрузка состава — по договору сервиса (network-docs, packages/docs-model/schema/ha-dump.schema.json).

Поля — как `normalize` импортёра `importers/ha.py`: пустые значения не шлются, адрес настройки — без логина, запроса и
фрагмента. Никогда не уходят: люди (`person`), зоны с координатами (`zone`), пользователи HA, заголовки записей
интеграций, состояния сущностей (кроме IP и MAC из атрибутов). Невыбранное устройство (ярлык, зона) не уходит вовсе —
ни само, ни его сущности, ни его устройство Zigbee2MQTT.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

IPV4 = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$")
MAC = re.compile(r"^[0-9a-fA-F]{2}([:-][0-9a-fA-F]{2}){5}$")
NET_ATTRS = {"ip": "ip", "ip_address": "ip", "host": "ip", "mac": "mac", "mac_address": "mac"}
Z2M_IEEE = re.compile(r"^zigbee2mqtt_(0x[0-9a-f]{16})$")


def clean_url(url: Any) -> str | None:
    """Адрес настройки без логина, пароля, запроса и фрагмента (там бывают токены) — как `clean_url` импортёра."""
    if not url:
        return None
    u = urlsplit(str(url))
    if u.scheme not in ("http", "https") or not u.hostname:
        return None
    try:
        port = u.port
    except ValueError:
        return None
    host = u.hostname + (f":{port}" if port else "")
    path = u.path if not re.search(r"\s", u.path) else ""
    return urlunsplit((u.scheme, host, path, "", ""))


def _val(v: Any) -> Any:
    """Перечисление HA (`DeviceEntryType`, `RegistryEntryDisabler`) — его значение; прочее — как есть."""
    return getattr(v, "value", v)


def _pick(obj: Any, fields: Iterable[str]) -> dict[str, Any]:
    out = {}
    for f in fields:
        v = _val(getattr(obj, f, None))
        if v not in (None, "", []):
            out[f] = v if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)
    return out


def _pairs(items: Iterable[Iterable[Any]]) -> list[list[str]]:
    return sorted([[str(x) for x in p] for p in items if len(tuple(p)) == 2])


DEVICE_FIELDS = ("id", "name", "name_by_user", "manufacturer", "model", "model_id", "sw_version", "hw_version",
                 "area_id", "via_device_id", "entry_type", "disabled_by")
ENTITY_FIELDS = ("entity_id", "device_id", "area_id", "platform", "disabled_by", "hidden_by", "entity_category",
                 "device_class", "original_device_class", "name", "original_name")


@dataclass
class Selection:
    """Что передавать: ярлыки (id) и исключённые зоны из настроек."""

    exclude_label: str | None
    include_label: str | None
    only_labeled: bool = False
    excluded_areas: frozenset[str] = field(default_factory=frozenset)


def device_area(device: Any, entities: list[Any]) -> str | None:
    """Зона устройства; нет своей — общая зона его сущностей (как импортёр)."""
    if device.area_id:
        return device.area_id
    areas = {e.area_id for e in entities}
    return areas.pop() if len(areas) == 1 else None


def selected_devices(devices: Iterable[Any], ents_of: Mapping[str, list[Any]], sel: Selection) -> list[Any]:
    """Выбранные устройства: не служебные, не отключённые, по ярлыкам и зонам."""
    out = []
    for d in devices:
        if _val(d.entry_type) == "service" or d.disabled_by:
            continue
        labels = set(d.labels or ())
        if sel.only_labeled:
            if not sel.include_label or sel.include_label not in labels:
                continue
        elif sel.exclude_label and sel.exclude_label in labels:
            continue
        if device_area(d, ents_of.get(d.id, [])) in sel.excluded_areas:
            continue
        out.append(d)
    return out


def ieee_of(device: Any) -> str | None:
    for dom, ident, *_ in device.identifiers or ():
        m = Z2M_IEEE.match(str(ident)) if dom == "mqtt" else None
        if m:
            return m.group(1)
    return None


def parents(networkmap: Mapping[str, Any] | None) -> dict[str, str]:
    """Карта сети Zigbee2MQTT (raw) → {ieee ребёнка: ieee родителя} — как `parents` импортёра."""
    found: dict[str, set[str]] = {}
    for link in (networkmap or {}).get("links") or []:
        s = (link.get("source") or {}).get("ieeeAddr")
        t = (link.get("target") or {}).get("ieeeAddr")
        rel = link.get("relationship")
        if not s or not t:
            continue
        child, parent = (s, t) if rel == 1 else (t, s) if rel == 0 else (None, None)
        if child:
            found.setdefault(child, set()).add(parent)
    return {c: sorted(p)[0] for c, p in sorted(found.items())}


@dataclass
class Z2M:
    """Последнее из MQTT Zigbee2MQTT: `bridge/devices`, `bridge/info`, ответ карты сети."""

    devices: list[dict[str, Any]] | None = None
    info: dict[str, Any] | None = None
    parents: dict[str, str] | None = None


def z2m_section(z: Z2M, ieees: set[str]) -> dict[str, Any] | None:
    """Раздел `z2m`: только устройства выбранных (по IEEE) и координатор — как `normalize` импортёра."""
    if not isinstance(z.devices, list):
        return None
    info = z.info or {}
    coord = info.get("coordinator") or {}
    network = info.get("network") or {}
    coord_ieee = coord.get("ieee_address")
    keep = ieees | ({coord_ieee} if coord_ieee else set())
    out: dict[str, Any] = {
        "coordinator": {k: coord[k] for k in ("ieee_address", "type") if coord.get(k) not in (None, "")},
        "network": {k: network[k] for k in ("pan_id", "extended_pan_id", "channel")
                    if isinstance(network.get(k), (int, str)) and not isinstance(network.get(k), bool)},
        "port": ((info.get("config") or {}).get("serial") or {}).get("port"),
    }
    devs = []
    for d in z.devices:
        if not isinstance(d, dict) or d.get("ieee_address") not in keep:
            continue
        rec = {k: d[k] for k in ("ieee_address", "friendly_name", "type", "model_id", "manufacturer", "power_source")
               if isinstance(d.get(k), str) and d.get(k)}
        definition = d.get("definition") or {}
        rec |= {k: definition[k] for k in ("vendor", "model") if isinstance(definition.get(k), str) and definition.get(k)}
        devs.append(rec)
    out["devices"] = sorted(devs, key=lambda x: x["ieee_address"])
    if z.parents is not None:
        out["parents"] = {c: p for c, p in z.parents.items() if c in keep and p in keep}
    if not isinstance(out["port"], str):
        out["port"] = None
    return {k: v for k, v in out.items() if v not in (None, {}, [])}


def build_dump(
    *,
    floors: Iterable[Any],
    areas: Iterable[Any],
    devices: Iterable[Any],
    entities: Iterable[Any],
    entries: Iterable[Any],
    states: Mapping[str, Any],
    z2m: Z2M,
    sel: Selection,
    generated: str,
    integration: str,
) -> dict[str, Any]:
    """Выгрузка состава выбранных устройств. `states` — `entity_id → State` (только атрибуты IP и MAC)."""
    ents_of: dict[str, list[Any]] = {}
    for e in entities:
        if e.device_id and not e.disabled_by:
            ents_of.setdefault(e.device_id, []).append(e)
    chosen = selected_devices(devices, ents_of, sel)
    chosen_ids = {d.id for d in chosen}
    out_devices = []
    for d in chosen:
        rec = _pick(d, DEVICE_FIELDS)
        url = clean_url(d.configuration_url)
        if url:
            rec["configuration_url"] = url
        rec["connections"] = _pairs(d.connections or ())
        rec["identifiers"] = _pairs(d.identifiers or ())
        rec["config_entries"] = sorted(str(c) for c in d.config_entries or ())
        out_devices.append(rec)
    out_entities = [_pick(e, ENTITY_FIELDS) for did in sorted(chosen_ids) for e in ents_of.get(did, [])]
    used = {c for d in out_devices for c in d["config_entries"]}
    net = []
    for e in out_entities:
        s = states.get(e["entity_id"])
        attrs = getattr(s, "attributes", None) or {}
        rec: dict[str, str] = {}
        for a, k in NET_ATTRS.items():
            v = attrs.get(a)
            if isinstance(v, str) and (IPV4.match(v) if k == "ip" else MAC.match(v)) and k not in rec:
                rec[k] = v.lower()
        if rec:
            net.append({"entity_id": e["entity_id"], **rec})
    dump: dict[str, Any] = {
        "generated": generated,
        "integration": integration,
        "floors": sorted((_pick(f, ("floor_id", "name", "level")) for f in floors), key=lambda f: f["floor_id"]),
        "areas": sorted(
            ({"area_id": a.id, "name": a.name, **({"floor_id": a.floor_id} if a.floor_id else {})}
             for a in areas if a.id not in sel.excluded_areas and a.name),
            key=lambda a: a["area_id"],
        ),
        "devices": sorted(out_devices, key=lambda d: d["id"]),
        "entities": sorted(out_entities, key=lambda e: e["entity_id"]),
        "config_entries": sorted(
            ({"entry_id": e.entry_id, "domain": e.domain} for e in entries if e.entry_id in used),
            key=lambda e: e["entry_id"],
        ),
        "entity_net": sorted(net, key=lambda s: s["entity_id"]),
    }
    z = z2m_section(z2m, {i for d in chosen if (i := ieee_of(d))})
    if z:
        dump["z2m"] = z
    return dump
