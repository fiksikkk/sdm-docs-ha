"""Zigbee2MQTT через MQTT HA: устройства и сведения о сети — в составе; карта сети — по кнопке и раз в сутки."""

from __future__ import annotations

import json
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message, async_fire_time_changed

from .common import REGISTRY, REPORT, build_home, check_contract, entry

C, LEAK, OTHER = "0x00124b0000000001", "0xa4c1380000000002", "0xa4c1380000000009"
REQUEST = ("zigbee2mqtt/bridge/request/networkmap", json.dumps({"type": "raw", "routes": False}), 0, False)


async def test_z2m_in_dump(hass: HomeAssistant, mqtt_mock, aioclient_mock) -> None:
    build_home(hass)
    aioclient_mock.post(REPORT, json={"accepted": 0, "rejected": []})
    aioclient_mock.post(REGISTRY, json={})
    e = entry()
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    # при старте — запрос карты сети
    mqtt_mock.async_publish.assert_any_call(*REQUEST)
    devices = [
        {"ieee_address": C, "type": "Coordinator"},
        {"ieee_address": LEAK, "friendly_name": "Датчик протечки", "type": "EndDevice", "power_source": "Battery",
         "definition": {"vendor": "Tuya", "model": "TS0207", "exposes": [{"type": "binary"}]}},
        {"ieee_address": OTHER, "friendly_name": "Не в HA", "type": "Router"},
    ]
    async_fire_mqtt_message(hass, "zigbee2mqtt/bridge/devices", json.dumps(devices))
    async_fire_mqtt_message(hass, "zigbee2mqtt/bridge/info", json.dumps(
        {"coordinator": {"ieee_address": C, "type": "zStack3x0", "meta": {"revision": 1}},
         "network": {"pan_id": 6754, "extended_pan_id": "0xdd", "channel": 15},
         "config": {"serial": {"port": "tcp://10.0.20.2:6638"}, "mqtt": {"password": "secret"}}}))
    netmap = {"status": "ok", "data": {"value": {"links": [
        {"source": {"ieeeAddr": LEAK}, "target": {"ieeeAddr": C}, "relationship": 1},
        {"source": {"ieeeAddr": OTHER}, "target": {"ieeeAddr": C}, "relationship": 1},
    ]}}}
    async_fire_mqtt_message(hass, "zigbee2mqtt/bridge/response/networkmap", json.dumps(netmap))
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    dumps = [json.loads(c[2]) for c in aioclient_mock.mock_calls if str(c[1]) == REGISTRY]
    z = dumps[-1]["z2m"]
    check_contract(dumps[-1])
    # только выбранные (устройство HA с этим IEEE) и координатор; лишние поля Z2M — нет
    assert [d["ieee_address"] for d in z["devices"]] == [C, LEAK]
    assert z["parents"] == {LEAK: C}
    assert z["network"] == {"pan_id": 6754, "extended_pan_id": "0xdd", "channel": 15}
    assert "secret" not in json.dumps(dumps[-1])


async def test_networkmap_button(hass: HomeAssistant, mqtt_mock, aioclient_mock) -> None:
    aioclient_mock.post(REPORT, json={"accepted": 0, "rejected": []})
    aioclient_mock.post(REGISTRY, json={})
    e = entry()
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    mqtt_mock.async_publish.reset_mock()
    button = er.async_get(hass).async_get_entity_id("button", "sdm_docs", f"{e.entry_id}_networkmap")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    mqtt_mock.async_publish.assert_called_once_with(*REQUEST)
