"""Работа записи: что и когда отправлять в сервис документации.

- **Состав** — при старте HA, через 30 с после последнего события реестров (устройства, сущности, зоны, этажи,
  ярлыки) и раз в сутки; не изменился — не шлётся (кроме суточной). 429 — повтор после `Retry-After`, сеть или
  5xx — через 5 мин.
- **Статусы** — полный снимок сущностей здоровья выбранных устройств: через 5 с после первой перемены пачки
  (стала или перестала быть недоступной; у бинарных — любая смена), раз в 10 мин и при старте HA.
- **Zigbee2MQTT** — подписка на `bridge/devices` и `bridge/info` (retained); карта сети — раз в сутки и кнопкой.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import mqtt
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .client import DocsClient, Sent
from .const import (
    CONF_LABELS,
    CONF_OBJECT,
    CONF_TOKEN,
    CONF_URL,
    DEFAULT_Z2M_TOPIC,
    DOMAIN,
    LABEL_EXCLUDE,
    LABEL_INCLUDE,
    NETWORKMAP_EVERY,
    OPT_EXCLUDED_AREAS,
    OPT_ONLY_LABELED,
    OPT_Z2M_TOPIC,
    REGISTRY_DELAY,
    REGISTRY_EVERY,
    REPORT_DELAY,
    REPORT_EVERY,
    RETRY_DELAY,
    SIGNAL_UPDATED,
    VERSION,
)
from .dump import Z2M, Selection, build_dump, parents, selected_devices
from .health import health_entities

_LOGGER = logging.getLogger(__name__)

REGISTRY_EVENTS = (
    dr.EVENT_DEVICE_REGISTRY_UPDATED,
    er.EVENT_ENTITY_REGISTRY_UPDATED,
    ar.EVENT_AREA_REGISTRY_UPDATED,
    fr.EVENT_FLOOR_REGISTRY_UPDATED,
    lr.EVENT_LABEL_REGISTRY_UPDATED,
)
GONE = ("unavailable", "unknown")


async def ensure_labels(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, str]:
    """Ярлыки «Не в документации» и «В документации»: найти (по id из записи, затем по имени) или создать."""
    reg = lr.async_get(hass)
    stored: dict[str, str] = dict(entry.data.get(CONF_LABELS) or {})
    out: dict[str, str] = {}
    for key, name, icon in (("exclude", LABEL_EXCLUDE, "mdi:file-hidden"), ("include", LABEL_INCLUDE, "mdi:file-document-check")):
        label = reg.async_get_label(stored[key]) if stored.get(key) else None
        label = label or reg.async_get_label_by_name(name) or reg.async_create(name, icon=icon)
        out[key] = label.label_id
    if out != stored:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LABELS: out})
    return out


class Manager:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, labels: dict[str, str]) -> None:
        self.hass = hass
        self.entry = entry
        self.labels = labels
        self.client = DocsClient(async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_OBJECT], entry.data[CONF_TOKEN])
        self.z2m = Z2M()
        self._unsub: list[CALLBACK_TYPE] = []
        self._registry_timer: CALLBACK_TYPE | None = None
        self._report_timer: CALLBACK_TYPE | None = None
        self._track: CALLBACK_TYPE | None = None
        self._tracked: list[str] = []
        self._sent_hash: str | None = None
        self._sent_at: datetime | None = None
        self._started = False
        self._stopped = False
        # повтор принудительной отправки (сутки, кнопка) — тоже принудительный: иначе «не изменилось» его съест
        self._force_pending = False
        # для своих сущностей (диагностика): итог по каждому виду отправки — поломку одного не стирает другой
        self.last_registry: datetime | None = None
        self.last_report: datetime | None = None
        self._problems: dict[str, str | None] = {}

    @property
    def connected(self) -> bool | None:
        if not self._problems:
            return None
        return all(p is None for p in self._problems.values())

    @property
    def problem(self) -> str | None:
        found = [p for p in self._problems.values() if p]
        return "; ".join(found) if found else None

    # ── Запуск и остановка ──

    async def async_start(self) -> None:
        for ev in REGISTRY_EVENTS:
            self._unsub.append(self.hass.bus.async_listen(ev, self._registry_changed))
        self._unsub.append(async_track_time_interval(self.hass, self._report_tick, REPORT_EVERY))
        self._unsub.append(async_track_time_interval(self.hass, self._registry_tick, REGISTRY_EVERY))
        self._unsub.append(async_at_started(self.hass, self._ha_started))
        # MQTT может подниматься долго (брокер недоступен): подписка — в фоне, настройку записи не держит
        self.entry.async_create_background_task(self.hass, self._subscribe_z2m(), f"{DOMAIN} zigbee2mqtt")

    async def async_stop(self) -> None:
        self._stopped = True
        for u in self._unsub:
            u()
        self._unsub.clear()
        for t in (self._registry_timer, self._report_timer, self._track):
            if t:
                t()
        self._registry_timer = self._report_timer = self._track = None

    async def _ha_started(self, _hass: HomeAssistant) -> None:
        self._started = True
        self._retrack()
        await self.send_report()
        await self.send_registry()

    # ── Выбор ──

    def selection(self) -> Selection:
        o = self.entry.options
        return Selection(
            exclude_label=self.labels.get("exclude"),
            include_label=self.labels.get("include"),
            only_labeled=bool(o.get(OPT_ONLY_LABELED, False)),
            excluded_areas=frozenset(o.get(OPT_EXCLUDED_AREAS) or ()),
        )

    def chosen_device_ids(self) -> set[str]:
        ents = er.async_get(self.hass).entities.values()
        ents_of: dict[str, list[Any]] = {}
        for e in ents:
            if e.device_id and not e.disabled_by:
                ents_of.setdefault(e.device_id, []).append(e)
        return {d.id for d in selected_devices(dr.async_get(self.hass).devices.values(), ents_of, self.selection())}

    def build(self) -> dict[str, Any]:
        return build_dump(
            floors=fr.async_get(self.hass).async_list_floors(),
            areas=ar.async_get(self.hass).async_list_areas(),
            devices=dr.async_get(self.hass).devices.values(),
            entities=er.async_get(self.hass).entities.values(),
            entries=self.hass.config_entries.async_entries(),
            states={s.entity_id: s for s in self.hass.states.async_all()},
            z2m=self.z2m,
            sel=self.selection(),
            generated=dt_util.now().replace(microsecond=0).isoformat(),
            integration=f"sdm_docs {VERSION}",
        )

    # ── Состав ──

    @callback
    def _registry_changed(self, _event: Event) -> None:
        self._retrack()
        self.schedule_registry(REGISTRY_DELAY)

    def schedule_registry(self, delay: timedelta) -> None:
        """Отправка состава через `delay` после последнего вызова (пачка событий — одна отправка)."""
        if self._stopped:
            return
        if self._registry_timer:
            self._registry_timer()
        self._registry_timer = async_call_later(self.hass, delay, self._registry_due)

    async def _registry_due(self, _now: datetime) -> None:
        self._registry_timer = None
        await self.send_registry(force=self._force_pending)

    async def _registry_tick(self, _now: datetime) -> None:
        await self.send_registry(force=True)

    async def send_registry(self, force: bool = False) -> Sent | None:
        dump = self.build()
        # время выгрузки в сравнение не входит: «не изменилось» — по составу
        digest = hashlib.sha256(json.dumps({k: v for k, v in dump.items() if k != "generated"}, sort_keys=True).encode()).hexdigest()
        if self._stopped or (not force and digest == self._sent_hash):
            return None
        r = await self.client.registry(dump)
        if self._stopped:
            return r
        if r.ok:
            self._sent_hash = digest
            self._force_pending = False
            self.last_registry = dt_util.utcnow()
        elif force:
            self._force_pending = True
        if r.status == 429:
            self.schedule_registry(timedelta(seconds=(r.retry_after or 60) + 1))
        elif r.status in (0, 500, 502, 503, 504):
            self.schedule_registry(RETRY_DELAY)
        self._result(r, "состав")
        return r

    # ── Статусы ──

    @callback
    def _retrack(self) -> None:
        """Сущности здоровья заново (реестр или выбор поменялись) и подписка на их перемены."""
        tracked = health_entities(er.async_get(self.hass).entities.values(), self.chosen_device_ids())
        if tracked == self._tracked and self._track:
            return
        self._tracked = tracked
        if self._track:
            self._track()
        self._track = async_track_state_change_event(self.hass, tracked, self._state_changed) if tracked else None

    @callback
    def _state_changed(self, event: Event) -> None:
        # при старте HA сущности восстанавливаются: полный снимок уйдёт, когда HA запустится
        if not self._started or self._stopped:
            return
        old, new = event.data.get("old_state"), event.data.get("new_state")
        was = old.state if old else "unknown"
        now = new.state if new else "unknown"
        availability = (was in GONE) != (now in GONE)
        binary = event.data["entity_id"].startswith("binary_sensor.") and was != now
        if (availability or binary) and not self._report_timer:
            # пачка перемен — один снимок через 5 с после первой
            self._report_timer = async_call_later(self.hass, REPORT_DELAY, self._report_due)

    async def _report_due(self, _now: datetime) -> None:
        self._report_timer = None
        await self.send_report()

    async def _report_tick(self, _now: datetime) -> None:
        if self._started:
            await self.send_report()

    def states(self) -> dict[str, str]:
        out = {}
        for e in self._tracked:
            s = self.hass.states.get(e)
            out[e] = s.state if s else "unknown"
        return out

    async def send_report(self) -> Sent | None:
        if self._stopped:
            return None
        r = await self.client.report(self.states())
        if self._stopped:
            return r
        if r.ok:
            self.last_report = dt_util.utcnow()
        self._result(r, "статусы")
        return r

    # ── Zigbee2MQTT ──

    def _topic(self) -> str:
        return (self.entry.options.get(OPT_Z2M_TOPIC, DEFAULT_Z2M_TOPIC) or "").strip().strip("/")

    async def _subscribe_z2m(self) -> None:
        try:
            await self._subscribe_z2m_now()
        except Exception:  # noqa: BLE001 — без Zigbee2MQTT состав и статусы всё равно уходят
            _LOGGER.exception("sdm_docs: подписка на Zigbee2MQTT не удалась")

    async def _subscribe_z2m_now(self) -> None:
        topic = self._topic()
        if not topic or "mqtt" not in self.hass.config.components:
            return
        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            _LOGGER.warning("sdm_docs: MQTT не подключён — без Zigbee2MQTT")
            return

        @callback
        def got(kind: str) -> Callable[[Any], None]:
            @callback
            def handle(msg: Any) -> None:
                try:
                    data = json.loads(msg.payload)
                except (ValueError, TypeError):
                    return
                if kind == "devices" and isinstance(data, list):
                    self.z2m.devices = data
                elif kind == "info" and isinstance(data, dict):
                    self.z2m.info = data
                elif kind == "networkmap" and isinstance(data, dict) and data.get("status") == "ok":
                    self.z2m.parents = parents((data.get("data") or {}).get("value") or {})
                else:
                    return
                self.schedule_registry(REGISTRY_DELAY)

            return handle

        for kind, sub in (("devices", "bridge/devices"), ("info", "bridge/info"), ("networkmap", "bridge/response/networkmap")):
            unsub = await mqtt.async_subscribe(self.hass, f"{topic}/{sub}", got(kind))
            if self._stopped:
                unsub()
                return
            self._unsub.append(unsub)
        self._unsub.append(async_track_time_interval(self.hass, self._networkmap_tick, NETWORKMAP_EVERY))
        self._unsub.append(async_at_started(self.hass, self._networkmap_tick))

    async def _networkmap_tick(self, _arg: Any) -> None:
        await self.request_networkmap()

    async def request_networkmap(self) -> bool:
        """Запрос карты сети Zigbee2MQTT; ответ придёт подпиской (до 3 мин) и уйдёт с составом."""
        topic = self._topic()
        if not topic or "mqtt" not in self.hass.config.components:
            return False
        await mqtt.async_publish(self.hass, f"{topic}/bridge/request/networkmap", json.dumps({"type": "raw", "routes": False}))
        return True

    # ── Диагностика ──

    def _result(self, r: Sent, what: str) -> None:
        if r.ok or r.status == 429:
            problem = None
        elif r.status == 0:
            problem = f"{what}: сервис не отвечает"
        elif r.status == 401:
            problem = "токен неверный или отозван"
        elif r.status == 403:
            problem = f"{what}: токену это недоступно (объект или старый токен без права состава — выдать заново)"
        elif r.status == 400:
            message = r.body.get("message", "") if isinstance(r.body, dict) else ""
            problem = f"{what}: сервис отверг ({message})"
        else:
            problem = f"{what}: ответ {r.status}"
        if problem:
            _LOGGER.warning("sdm_docs: %s", problem)
        self._problems[what] = problem
        async_dispatcher_send(self.hass, SIGNAL_UPDATED.format(self.entry.entry_id))


def manager_of(hass: HomeAssistant, entry_id: str) -> Manager | None:
    entry = hass.config_entries.async_get_entry(entry_id)
    return getattr(entry, "runtime_data", None) if entry and entry.domain == DOMAIN else None
