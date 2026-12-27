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

from homeassistant.components.sensor import ( # type: ignore
    SensorEntity,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.helpers.entity import DeviceInfo # type: ignore
from homeassistant.helpers.update_coordinator import CoordinatorEntity # type: ignore
from homeassistant.const import ( # type: ignore
    STATE_UNKNOWN,
    STATE_UNAVAILABLE,
    EntityCategory,
    PERCENTAGE,
    UnitOfPower
)
from homeassistant.helpers.event import async_track_state_change_event # type: ignore
from homeassistant.core import callback # type: ignore
import homeassistant.util.dt as dt_util
from .const import (
    DOMAIN,
    CONF_SOC_SENSOR,
    CONF_GRID_SENSOR,
    CONF_BATTERY_POWER_SENSOR,
    CONF_VIRTUAL_LOAD_SENSOR,
    CONF_GRID_SENSOR_INVERT,
    CONF_BATTERY_SENSOR_INVERT,
    CONF_BATTERY_TYPE,
    BATTERY_TYPE_HUAWEI,
    DEFAULT_AI_SUMMARY_EN,
    DEFAULT_AI_SUMMARY_SV,
    LANGUAGE_EN,
    PEAK_GUARD_STATE_OPTIONS,
    get_display_language,
)
from .batteries.base import get_battery_extra_entities

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entities = [
        BatteryLightActionSensor(coordinator),
        BatteryLightReasonSensor(coordinator),
        BatteryLightBufferSensor(coordinator),
        BatteryLightPeakSensor(coordinator),
        BatteryLightStatusSensor(coordinator),
        BatteryLightChargeTargetSensor(coordinator),
        BatteryLightDischargeTargetSensor(coordinator),
        BatteryLightHouseConsumptionSensor(coordinator),
        BatteryLightGraphDataSensor(coordinator),
        BatteryLightDailySavingsSensor(coordinator),
        BatteryLightAISummarySensor(coordinator),
        BatteryLightNextActionSensor(coordinator),
        BatteryLightNextActionTimeSensor(coordinator),
        BatteryLightDynamicExportLimitSensor(coordinator),
        BatteryLightEVScheduleSensor(coordinator),
        BatteryOptimizerWaterHeaterReasonSensor(coordinator, entry),
        BatteryLightPeakGuardStateSensor(coordinator),
    ]

    battery_api = getattr(coordinator, "battery_api", None)
    # Adaptrar med egen virtuell last-sensor (t.ex. Sonnen) ersätter den generiska.
    if getattr(battery_api, "provides_virtual_load_sensor", False) is not True:
        entities.append(BatteryLightVirtualLoadSensor(coordinator))

    if entry.data.get(CONF_BATTERY_TYPE) == BATTERY_TYPE_HUAWEI:
        status_ent = coordinator.config.get("device_status_entity")
        if status_ent:
            entities.append(
                HuaweiWrapperSensor(
                    coordinator, status_ent, "Huawei Device Status", "huawei_device_status", "mdi:information-outline",
                    entity_category=EntityCategory.DIAGNOSTIC
                )
            )

        bat_ent = coordinator.config.get(CONF_BATTERY_POWER_SENSOR)
        if bat_ent:
            entities.append(
                HuaweiWrapperSensor(
                    coordinator, bat_ent, "Huawei Solar Battery In/Out",
                    "huawei_battery_in_out", "mdi:battery-sync",
                    device_class=SensorDeviceClass.POWER,
                    state_class=SensorStateClass.MEASUREMENT, unit=UnitOfPower.WATT
                )
            )

        soc_ent = coordinator.config.get(CONF_SOC_SENSOR)
        if soc_ent:
            entities.append(
                HuaweiWrapperSensor(
                    coordinator, soc_ent, "Huawei Solar SoC", "huawei_soc", "mdi:battery-50",
                    device_class=SensorDeviceClass.BATTERY, state_class=SensorStateClass.MEASUREMENT, unit=PERCENTAGE
                )
            )

    # Batterispecifika entiteter (t.ex. Sonnen) definieras i batteries/<typ>/ och hämtas via adaptern.
    entities.extend(get_battery_extra_entities(coordinator, "sensor"))

    async_add_entities(entities)

class BatteryOptimizerSensorBase(CoordinatorEntity, SensorEntity):
    """Gemensam basklass för att gruppera sensorer under en Device."""
    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.api_key)},
            name="Battery Optimizer Light Plus",
            manufacturer="Awestin Consulting",
            model="Cloud Optimizer",
            configuration_url="https://battery-prod.awestinconsulting.se",
        )

class BatteryLightActionSensor(BatteryOptimizerSensorBase):
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Optimizer Light Action"
        self._attr_unique_id = f"{coordinator.api_key}_light_action"
        self._attr_icon = "mdi:lightning-bolt-circle"

    @property
    def state(self):
        return (self.coordinator.data or {}).get("action", "UNKNOWN")

class BatteryLightReasonSensor(BatteryOptimizerSensorBase):
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Optimizer Light Reason"
        self._attr_unique_id = f"{coordinator.api_key}_light_reason"
        self._attr_icon = "mdi:text-box-outline"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def state(self):
        data = self.coordinator.data or {}
        if (
            data.get("reason_code") == "inverter_offline"
            or getattr(self.coordinator, "inverter_online", True) is False
        ):
            reason = data.get("reason")
            if reason:
                return reason
            is_en = get_display_language(getattr(self.coordinator, "config", None)) == LANGUAGE_EN
            return "Inverter unreachable locally" if is_en else "Växelriktaren ej nåbar lokalt"

        # 1. Kolla först om den lokala effektvakten jobbar
        # (Detta skriver över molnets status, vilket är korrekt eftersom lokalt skydd har prio)
        if hasattr(self.coordinator, "peak_guard"):
            pg = self.coordinator.peak_guard
            if pg.is_active:
                return "Local Peak Guard Triggered"

        # 2. Annars visa vad molnet säger (t.ex. "Charging due to cheap price")
        return data.get("reason", "Unknown")

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data or {}
        attrs = {}
        if "reason_code" in data:
            attrs["reason_code"] = data.get("reason_code")
        inverter_online = getattr(self.coordinator, "inverter_online", None)
        if isinstance(inverter_online, bool):
            attrs["inverter_online"] = inverter_online
        inverter_error = getattr(self.coordinator, "inverter_error", None)
        if isinstance(inverter_error, str) and inverter_error:
            attrs["inverter_error"] = inverter_error
        return attrs

class BatteryLightBufferSensor(BatteryOptimizerSensorBase):
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Optimizer Light Buffer Target"
        self._attr_unique_id = f"{coordinator.api_key}_light_buffer"
        self._attr_native_unit_of_measurement = PERCENTAGE
        self._attr_icon = "mdi:shield-check"
        # Sätt inte SensorDeviceClass.BATTERY här – HA visar första BATTERY-sensorn
        # som enhetens batterinivå (SoC) i enhetssidans övre högra hörn.

    @property
    def state(self):
        val = (self.coordinator.data or {}).get("min_soc_buffer", 0.0)
        try:
            return round(float(val), 1)
        except (ValueError, TypeError):
            return val

class BatteryLightPeakSensor(BatteryOptimizerSensorBase):
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Optimizer Light Peak Limit"
        self._attr_unique_id = f"{coordinator.api_key}_light_peak_limit"
        self._attr_unit_of_measurement = "kW"
        self._attr_icon = "mdi:transmission-tower-export"
        self._attr_device_class = SensorDeviceClass.POWER

    @property
    def state(self):
        val = (self.coordinator.data or {}).get("peak_power_kw", 12.0)
        try:
            return round(float(val), 1)
        except (ValueError, TypeError):
            return val

class BatteryLightStatusSensor(BatteryOptimizerSensorBase):
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Optimizer Light PeakGuard Status"
        self._attr_unique_id = f"{coordinator.api_key}_peakguard_status"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def state(self):
        # Hämtar data från coordinator och lokal peak_guard instans. Först säkerställ att data finns.
        data = self.coordinator.data or {}

        client_mode = data.get("client_mode", "ACTIVE")
        if client_mode == "PASSIVE":
            return "Passive (Read-Only)"

        if (
            data.get("reason_code") == "inverter_offline"
            or getattr(self.coordinator, "inverter_online", True) is False
        ):
            reason = data.get("reason")
            if reason:
                return reason
            is_en = get_display_language(getattr(self.coordinator, "config", None)) == LANGUAGE_EN
            return "Inverter unreachable locally" if is_en else "Växelriktaren ej nåbar lokalt"

        def _parse_bool(val, default=False):
            if val is None:
                return default
            if isinstance(val, str):
                v = val.strip().lower()
                if v in ("false", "0", "no", "off", "inactive", ""):
                    return False
                if v in ("true", "1", "yes", "on", "active"):
                    return True
            return bool(val)

        global_active = _parse_bool(data.get("is_active"), True)
        is_active = _parse_bool(data.get("is_peak_shaving_active"), True)
        pg_status = data.get("peakguard_status")

        is_triggered = False
        in_maintenance = False
        maintenance_reason = None
        ev_charging_paused = False

        if hasattr(self.coordinator, "peak_guard"):
            pg = self.coordinator.peak_guard
            is_triggered = pg.is_active
            in_maintenance = pg.in_maintenance
            maintenance_reason = pg.maintenance_reason
            ev_charging_paused = getattr(pg, "ev_charging_paused", False) is True

        if in_maintenance:
            return f"Maintenance mode detected ({maintenance_reason}). Pausing control."

        if ev_charging_paused:
            if pg_status and str(pg_status).strip().lower().startswith("paus"):
                return pg_status
            is_en = get_display_language(getattr(self.coordinator, "config", None)) == LANGUAGE_EN
            return "Paused (EV Charging)" if is_en else "Pausad (Elbilsladdning)"

        if is_triggered:
            return "Triggered"

        # Om hela optimeraren är avstängd globalt
        if not global_active:
            return "Disabled"

        # Om Peak Shaving är inaktivt (t.ex. global optimerare avstängd)
        # ska vi visa "Disabled" (eller t.ex. "Paused" om det skickas explicit).
        if not is_active:
            if pg_status and pg_status.strip().lower() not in ("active", "monitoring"):
                return pg_status
            return "Disabled"

        if pg_status:
            if pg_status == "Active":
                return "Monitoring"
            return pg_status

        return "Monitoring"

    @property
    def icon(self):
        """Returnerar en dynamisk ikon baserat på status."""
        status = self.state
        if status == "Passive (Read-Only)":
            return "mdi:eye-outline"
        data = self.coordinator.data or {}
        if (
            data.get("reason_code") == "inverter_offline"
            or getattr(self.coordinator, "inverter_online", True) is False
        ):
            return "mdi:lan-disconnect"
        if status == "Disabled" or status == "Off":
            return "mdi:shield-off"
        if "Paused" in status or "Pausad" in status:
            return "mdi:pause-circle-outline"
        if status == "Triggered":
            return "mdi:shield-alert"
        if "Maintenance" in status:
            return "mdi:tools"
        return "mdi:shield-search"

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data or {}
        raw_online = getattr(self.coordinator, "inverter_online", None)
        inverter_online = (
            raw_online
            if isinstance(raw_online, bool)
            else data.get("reason_code") != "inverter_offline"
        )
        raw_err = getattr(self.coordinator, "inverter_error", None)
        inverter_error = raw_err if isinstance(raw_err, str) and raw_err else None
        return {
            "client_mode": data.get("client_mode", "ACTIVE"),
            "peakguard_status": data.get("peakguard_status"),
            "is_peak_shaving_active": data.get("is_peak_shaving_active"),
            "min_soc_buffer": data.get("min_soc_buffer"),
            "next_action": data.get("next_action"),
            "next_action_time": data.get("next_action_time"),
            "reason": data.get("reason"),
            "reason_code": data.get("reason_code"),
            "inverter_online": inverter_online,
            "inverter_error": inverter_error,
        }

class BatteryLightVirtualLoadSensor(SensorEntity):
    """Sensor som visar den beräknade virtuella lasten (för verifiering)."""
    def __init__(self, coordinator):
        # Vi ärver inte från CoordinatorEntity eftersom vi vill polla oftare (default 30s)
        # eller bara visa beräknat värde, oberoende av moln-uppdateringar.
        self.coordinator = coordinator
        self._attr_name = "Optimizer Light Virtual Load"
        self._attr_unique_id = f"{coordinator.api_key}_virtual_load"
        self._attr_unit_of_measurement = "W"
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_icon = "mdi:home-lightning-bolt-outline"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.api_key)},
            name="Battery Optimizer Light Plus",
            manufacturer="Awestin Consulting",
            model="Cloud Optimizer",
            configuration_url="https://battery-prod.awestinconsulting.se",
        )

    @property
    def state(self):
        if not hasattr(self.coordinator, "peak_guard"):
            return None

        config = self.coordinator.peak_guard.config
        hass = self.coordinator.hass

        # 1. Om en specifik sensor är vald, visa dess värde
        virtual_load_id = config.get(CONF_VIRTUAL_LOAD_SENSOR)
        if virtual_load_id:
            state = hass.states.get(virtual_load_id)
            if state and state.state not in [STATE_UNKNOWN, STATE_UNAVAILABLE]:
                try:
                    return round(float(state.state), 1)
                except ValueError:
                    pass
            return None

        # 2. Annars beräkna: Grid + Batteri
        grid_id = config.get(CONF_GRID_SENSOR)
        bat_id = config.get(CONF_BATTERY_POWER_SENSOR)
        invert_grid = config.get(CONF_GRID_SENSOR_INVERT, False)

        grid_val = 0.0
        bat_val = 0.0

        if grid_id:
            state = hass.states.get(grid_id)
            if state and state.state not in [STATE_UNKNOWN, STATE_UNAVAILABLE]:
                try:
                    grid_val = float(state.state)
                except ValueError:
                    pass

        if bat_id:
            state = hass.states.get(bat_id)
            if state and state.state not in [STATE_UNKNOWN, STATE_UNAVAILABLE]:
                try:
                    bat_val = float(state.state)
                    if config.get(CONF_BATTERY_SENSOR_INVERT, False):
                        bat_val = -bat_val
                except ValueError:
                    pass

        if invert_grid:
            grid_val = -grid_val

        return round(grid_val + bat_val, 1)

class BatteryLightChargeTargetSensor(BatteryOptimizerSensorBase):
    """Sensor som visar önskad laddningseffekt i Watt (för styrning)."""
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Optimizer Light Charge Target"
        self._attr_unique_id = f"{coordinator.api_key}_light_charge_target"
        self._attr_unit_of_measurement = "W"
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_icon = "mdi:battery-arrow-up"

    @property
    def state(self):
        data = self.coordinator.data or {}
        action = data.get("action", "IDLE")
        if action == "CHARGE":
            kw = data.get("target_power_kw", 0.0)
            return int(round(kw * 1000))
        return 0

class BatteryLightHouseConsumptionSensor(BatteryOptimizerSensorBase):
    """Sensor som visar den uträknade husförbrukningen (Watt) som skickas till molnet."""
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self.entity_id = "sensor.optimizer_light_house_consumption"
        self._attr_name = "Optimizer Light House Consumption"
        self._attr_unique_id = f"{coordinator.api_key}_light_house_consumption"
        self._attr_unit_of_measurement = "W"
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_icon = "mdi:home-lightning-bolt"

    @property
    def state(self):
        val = getattr(self.coordinator, "current_load_w", None)
        if val is not None:
            return round(val, 1)
        return None

class HuaweiWrapperSensor(BatteryOptimizerSensorBase):
    """Wrapper för att visa Huawei-specifika entiteter snyggt integrerat."""
    def __init__(
        self, coordinator, entity_id, name, id_suffix, icon,
        entity_category=None, device_class=None, state_class=None, unit=None
    ):
        super().__init__(coordinator)
        self._source_entity = entity_id
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.api_key}_{id_suffix}"
        self._attr_icon = icon
        if entity_category:
            self._attr_entity_category = entity_category
        if device_class:
            self._attr_device_class = device_class
        if state_class:
            self._attr_state_class = state_class
        if unit:
            self._attr_native_unit_of_measurement = unit

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        if self._source_entity:
            self.async_on_remove(
                async_track_state_change_event(
                    self.coordinator.hass, [self._source_entity], self._update_state
                )
            )

    @callback
    def _update_state(self, event):
        self.async_write_ha_state()

    @property
    def state(self):
        if self._source_entity:
            state_obj = self.coordinator.hass.states.get(self._source_entity)
            if state_obj and state_obj.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE):
                if getattr(self, "_attr_state_class", None) == SensorStateClass.MEASUREMENT:
                    try:
                        return round(float(state_obj.state), 1)
                    except ValueError:
                        pass
                return state_obj.state
        return None

class BatteryLightDischargeTargetSensor(BatteryOptimizerSensorBase):
    """Sensor som visar önskad urladdningseffekt i Watt (för styrning)."""
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Optimizer Light Discharge Target"
        self._attr_unique_id = f"{coordinator.api_key}_light_discharge_target"
        self._attr_unit_of_measurement = "W"
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_icon = "mdi:battery-arrow-down"

    @property
    def state(self):
        data = self.coordinator.data or {}
        action = data.get("action", "IDLE")
        if action == "DISCHARGE":
            kw = data.get("target_power_kw", 0.0)
            return int(round(kw * 1000))
        return 0

class BatteryLightGraphDataSensor(CoordinatorEntity, SensorEntity):
    """Sensor som håller grafdata (historik och prognos) från molnet för ApexCharts."""

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Battery Optimizer Graph Data"
        self._attr_unique_id = f"{coordinator.api_key}_graph_data"
        self._attr_icon = "mdi:chart-line"

    @property
    def state(self):
        """Returnerar OK om vi har fått data från servern, annars Waiting for data."""
        if self.coordinator.data and self.coordinator.data.get("graph_data"):
            return "OK"
        return "Waiting for data"

    @property
    def extra_state_attributes(self):
        """
        Tvingar fram ett state-change-event i Home Assistant genom att returnera
        en tidsstämpel som uppdateras vid varje lyckad hämtning. Detta triggar
        ApexCharts att faktiskt hämta den nya datan från vårt interna API.
        """
        if self.coordinator.data:
            return {
                "last_update_time": self.coordinator.data.get("last_update_time")
            }
        return {}

class BatteryLightDailySavingsSensor(BatteryOptimizerSensorBase):
    """Sensor som beräknar och visar dagens totala besparingar baserat på historikdatan."""

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_name = "Optimizer Light Daily Savings"
        self._attr_unique_id = f"{coordinator.api_key}_daily_savings"
        self._attr_native_unit_of_measurement = "SEK"
        self._attr_icon = "mdi:piggy-bank"
        self._attr_state_class = SensorStateClass.TOTAL

    @property
    def state(self):
        graph_data = (self.coordinator.data or {}).get("graph_data", {})
        history = graph_data.get("history", [])

        if not history:
            return 0.0

        # Historiken byts bara ut vid ny hämtning; cacha så att varje state-skrivning inte parsar om alla poster
        today_date = dt_util.now().date()
        last_entry = history[-1]
        cache_sig = (
            len(history),
            last_entry.get("timestamp") if isinstance(last_entry, dict) else None,
            last_entry.get("savings_sek") if isinstance(last_entry, dict) else None,
            today_date,
        )
        cached = getattr(self, "_savings_cache", None)
        if cached and cached[0] is history and cached[1] == cache_sig:
            return cached[2]

        total_savings = 0.0

        for entry in history:
            timestamp_str = entry.get("timestamp")
            if timestamp_str:
                dt_obj = dt_util.parse_datetime(timestamp_str)
                if dt_obj and dt_util.as_local(dt_obj).date() == today_date:
                    total_savings += float(entry.get("savings_sek", 0.0))

        result = round(total_savings, 2)
        self._savings_cache = (history, cache_sig, result)
        return result

class BatteryLightAISummarySensor(BatteryOptimizerSensorBase):
    """Sensor som visar den dagliga AI-sammanfattningen."""

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self.entity_id = "sensor.optimizer_light_ai_summary"
        self._attr_unique_id = f"{coordinator.api_key}_ai_summary"
        self._attr_name = "Optimizer Light AI Summary"
        self._attr_icon = "mdi:robot-outline"

    @property
    def state(self):
        """Returnerar en kort status pga 255-teckensgränsen i Home Assistant."""
        is_en = get_display_language(getattr(self.coordinator, "config", None)) == LANGUAGE_EN
        if self.coordinator.data and self.coordinator.data.get("ai_summary"):
            return "Available" if is_en else "Tillgänglig"
        return "Waiting for data" if is_en else "Väntar på data"

    @property
    def extra_state_attributes(self):
        """Själva sammanfattningen sparas som ett attribut så den inte klipps av."""
        if self.coordinator.data:
            is_en = get_display_language(getattr(self.coordinator, "config", None)) == LANGUAGE_EN
            default_text = DEFAULT_AI_SUMMARY_EN if is_en else DEFAULT_AI_SUMMARY_SV
            return {
                "summary_text": self.coordinator.data.get("ai_summary", default_text)
            }
        return {}

class BatteryLightNextActionSensor(BatteryOptimizerSensorBase):
    """Sensor som visar nästa kommande åtgärd från molnet."""
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self.entity_id = "sensor.optimizer_light_next_action"
        self._attr_name = "Optimizer Light Next Action"
        self._attr_unique_id = f"{coordinator.api_key}_light_next_action"
        self._attr_icon = "mdi:calendar-arrow-right"

    @property
    def state(self):
        return (self.coordinator.data or {}).get("next_action", "UNKNOWN")

class BatteryLightNextActionTimeSensor(BatteryOptimizerSensorBase):
    """Sensor som visar tiden för nästa kommande åtgärd från molnet."""
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self.entity_id = "sensor.optimizer_light_next_action_time"
        self._attr_name = "Optimizer Light Next Action Time"
        self._attr_unique_id = f"{coordinator.api_key}_light_next_action_time"
        self._attr_icon = "mdi:clock-outline"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def state(self):
        time_str = (self.coordinator.data or {}).get("next_action_time")
        if not time_str or time_str == "None":
            return None
        return dt_util.parse_datetime(time_str)

    @property
    def extra_state_attributes(self):
        return {
            "next_action": (self.coordinator.data or {}).get("next_action")
        }

class BatteryLightDynamicExportLimitSensor(BatteryOptimizerSensorBase):
    """Sensor som visar dynamisk exportgräns (Zero Export) i kW."""
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self.entity_id = "sensor.optimizer_light_dynamic_export_limit"
        self._attr_name = "Optimizer Light Dynamic Export Limit"
        self._attr_unique_id = f"{coordinator.api_key}_light_dynamic_export_limit"
        self._attr_unit_of_measurement = "kW"
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_icon = "mdi:transmission-tower-off"

    @property
    def state(self):
        val = (self.coordinator.data or {}).get("dynamic_export_limit_kw")
        if val is None:
            return None
        try:
            return round(float(val), 2)
        except (ValueError, TypeError):
            return None

    @property
    def extra_state_attributes(self):
        val = (self.coordinator.data or {}).get("dynamic_export_limit_kw")
        return {
            "limit_active": val is not None,
            "status_text": "Unlimited" if val is None else f"{val} kW"
        }

class BatteryLightEVScheduleSensor(BatteryOptimizerSensorBase):
    """Sensor som exponerar molnets tidslinje för EV-laddning så användaren kan skapa automations."""
    def __init__(self, coordinator):
        super().__init__(coordinator)
        self.entity_id = "sensor.optimizer_light_ev_schedule"
        self._attr_name = "Optimizer Light EV Schedule"
        self._attr_unique_id = f"{coordinator.api_key}_ev_schedule"
        self._attr_icon = "mdi:ev-station"

    @property
    def available(self) -> bool:
        """Håll alltid EV-schemats sensor tillgänglig även vid tillfälliga /signal-fel."""
        return True

    @property
    def state(self):
        schedules = getattr(self.coordinator, "ev_schedules", {})
        active_count = sum(1 for plan in schedules.values() if plan)
        is_en = get_display_language(getattr(self.coordinator, "config", None)) == LANGUAGE_EN
        if active_count == 0:
            return "No schedules" if is_en else "Inga scheman"
        if is_en:
            return "1 car scheduled" if active_count == 1 else f"{active_count} cars scheduled"
        return f"{active_count} bilar planerade"

    @property
    def extra_state_attributes(self):
        schedules = getattr(self.coordinator, "ev_schedules", None) or {}
        schedules_copy = {
            k: [dict(step) if isinstance(step, dict) else step for step in v]
            if isinstance(v, list)
            else v
            for k, v in schedules.items()
        }
        return {
            "schedules": schedules_copy,
            "is_preliminary": bool(getattr(self.coordinator, "ev_preliminary_cars", None)),
        }

class BatteryOptimizerWaterHeaterReasonSensor(BatteryOptimizerSensorBase):
    """Visar varför VVB körs eller pausas."""
    _attr_icon = "mdi:water-boiler-alert"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_translation_key = "water_heater_reason"

    def __init__(self, coordinator, entry=None):
        super().__init__(coordinator)
        self.entry = entry
        api_key = getattr(coordinator, "api_key", "light_plus")
        self._attr_unique_id = f"{api_key}_water_heater_reason"
        self.entity_id = "sensor.optimizer_light_vvb_orsak"

    @property
    def native_value(self) -> str:
        if not self.coordinator.data:
            is_en = get_display_language(getattr(self.coordinator, "config", None)) == LANGUAGE_EN
            return "Unknown" if is_en else "Okänd"
        return str(self.coordinator.data.get("water_heater_reason") or "Normal")

    @property
    def state(self) -> str:
        return self.native_value

BatteryLightWaterHeaterReasonSensor = BatteryOptimizerWaterHeaterReasonSensor


class BatteryLightPeakGuardStateSensor(BatteryOptimizerSensorBase):
    """Strukturerat PeakGuard-tillstånd (ADR-049) från GET /ha_graph_data."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = PEAK_GUARD_STATE_OPTIONS
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_translation_key = "peak_guard_state"

    def __init__(self, coordinator):
        super().__init__(coordinator)
        api_key = getattr(coordinator, "api_key", "light_plus")
        self._attr_unique_id = f"{api_key}_peak_guard_state"
        self.entity_id = "sensor.optimizer_light_peak_guard_state"

    def _get_peak_guard_status(self) -> dict | None:
        data = self.coordinator.data
        if not isinstance(data, dict):
            return None
        graph_data = data.get("graph_data")
        if not isinstance(graph_data, dict):
            return None
        pg = graph_data.get("peak_guard_status")
        return pg if isinstance(pg, dict) else None

    @property
    def native_value(self) -> str | None:
        pg = self._get_peak_guard_status()
        if not pg:
            return None
        state = pg.get("state")
        return state if state in PEAK_GUARD_STATE_OPTIONS else None

    @property
    def icon(self) -> str:
        state = self.native_value
        if state == "off":
            return "mdi:shield-off"
        if state == "armed":
            return "mdi:shield-check"
        if state == "intervening":
            return "mdi:shield-alert"
        if state == "recent":
            return "mdi:shield-refresh"
        return "mdi:shield-outline"

    @property
    def extra_state_attributes(self) -> dict:
        pg = self._get_peak_guard_status()
        if not pg:
            return {}
        return {
            "is_enabled": pg.get("is_enabled"),
            "is_intervening_now": pg.get("is_intervening_now"),
            "active_limit_kw": pg.get("active_limit_kw"),
            "is_peak_period": pg.get("is_peak_period"),
            "trigger_kind": pg.get("trigger_kind"),
            "last_intervention_at": pg.get("last_intervention_at"),
            "last_intervention_power_kw": pg.get("last_intervention_power_kw"),
        }


