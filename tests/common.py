"""Общее для тестов: запись, ответы сервиса, дом в реестрах (по образцу фикстуры договора)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sdm_docs.const import DOMAIN

URL = "https://docs.example.org"
TOKEN = "dh_0123456789ab." + "A" * 43
DATA = {"url": URL, "object": "home", "token": TOKEN}
REPORT = f"{URL}/api/home/ha/report"
REGISTRY = f"{URL}/api/home/ha/registry"
CONTRACT = Path(__file__).parent / "contract"
SCHEMA = json.loads((CONTRACT / "ha-dump.schema.json").read_text(encoding="utf-8"))


def check_contract(dump: dict[str, Any]) -> None:
    """Выгрузка проходит схему сервиса (копия network-docs/packages/docs-model/schema/ha-dump.schema.json)."""
    jsonschema.Draft202012Validator(SCHEMA).validate(dump)


def entry(options: dict[str, Any] | None = None) -> MockConfigEntry:
    return MockConfigEntry(domain=DOMAIN, data=dict(DATA), options=options or {}, unique_id=f"{URL}/home")


def build_home(hass: HomeAssistant) -> dict[str, Any]:
    """Дом: этаж, кухня, спальня, гараж; датчик протечки Zigbee, телевизор, реле, лампа, служба, отключённое."""
    floor = fr.async_get(hass).async_create("1 этаж", level=1)
    areas = ar.async_get(hass)
    kitchen = areas.async_create("Кухня", floor_id=floor.floor_id)
    bedroom = areas.async_create("Спальня")
    garage = areas.async_create("Гараж")
    mqtt_e, tv_e, shelly_e, wled_e, sun_e = (MockConfigEntry(domain=d) for d in ("mqtt", "webostv", "shelly", "wled", "sun"))
    for e in (mqtt_e, tv_e, shelly_e, wled_e, sun_e):
        e.add_to_hass(hass)
    devs = dr.async_get(hass)
    ents = er.async_get(hass)
    leak = devs.async_get_or_create(config_entry_id=mqtt_e.entry_id, identifiers={("mqtt", "zigbee2mqtt_0xa4c1380000000002")},
                                    name="0xa4c1380000000002", manufacturer="Tuya", model="Water leak sensor")
    devs.async_update_device(leak.id, name_by_user="Датчик протечки", area_id=kitchen.id)
    tv = devs.async_get_or_create(config_entry_id=tv_e.entry_id, identifiers={("webostv", "tv-1")},
                                  connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:00:00:10")},
                                  name="LG webOS TV", manufacturer="LG", model="OLED55",
                                  configuration_url="http://admin:secret@10.0.20.10/setup?token=abc#x")
    relay = devs.async_get_or_create(config_entry_id=shelly_e.entry_id, identifiers={("shelly", "relay-1")},
                                     name="Реле Гараж Свет", manufacturer="Shelly", model="Plus 1")
    devs.async_update_device(relay.id, area_id=garage.id)
    lamp = devs.async_get_or_create(config_entry_id=wled_e.entry_id, identifiers={("wled", "lamp")}, name="Лампа")
    devs.async_update_device(lamp.id, area_id=bedroom.id)
    sun = devs.async_get_or_create(config_entry_id=sun_e.entry_id, identifiers={("sun", "s")}, name="Sun",
                                   entry_type=dr.DeviceEntryType.SERVICE)
    off = devs.async_get_or_create(config_entry_id=shelly_e.entry_id, identifiers={("shelly", "old")}, name="Старое реле")
    devs.async_update_device(off.id, disabled_by=dr.DeviceEntryDisabler.USER)

    def ent(domain: str, platform: str, uid: str, device: Any, object_id: str, cls: str | None = None, **kw: Any) -> str:
        return ents.async_get_or_create(domain, platform, uid, device_id=device.id, suggested_object_id=object_id,
                                        original_device_class=cls, **kw).entity_id

    ids = {
        "leak_battery": ent("sensor", "mqtt", "leak-bat", leak, "datchik_protechki_battery", "battery"),
        "leak_water": ent("binary_sensor", "mqtt", "leak-water", leak, "datchik_protechki_water_leak", "moisture"),
        "tv_e": ent("media_player", "webostv", "tv", tv, "televizor", "tv"),
        "relay_e": ent("switch", "shelly", "relay", relay, "rele_garazh_svet"),
        # здоровье по device_class, хотя id переименован
        "relay_online": ent("binary_sensor", "shelly", "relay-cloud", relay, "rele_oblako", "connectivity"),
        "lamp_e": ent("light", "wled", "lamp", lamp, "lampa"),
        "sun_e": ent("sensor", "sun", "sun", sun, "sun_next_dawn", "timestamp"),
    }
    hass.states.async_set(ids["tv_e"], "on", {"ip_address": "10.0.20.10"})
    hass.states.async_set(ids["leak_battery"], "87")
    hass.states.async_set(ids["leak_water"], "off")
    hass.states.async_set(ids["relay_online"], "on")
    return {"kitchen": kitchen.id, "bedroom": bedroom.id, "garage": garage.id, "leak": leak.id, "tv": tv.id,
            "relay": relay.id, "lamp": lamp.id, "sun": sun.id, "off": off.id, **ids}
