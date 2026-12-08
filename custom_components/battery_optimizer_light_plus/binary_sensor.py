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

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass # type: ignore
from homeassistant.helpers.entity import DeviceInfo # type: ignore
from homeassistant.helpers.update_coordinator import CoordinatorEntity # type: ignore
from homeassistant.helpers.event import async_track_state_change_event # type: ignore
from homeassistant.core import callback # type: ignore
from homeassistant.const import EntityCategory # type: ignore
from .const import (
    BATTERY_TYPE_HUAWEI,
    BATTERY_TYPE_SONNEN,
    CONF_BATTERY_TYPE,
    DOMAIN,
    LANGUAGE_EN,
    get_display_language,
)

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = [
        BatteryOptimizerWaterHeaterBoostBinarySensor(coordinator, entry),
        BatteryLightPeakGuardInterveningBinarySensor(coordinator),
    ]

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
