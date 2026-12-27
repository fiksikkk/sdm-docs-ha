"""Постоянные интеграции sdm_docs."""

from datetime import timedelta

DOMAIN = "sdm_docs"
VERSION = "0.2.0"

CONF_URL = "url"
CONF_OBJECT = "object"
CONF_TOKEN = "token"
# хранятся в записи: id ярлыков, созданных интеграцией (переименовал ярлык — выбор не теряется)
CONF_LABELS = "labels"

OPT_EXCLUDED_AREAS = "excluded_areas"
OPT_ONLY_LABELED = "only_labeled"
OPT_Z2M_TOPIC = "z2m_topic"
DEFAULT_Z2M_TOPIC = "zigbee2mqtt"

LABEL_EXCLUDE = "Не в документации"
LABEL_INCLUDE = "В документации"

# Токен сервиса: «dh_<12 hex>.<43 base64url>» (docs ha-token)
TOKEN_RE = r"^dh_[0-9a-f]{12}\.[A-Za-z0-9_-]{43}$"
# Объект сервиса: латиница, цифры, дефис
OBJECT_RE = r"^[a-z0-9][a-z0-9-]*$"

# Состав: через столько после последнего события реестров — одна отправка на пачку
REGISTRY_DELAY = timedelta(seconds=30)
# Состав, даже если не менялся: сервис мог потерять (восстановление из копии)
REGISTRY_EVERY = timedelta(hours=24)
# Статусы: полный снимок раз в 10 мин и через 5 с после первой перемены пачки
REPORT_EVERY = timedelta(minutes=10)
REPORT_DELAY = timedelta(seconds=5)
# Не отправилось (сеть, 5xx) — повтор
RETRY_DELAY = timedelta(minutes=5)
# Карта сети Zigbee2MQTT: тяжёлый запрос — раз в сутки и кнопкой
NETWORKMAP_EVERY = timedelta(hours=24)

SIGNAL_UPDATED = f"{DOMAIN}_updated_{{}}"
