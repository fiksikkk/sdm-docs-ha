"""Постоянные интеграции sdm_docs."""

DOMAIN = "sdm_docs"

CONF_URL = "url"
CONF_OBJECT = "object"
CONF_TOKEN = "token"

# Токен сервиса: «dh_<12 hex>.<43 base64url>» (docs ha-token)
TOKEN_RE = r"^dh_[0-9a-f]{12}\.[A-Za-z0-9_-]{43}$"
# Объект сервиса: латиница, цифры, дефис
OBJECT_RE = r"^[a-z0-9][a-z0-9-]*$"
