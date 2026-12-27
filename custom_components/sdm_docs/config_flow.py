"""Настройка из интерфейса HA.

- Запись: адрес сервиса (только https; http — лишь localhost), объект, токен (`docs ha-token`). Проверка — пробный
  пустой снимок статусов: состав так не шлётся (у него предел раз в минуту, а пустой состав затёр бы прежний).
- Параметры: исключённые зоны, обратный режим (только с ярлыком «В документации»), топик Zigbee2MQTT.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import DocsClient
from .const import (
    CONF_OBJECT,
    CONF_TOKEN,
    CONF_URL,
    DEFAULT_Z2M_TOPIC,
    DOMAIN,
    OBJECT_RE,
    OPT_EXCLUDED_AREAS,
    OPT_ONLY_LABELED,
    OPT_Z2M_TOPIC,
    TOKEN_RE,
)

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): str,
        vol.Required(CONF_OBJECT): str,
        vol.Required(CONF_TOKEN): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
    }
)


def clean_url(url: str) -> str | None:
    """Адрес сервиса: только https (http — лишь localhost), без пути, запроса и логина."""
    u = urlsplit(url.strip())
    if not u.hostname or u.username or u.password:
        return None
    local = u.hostname in ("localhost", "127.0.0.1")
    if u.scheme != "https" and not (u.scheme == "http" and local):
        return None
    try:
        port = f":{u.port}" if u.port else ""
    except ValueError:
        return None
    return f"{u.scheme}://{u.hostname}{port}"


class SdmDocsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Одна запись на объект сервиса."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SdmDocsOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = clean_url(user_input[CONF_URL])
            obj = user_input[CONF_OBJECT].strip()
            token = user_input[CONF_TOKEN].strip().removeprefix("Bearer ").strip()
            if url is None:
                errors[CONF_URL] = "bad_url"
            elif not re.match(OBJECT_RE, obj):
                errors[CONF_OBJECT] = "bad_object"
            elif not re.match(TOKEN_RE, token):
                errors[CONF_TOKEN] = "bad_token"
            else:
                await self.async_set_unique_id(f"{url}/{obj}")
                self._abort_if_unique_id_configured()
                r = await DocsClient(async_get_clientsession(self.hass), url, obj, token).report({})
                if r.status == 0:
                    errors["base"] = "cannot_connect"
                elif r.status == 401:
                    errors[CONF_TOKEN] = "invalid_auth"
                elif r.status == 403:
                    errors["base"] = "forbidden"
                elif not r.ok and r.status != 429:
                    errors["base"] = "unknown"
                else:
                    return self.async_create_entry(
                        title=f"{obj} — {urlsplit(url).hostname}",
                        data={CONF_URL: url, CONF_OBJECT: obj, CONF_TOKEN: token},
                    )
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)


class SdmDocsOptionsFlow(OptionsFlow):
    """Что передавать: зоны, обратный режим ярлыков, топик Zigbee2MQTT."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={
                    OPT_EXCLUDED_AREAS: list(user_input.get(OPT_EXCLUDED_AREAS) or []),
                    OPT_ONLY_LABELED: bool(user_input.get(OPT_ONLY_LABELED, False)),
                    OPT_Z2M_TOPIC: (user_input.get(OPT_Z2M_TOPIC) or "").strip().strip("/"),
                }
            )
        o = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(OPT_EXCLUDED_AREAS, default=list(o.get(OPT_EXCLUDED_AREAS) or [])): selector.AreaSelector(
                    selector.AreaSelectorConfig(multiple=True)
                ),
                vol.Optional(OPT_ONLY_LABELED, default=bool(o.get(OPT_ONLY_LABELED, False))): selector.BooleanSelector(),
                vol.Optional(OPT_Z2M_TOPIC, description={"suggested_value": o.get(OPT_Z2M_TOPIC, DEFAULT_Z2M_TOPIC)}): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
