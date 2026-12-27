"""Когда что уходит в сервис: старт, пачка событий реестров, 429, перемены состояний, свои сущности."""

from __future__ import annotations

import json
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .common import REGISTRY, REPORT, TOKEN, build_home, check_contract, entry


def _calls(aioclient_mock, url: str) -> list[dict]:
    return [json.loads(c[2]) for c in aioclient_mock.mock_calls if str(c[1]) == url]


async def _setup(hass: HomeAssistant, aioclient_mock, registry_status: int = 200, headers=None):
    aioclient_mock.post(REPORT, json={"accepted": 1, "rejected": []})
    aioclient_mock.post(REGISTRY, status=registry_status, json={"at": 1, "generated": None, "changes": 0}, headers=headers)
    e = entry()
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    return e


def _connected(hass: HomeAssistant, e) -> object:
    eid = er.async_get(hass).async_get_entity_id("binary_sensor", "sdm_docs", f"{e.entry_id}_connected")
    return hass.states.get(eid)


async def _later(hass: HomeAssistant, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_start_sends_report_and_registry(hass: HomeAssistant, aioclient_mock) -> None:
    ids = build_home(hass)
    e = await _setup(hass, aioclient_mock)
    reports = _calls(aioclient_mock, REPORT)
    dumps = _calls(aioclient_mock, REGISTRY)
    assert reports == [{"schema": 1, "states": {ids["leak_battery"]: "87", ids["relay_online"]: "on"}}]
    assert len(dumps) == 1
    check_contract(dumps[0])
    auth = [c[3] for c in aioclient_mock.mock_calls][0]
    assert auth["Authorization"] == f"Bearer {TOKEN}"
    # свои сущности: связь есть, время отправки
    assert _connected(hass, e).state == "on"


async def test_registry_burst_one_send_after_quiet(hass: HomeAssistant, aioclient_mock) -> None:
    build_home(hass)
    await _setup(hass, aioclient_mock)
    before = len(_calls(aioclient_mock, REGISTRY))
    areas = ar.async_get(hass)
    for i in range(20):
        areas.async_create(f"Комната {i}")
        await _later(hass, 1)
    assert len(_calls(aioclient_mock, REGISTRY)) == before, "пачка ещё идёт"
    await _later(hass, 31)
    dumps = _calls(aioclient_mock, REGISTRY)
    assert len(dumps) == before + 1, "одна отправка на пачку"
    assert any(a["name"] == "Комната 19" for a in dumps[-1]["areas"])
    # не изменилось — не шлётся
    await hass.config_entries.async_entries("sdm_docs")[0].runtime_data.send_registry()
    assert len(_calls(aioclient_mock, REGISTRY)) == before + 1


async def test_429_retry_after(hass: HomeAssistant, aioclient_mock) -> None:
    build_home(hass)
    e = await _setup(hass, aioclient_mock, registry_status=429, headers={"Retry-After": "60"})
    assert len(_calls(aioclient_mock, REGISTRY)) == 1
    await _later(hass, 30)
    assert len(_calls(aioclient_mock, REGISTRY)) == 1
    await _later(hass, 62)
    assert len(_calls(aioclient_mock, REGISTRY)) == 2, "повтор после Retry-After"
    assert e.runtime_data.problem is None, "429 — не поломка"


async def test_forbidden_old_token(hass: HomeAssistant, aioclient_mock) -> None:
    build_home(hass)
    e = await _setup(hass, aioclient_mock, registry_status=403)
    assert "выдать заново" in (e.runtime_data.problem or "")
    state = _connected(hass, e)
    assert state.state == "off"
    assert "выдать заново" in state.attributes["problem"]


async def test_state_changes_batch(hass: HomeAssistant, aioclient_mock) -> None:
    ids = build_home(hass)
    await _setup(hass, aioclient_mock)
    n = len(_calls(aioclient_mock, REPORT))
    # число заряда — не повод (придёт раз в 10 мин)
    hass.states.async_set(ids["leak_battery"], "80")
    await _later(hass, 6)
    assert len(_calls(aioclient_mock, REPORT)) == n
    # стало недоступным и сменилось «на связи» — один снимок через 5 с
    hass.states.async_set(ids["leak_battery"], "unavailable")
    hass.states.async_set(ids["relay_online"], "off")
    await hass.async_block_till_done()
    assert len(_calls(aioclient_mock, REPORT)) == n
    await _later(hass, 6)
    reports = _calls(aioclient_mock, REPORT)
    assert len(reports) == n + 1
    assert reports[-1]["states"] == {ids["leak_battery"]: "unavailable", ids["relay_online"]: "off"}
    # раз в 10 мин — полный снимок
    await _later(hass, 601)
    assert len(_calls(aioclient_mock, REPORT)) == n + 2


async def test_unload(hass: HomeAssistant, aioclient_mock) -> None:
    build_home(hass)
    e = await _setup(hass, aioclient_mock)
    assert await hass.config_entries.async_unload(e.entry_id)
    n = len(aioclient_mock.mock_calls)
    ar.async_get(hass).async_create("После выгрузки")
    await _later(hass, 700)
    assert len(aioclient_mock.mock_calls) == n, "выгруженная запись ничего не шлёт"


async def test_forced_retry_stays_forced(hass: HomeAssistant, aioclient_mock) -> None:
    """Суточная (или по кнопке) отправка не прошла — повтор тоже принудительный, хоть состав и не менялся."""
    build_home(hass)
    e = await _setup(hass, aioclient_mock)
    n = len(_calls(aioclient_mock, REGISTRY))
    aioclient_mock.clear_requests()
    aioclient_mock.post(REPORT, json={"accepted": 0, "rejected": []})
    aioclient_mock.post(REGISTRY, status=502, json={})
    await e.runtime_data.send_registry(force=True)
    assert len(_calls(aioclient_mock, REGISTRY)) == 1
    aioclient_mock.clear_requests()
    aioclient_mock.post(REPORT, json={"accepted": 0, "rejected": []})
    aioclient_mock.post(REGISTRY, json={})
    await _later(hass, 301)
    assert len(_calls(aioclient_mock, REGISTRY)) == 1, "повтор ушёл, хотя состав тот же"
    assert n == 1


async def test_problem_of_registry_not_hidden_by_report(hass: HomeAssistant, aioclient_mock) -> None:
    """Состав отвергнут (старый токен), статусы идут — связь всё равно «нет», причина видна."""
    build_home(hass)
    e = await _setup(hass, aioclient_mock, registry_status=403)
    await e.runtime_data.send_report()
    assert _connected(hass, e).state == "off"
    assert "состав" in _connected(hass, e).attributes["problem"]
