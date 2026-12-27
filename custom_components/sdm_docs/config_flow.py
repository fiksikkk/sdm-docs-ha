"""Настройка из интерфейса HA: адрес сервиса, объект, токен.

Проверка связи с сервисом (пробная отправка) — в И2; здесь — только вид значений.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import CONF_OBJECT, CONF_TOKEN, CONF_URL, DOMAIN, OBJECT_RE, TOKEN_RE

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): str,
        vol.Required(CONF_OBJECT): str,
        vol.Required(CONF_TOKEN): str,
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
    port = f":{u.port}" if u.port else ""
    return f"{u.scheme}://{u.hostname}{port}"


class SdmDocsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Одна запись на объект сервиса."""

    VERSION = 1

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
                return self.async_create_entry(
                    title=f"{obj} — {urlsplit(url).hostname}",
                    data={CONF_URL: url, CONF_OBJECT: obj, CONF_TOKEN: token},
                )
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)
