"""Выгрузка состава: договор сервиса, выбор устройств, чего не бывает никогда."""

from __future__ import annotations

import json
import os

import jsonschema
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr

from custom_components.sdm_docs.const import LABEL_EXCLUDE, LABEL_INCLUDE, OPT_EXCLUDED_AREAS, OPT_ONLY_LABELED
from custom_components.sdm_docs.dump import Z2M, clean_url, parents, z2m_section

from .common import CONTRACT, REGISTRY, REPORT, build_home, check_contract, entry


async def _setup(hass: HomeAssistant, aioclient_mock, options=None):
    aioclient_mock.post(REPORT, json={"accepted": 0, "rejected": []})
    aioclient_mock.post(REGISTRY, json={"at": 1, "generated": None, "changes": 0})
    e = entry(options)
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    return e.runtime_data


def test_contract_fixture_passes_schema() -> None:
    """Копии договора свежие и согласованы: фикстура сервиса проходит его схему."""
    check_contract(json.loads((CONTRACT / "ha-dump.json").read_text(encoding="utf-8")))
    with pytest.raises(jsonschema.ValidationError):
        check_contract({**json.loads((CONTRACT / "ha-dump.json").read_text(encoding="utf-8")), "person": []})


def test_clean_url() -> None:
    assert clean_url("http://admin:secret@10.0.20.10/setup?token=abc#x") == "http://10.0.20.10/setup"
    assert clean_url("https://h:8443") == "https://h:8443"
    assert clean_url("homeassistant://config/zha") is None
    assert clean_url(None) is None


async def test_dump_all_by_default(hass: HomeAssistant, aioclient_mock) -> None:
    ids = build_home(hass)
    m = await _setup(hass, aioclient_mock)
    dump = m.build()
    check_contract(dump)
    if os.environ.get("SDM_DUMP_OUT"):
        # для сверки со схемой zod сервиса (network-docs): та же выгрузка — в файл
        with open(os.environ["SDM_DUMP_OUT"], "w", encoding="utf-8") as f:
            json.dump(dump, f, ensure_ascii=False)
    names = {d["id"]: d.get("name_by_user") or d.get("name") for d in dump["devices"]}
    # служба и отключённое — не устройства
    assert set(names) == {ids["leak"], ids["tv"], ids["relay"], ids["lamp"]}
    tv = next(d for d in dump["devices"] if d["id"] == ids["tv"])
    assert tv["configuration_url"] == "http://10.0.20.10/setup", "без логина, запроса и фрагмента"
    assert tv["connections"] == [["mac", "aa:bb:cc:00:00:10"]]
    assert dump["entity_net"] == [{"entity_id": ids["tv_e"], "ip": "10.0.20.10"}]
    assert {a["name"] for a in dump["areas"]} == {"Кухня", "Спальня", "Гараж"}
    assert dump["floors"][0]["level"] == 1
    # только домены, без заголовков; только тех интеграций, чьи устройства ушли
    assert sorted(e["domain"] for e in dump["config_entries"]) == ["mqtt", "shelly", "webostv", "wled"]
    assert all(set(e) == {"entry_id", "domain"} for e in dump["config_entries"])
    text = json.dumps(dump, ensure_ascii=False)
    for never in ("person", "latitude", "secret", "token=", "Sun"):
        assert never not in text
    assert ids["sun"] not in text and ids["sun_e"] not in text


async def test_exclude_label_and_area(hass: HomeAssistant, aioclient_mock) -> None:
    ids = build_home(hass)
    m = await _setup(hass, aioclient_mock, {OPT_EXCLUDED_AREAS: [ids["bedroom"]]})
    label = lr.async_get(hass).async_get_label_by_name(LABEL_EXCLUDE)
    assert label, "ярлык создан интеграцией"
    dr.async_get(hass).async_update_device(ids["tv"], labels={label.label_id})
    dump = m.build()
    check_contract(dump)
    sent = {d["id"] for d in dump["devices"]}
    assert ids["tv"] not in sent, "ярлык «Не в документации»"
    assert ids["lamp"] not in sent, "исключённая зона"
    assert {ids["leak"], ids["relay"]} <= sent
    text = json.dumps(dump, ensure_ascii=False)
    for gone in (ids["tv"], ids["lamp"], "10.0.20.10", "Спальня"):
        assert gone not in text, gone
    # и статусы — только выбранных: исключили реле ярлыком — его «на связи» больше не уходит
    assert ids["relay_online"] in m._tracked
    dr.async_get(hass).async_update_device(ids["relay"], labels={label.label_id})
    await hass.async_block_till_done()
    assert ids["relay_online"] not in m._tracked
    assert ids["relay_online"] not in m.states()


async def test_only_labeled(hass: HomeAssistant, aioclient_mock) -> None:
    ids = build_home(hass)
    m = await _setup(hass, aioclient_mock, {OPT_ONLY_LABELED: True})
    assert m.build()["devices"] == []
    label = lr.async_get(hass).async_get_label_by_name(LABEL_INCLUDE)
    dr.async_get(hass).async_update_device(ids["relay"], labels={label.label_id})
    dump = m.build()
    assert [d["id"] for d in dump["devices"]] == [ids["relay"]]
    assert [e["entity_id"] for e in dump["entities"]] == sorted([ids["relay_e"], ids["relay_online"]])


async def test_health_entities(hass: HomeAssistant, aioclient_mock) -> None:
    ids = build_home(hass)
    m = await _setup(hass, aioclient_mock)
    # батарея, «на связи» по device_class; протечка, переключатель, телевизор, служба — нет
    assert m._tracked == sorted([ids["leak_battery"], ids["relay_online"]])
    assert m.states() == {ids["leak_battery"]: "87", ids["relay_online"]: "on"}


def test_parents_and_z2m_section() -> None:
    c, a, b = "0x00124b0000000001", "0xa4c1380000000002", "0xa4c1380000000003"
    netmap = {"links": [
        {"source": {"ieeeAddr": a}, "target": {"ieeeAddr": c}, "relationship": 1},
        {"source": {"ieeeAddr": c}, "target": {"ieeeAddr": b}, "relationship": 0},
        {"source": {"ieeeAddr": a}, "target": {"ieeeAddr": b}, "relationship": 2},
    ]}
    assert parents(netmap) == {a: c, b: c}
    z = Z2M(
        devices=[{"ieee_address": c, "type": "Coordinator"},
                 {"ieee_address": a, "friendly_name": "Протечка", "type": "EndDevice", "definition": {"vendor": "Tuya", "model": "TS0207"}},
                 {"ieee_address": b, "friendly_name": "Чужое", "type": "EndDevice"}],
        info={"coordinator": {"ieee_address": c, "type": "zStack3x0"}, "network": {"pan_id": 6754, "channel": 15},
              "config": {"serial": {"port": "tcp://10.0.20.2:6638"}}},
        parents=parents(netmap),
    )
    s = z2m_section(z, {a})
    # невыбранное устройство Zigbee — не уходит, ни само, ни в родителях
    assert [d["ieee_address"] for d in s["devices"]] == [c, a]
    assert s["devices"][1] == {"ieee_address": a, "friendly_name": "Протечка", "type": "EndDevice", "vendor": "Tuya", "model": "TS0207"}
    assert s["parents"] == {a: c}
    assert s["port"] == "tcp://10.0.20.2:6638"
    assert z2m_section(Z2M(), {a}) is None
