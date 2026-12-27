"""Настройка: вид значений, пробная отправка, одна запись на объект, параметры выбора."""

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sdm_docs.config_flow import clean_url
from custom_components.sdm_docs.const import DOMAIN

from .common import REGISTRY, REPORT, TOKEN, URL, entry

GOOD = {"url": URL + "/", "object": "home", "token": "Bearer " + TOKEN}


def test_clean_url() -> None:
    assert clean_url("https://docs.example.org/путь?x=1#y") == "https://docs.example.org"
    assert clean_url("https://docs.example.org:8443") == "https://docs.example.org:8443"
    assert clean_url("http://localhost:3000") == "http://localhost:3000"
    assert clean_url("http://docs.example.org") is None
    assert clean_url("https://user:pass@docs.example.org") is None
    assert clean_url("ftp://docs.example.org") is None
    assert clean_url("docs.example.org") is None


async def _start(hass: HomeAssistant, data: dict) -> dict:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_create_entry(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.post(REPORT, json={"accepted": 0, "rejected": []})
    aioclient_mock.post(REGISTRY, json={})
    result = await _start(hass, GOOD)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # «Bearer » снят, адрес без пути
    assert result["data"] == {"url": URL, "object": "home", "token": TOKEN}
    # проверка — пустым снимком статусов, не составом
    first = aioclient_mock.mock_calls[0]
    assert str(first[1]) == REPORT and first[2] == b'{"schema":1,"states":{}}'


async def test_errors(hass: HomeAssistant, aioclient_mock) -> None:
    for field, value, error in (
        ("url", "http://docs.example.org", "bad_url"),
        ("object", "Дом", "bad_object"),
        ("token", "secret", "bad_token"),
    ):
        result = await _start(hass, {**GOOD, field: value})
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {field: error}


async def test_service_errors(hass: HomeAssistant, aioclient_mock) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    for status, key, error in ((401, "token", "invalid_auth"), (403, "base", "forbidden"), (500, "base", "unknown")):
        aioclient_mock.clear_requests()
        aioclient_mock.post(REPORT, status=status, json={"error": "x", "message": "x"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], GOOD)
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {key: error}


async def test_cannot_connect(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.post(REPORT, exc=TimeoutError())
    result = await _start(hass, GOOD)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_already_configured(hass: HomeAssistant) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id=f"{URL}/home").add_to_hass(hass)
    result = await _start(hass, GOOD)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.post(REPORT, json={"accepted": 0, "rejected": []})
    aioclient_mock.post(REGISTRY, json={})
    e = entry()
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(e.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"excluded_areas": ["spalnia"], "only_labeled": True, "z2m_topic": "/z2m/"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(e.options) == {"excluded_areas": ["spalnia"], "only_labeled": True, "z2m_topic": "z2m"}
