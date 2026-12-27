"""Настройка: вид значений, одна запись на объект сервиса."""

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sdm_docs.config_flow import clean_url
from custom_components.sdm_docs.const import DOMAIN

TOKEN = "dh_0123456789ab." + "A" * 43
GOOD = {"url": "https://docs.example.org/", "object": "home", "token": "Bearer " + TOKEN}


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


async def test_create_entry(hass: HomeAssistant) -> None:
    result = await _start(hass, GOOD)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # «Bearer » снят, адрес без пути
    assert result["data"] == {"url": "https://docs.example.org", "object": "home", "token": TOKEN}


async def test_errors(hass: HomeAssistant) -> None:
    for field, value, error in (
        ("url", "http://docs.example.org", "bad_url"),
        ("object", "Дом", "bad_object"),
        ("token", "secret", "bad_token"),
    ):
        result = await _start(hass, {**GOOD, field: value})
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {field: error}


async def test_already_configured(hass: HomeAssistant) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id="https://docs.example.org/home").add_to_hass(hass)
    result = await _start(hass, GOOD)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
