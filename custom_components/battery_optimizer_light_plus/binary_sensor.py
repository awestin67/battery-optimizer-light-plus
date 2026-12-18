# Battery Optimizer Light
# Copyright (C) 2026 @awestin67
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

from collections.abc import Mapping
from datetime import datetime, timezone
from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass # type: ignore
from homeassistant.helpers.entity import DeviceInfo # type: ignore
from homeassistant.helpers.update_coordinator import CoordinatorEntity # type: ignore
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change # type: ignore
from homeassistant.core import callback # type: ignore
from homeassistant.const import EntityCategory # type: ignore
import homeassistant.util.dt as dt_util
from .const import (
    BATTERY_TYPE_HUAWEI,
    BATTERY_TYPE_SONNEN,
    CONF_BATTERY_TYPE,
    CONF_EV_C1_CABLE_CONNECTED,
    CONF_EV_C1_DEPART_TIME,
    CONF_EV_C1_MAX_KW,
    CONF_EV_C1_NAME,
    CONF_EV_C1_TARGET_KWH,
    CONF_EV_C2_CABLE_CONNECTED,
    CONF_EV_C2_DEPART_TIME,
    CONF_EV_C2_MAX_KW,
    CONF_EV_C2_NAME,
    CONF_EV_C2_TARGET_KWH,
    DOMAIN,
    LANGUAGE_EN,
    get_display_language,
)
from .coordinator import _match_schedule_key

_EV_CAR1_CONFIG_KEYS = (
    CONF_EV_C1_NAME,
    CONF_EV_C1_TARGET_KWH,
    CONF_EV_C1_DEPART_TIME,
    CONF_EV_C1_MAX_KW,
    CONF_EV_C1_CABLE_CONNECTED,
)
_EV_CAR2_CONFIG_KEYS = (
    CONF_EV_C2_NAME,
    CONF_EV_C2_TARGET_KWH,
    CONF_EV_C2_DEPART_TIME,
    CONF_EV_C2_MAX_KW,
    CONF_EV_C2_CABLE_CONNECTED,
)


def _is_ev_car_configured(entry_data: Mapping, car_index: int) -> bool:
    keys = _EV_CAR1_CONFIG_KEYS if car_index == 1 else _EV_CAR2_CONFIG_KEYS
    return any(bool(entry_data.get(k)) for k in keys)


def _get_entry_config(entry, coordinator) -> dict:
    """Hämtar sammanslagen konfiguration från entry.data/options (MappingProxyType i HA)."""
    config: dict = {}
    raw_data = getattr(entry, "data", None)
    if isinstance(raw_data, Mapping):
        config.update(raw_data)
    raw_options = getattr(entry, "options", None)
    if isinstance(raw_options, Mapping):
        config.update(raw_options)
    if not config:
        coord_cfg = getattr(coordinator, "config", None)
        if isinstance(coord_cfg, Mapping):
            config.update(coord_cfg)
    return config


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = [
        BatteryOptimizerWaterHeaterBoostBinarySensor(coordinator, entry),
        BatteryLightPeakGuardInterveningBinarySensor(coordinator),
    ]

    entry_data = _get_entry_config(entry, coordinator)
    if _is_ev_car_configured(entry_data, 1):
        entities.append(BatteryLightEVActiveBinarySensor(coordinator, car_index=1))
    if _is_ev_car_configured(entry_data, 2):
        entities.append(BatteryLightEVActiveBinarySensor(coordinator, car_index=2))

    if entry.data.get(CONF_BATTERY_TYPE) == BATTERY_TYPE_HUAWEI:
        entities.append(HuaweiConnectionSensor(coordinator))

    if entry.data.get(CONF_BATTERY_TYPE) == BATTERY_TYPE_SONNEN:
        sonnen_coord = coordinator.battery_api.coordinator
        entities.append(SonnenConnectionSensor(coordinator, sonnen_coord))

    async_add_entities(entities)

class BatteryOptimizerWaterHeaterBoostBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """Indikerar om Varmvattenberedare / Plusvärme ska vara aktiv."""
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_icon = "mdi:water-boiler"
    _attr_has_entity_name = True
    _attr_translation_key = "water_heater_boost"

    def __init__(self, coordinator, entry=None):
        super().__init__(coordinator)
        self.coordinator = coordinator
        self.entry = entry
        api_key = getattr(coordinator, "api_key", "light_plus")
        self._attr_unique_id = f"{api_key}_water_heater_boost"
        self.entity_id = "binary_sensor.optimizer_light_vvb_boost"

    @property
    def device_info(self) -> DeviceInfo:
        api_key = getattr(self.coordinator, "api_key", "light_plus")
        return DeviceInfo(
            identifiers={(DOMAIN, api_key)},
            name="Battery Optimizer Light Plus",
            manufacturer="Awestin Consulting",
            model="Cloud Optimizer",
            configuration_url="https://battery-prod.awestinconsulting.se",
        )

    @property
    def is_on(self) -> bool:
        """Returnerar True om optimeraren beordrar VVB Boost."""
        if not self.coordinator.data:
            return False
        return bool(self.coordinator.data.get("water_heater_boost", False))

    @property
    def extra_state_attributes(self):
        """Skickar med förklarande orsak som attribut."""
        is_en = get_display_language(getattr(self.coordinator, "config", None)) == LANGUAGE_EN
        waiting_text = "Waiting for data" if is_en else "Väntar på data"
        if not self.coordinator.data:
            return {"reason": waiting_text}
        return {
            "reason": self.coordinator.data.get("water_heater_reason", waiting_text),
        }

class HuaweiConnectionSensor(BinarySensorEntity):
    """Visar om integrationen har kontakt med Huawei-utrustningen."""
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self._attr_name = "Huawei Solar Connection"
        self._attr_unique_id = f"{coordinator.api_key}_huawei_connection"
        self._attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._soc_entity = coordinator.config.get("soc_sensor")

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.api_key)},
            name="Battery Optimizer Light Plus",
        )

    @property
    def is_on(self):
        if self._soc_entity:
            state = self.coordinator.hass.states.get(self._soc_entity)
            if state and state.state not in ("unknown", "unavailable"):
                return True
        return False

    async def async_added_to_hass(self):
        if self._soc_entity:
            self.async_on_remove(
                async_track_state_change_event(
                    self.coordinator.hass, [self._soc_entity], self._update_state
                )
            )

    @callback
    def _update_state(self, event):
        self.async_write_ha_state()

class SonnenConnectionSensor(CoordinatorEntity, BinarySensorEntity):
    """Visar om integrationen har kontakt med det lokala Sonnen API:et."""
    _attr_has_entity_name = True
    _attr_translation_key = "sonnen_connection"

    def __init__(self, main_coordinator, sonnen_coord):
        super().__init__(sonnen_coord)
        self.main_coordinator = main_coordinator
        self._attr_unique_id = f"{main_coordinator.api_key}_sonnen_connection"
        self._attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.main_coordinator.api_key)},
            name="Battery Optimizer Light Plus",
        )

    @property
    def available(self) -> bool:
        """Håll alltid anslutningssensorn tillgänglig så den visar Disconnected istället för Unavailable."""
        return True

    @property
    def is_on(self):
        return bool(self.coordinator.last_update_success)


class BatteryLightPeakGuardInterveningBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """Indikerar om PeakGuard aktivt ingriper just nu (ADR-049)."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_icon = "mdi:shield-alert"
    _attr_has_entity_name = True
    _attr_translation_key = "peak_guard_intervening"

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self.coordinator = coordinator
        api_key = getattr(coordinator, "api_key", "light_plus")
        self._attr_unique_id = f"{api_key}_peak_guard_intervening"
        self.entity_id = "binary_sensor.optimizer_light_peak_guard_intervening"

    @property
    def device_info(self) -> DeviceInfo:
        api_key = getattr(self.coordinator, "api_key", "light_plus")
        return DeviceInfo(
            identifiers={(DOMAIN, api_key)},
            name="Battery Optimizer Light Plus",
            manufacturer="Awestin Consulting",
            model="Cloud Optimizer",
            configuration_url="https://battery-prod.awestinconsulting.se",
        )

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data
        if not isinstance(data, dict):
            return False
        graph_data = data.get("graph_data")
        if not isinstance(graph_data, dict):
            return False
        pg = graph_data.get("peak_guard_status")
        if not isinstance(pg, dict):
            return False
        return bool(pg.get("is_intervening_now", False))


class BatteryLightEVActiveBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """Indikerar om ett planerat smartladdningsblock pågår just nu för Bil 1 eller Bil 2."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_icon = "mdi:ev-station"
    _attr_has_entity_name = True

    def __init__(self, coordinator, car_index: int = 1):
        super().__init__(coordinator)
        self.coordinator = coordinator
        self._car_index = 1 if car_index == 1 else 2
        api_key = getattr(coordinator, "api_key", "light_plus")
        self._attr_unique_id = f"{api_key}_ev_car{self._car_index}_active"
        self._attr_translation_key = f"ev_car{self._car_index}_active"
        self.entity_id = f"binary_sensor.optimizer_light_ev_car{self._car_index}_active"

    @property
    def device_info(self) -> DeviceInfo:
        api_key = getattr(self.coordinator, "api_key", "light_plus")
        return DeviceInfo(
            identifiers={(DOMAIN, api_key)},
            name="Battery Optimizer Light Plus",
            manufacturer="Awestin Consulting",
            model="Cloud Optimizer",
            configuration_url="https://battery-prod.awestinconsulting.se",
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        hass = getattr(self, "hass", None) or getattr(self.coordinator, "hass", None)
        if hass is not None:
            self.async_on_remove(
                async_track_time_change(hass, self._handle_time_tick, second=0)
            )

    @callback
    def _handle_time_tick(self, _now):
        self.async_write_ha_state()

    def _car_name(self) -> str:
        cfg = getattr(self.coordinator, "config", None) or {}
        name_key = CONF_EV_C1_NAME if self._car_index == 1 else CONF_EV_C2_NAME
        default_name = f"Bil {self._car_index}"
        raw = cfg.get(name_key)
        return str(raw).strip() if raw and str(raw).strip() else default_name

    def _evaluate_schedule(self):
        car_name = self._car_name()
        schedules = getattr(self.coordinator, "ev_schedules", None)
        if not isinstance(schedules, dict) or not schedules:
            return None, None, car_name

        matched_key = _match_schedule_key(schedules, car_name)
        if matched_key is None:
            return None, None, car_name

        steps = schedules.get(matched_key)
        if not isinstance(steps, list) or not steps:
            return None, None, car_name

        now_utc = dt_util.utcnow()
        if now_utc.tzinfo is None:
            now_utc = now_utc.replace(tzinfo=timezone.utc)

        active_slot = None
        next_slot = None
        next_start_dt = None

        for step in steps:
            if not isinstance(step, dict):
                continue
            start_raw = step.get("start")
            end_raw = step.get("end")
            if not start_raw or not end_raw:
                continue
            try:
                start_dt = datetime.fromisoformat(str(start_raw))
                end_dt = datetime.fromisoformat(str(end_raw))
            except ValueError:
                continue
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=timezone.utc)
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=timezone.utc)

            if start_dt <= now_utc < end_dt:
                active_slot = step
            elif start_dt > now_utc and (next_start_dt is None or start_dt < next_start_dt):
                next_start_dt = start_dt
                next_slot = step

        return active_slot, next_slot, car_name

    @property
    def is_on(self) -> bool:
        active_slot, _, _ = self._evaluate_schedule()
        return active_slot is not None

    @property
    def extra_state_attributes(self):
        active_slot, next_slot, car_name = self._evaluate_schedule()
        target_kw = 0.0
        if active_slot is not None:
            try:
                target_kw = float(active_slot.get("charge_kw", 0.0))
            except (TypeError, ValueError):
                target_kw = 0.0

        prelim_cars = getattr(self.coordinator, "ev_preliminary_cars", None) or set()
        return {
            "car_name": car_name,
            "target_kw": target_kw,
            "current_start": active_slot.get("start") if active_slot else None,
            "current_end": active_slot.get("end") if active_slot else None,
            "next_start": next_slot.get("start") if next_slot else None,
            "next_end": next_slot.get("end") if next_slot else None,
            "is_preliminary": f"car{self._car_index}" in prelim_cars,
        }
