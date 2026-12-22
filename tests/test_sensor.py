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

import pytest
from unittest.mock import MagicMock, patch
from homeassistant.const import EntityCategory
from custom_components.battery_optimizer_light_plus.sensor import (
    async_setup_entry,
    BatteryLightActionSensor,
    BatteryLightReasonSensor,
    BatteryLightBufferSensor,
    BatteryLightPeakSensor,
    BatteryLightChargeTargetSensor,
    BatteryLightDischargeTargetSensor,
    BatteryLightHouseConsumptionSensor,
    BatteryLightVirtualLoadSensor,
    HuaweiWrapperSensor,
    BatteryLightAISummarySensor,
    BatteryLightNextActionSensor,
    BatteryLightNextActionTimeSensor,
    BatteryLightDynamicExportLimitSensor,
    BatteryOptimizerWaterHeaterReasonSensor,
    BatteryLightPeakGuardStateSensor,
)
from custom_components.battery_optimizer_light_plus.batteries.sonnen.sensor import (
    SonnenInternalSensor,
    SonnenVirtualLoadSensor,
    SonnenControlModeSensor,
)
from custom_components.battery_optimizer_light_plus.batteries.sonnen.sonnen import SonnenBattery
from custom_components.battery_optimizer_light_plus.const import (
    DOMAIN,
    CONF_BATTERY_TYPE,
    BATTERY_TYPE_SONNEN,
    BATTERY_TYPE_HUAWEI,
    BATTERY_TYPE_GENERIC
)

@pytest.mark.asyncio
async def test_sensor_setup_entry_generic():
    hass = MagicMock()
    entry = MagicMock(data={CONF_BATTERY_TYPE: BATTERY_TYPE_GENERIC})
    coordinator = MagicMock()
    coordinator.api_key = "123"
    hass.data = {DOMAIN: {entry.entry_id: coordinator}}
    async_add_entities = MagicMock()

    await async_setup_entry(hass, entry, async_add_entities)
    async_add_entities.assert_called_once()
    assert len(async_add_entities.call_args[0][0]) == 18

@pytest.mark.asyncio
async def test_sensor_setup_entry_huawei():
    hass = MagicMock()
    entry = MagicMock(data={CONF_BATTERY_TYPE: BATTERY_TYPE_HUAWEI})
    coordinator = MagicMock()
    coordinator.api_key = "123"
    coordinator.config = {
        "device_status_entity": "s.status",
        "battery_power_sensor": "s.bat",
        "soc_sensor": "s.soc"
    }
    hass.data = {DOMAIN: {entry.entry_id: coordinator}}
    async_add_entities = MagicMock()

    await async_setup_entry(hass, entry, async_add_entities)
    assert len(async_add_entities.call_args[0][0]) == 21

@pytest.mark.asyncio
async def test_sensor_setup_entry_sonnen():
    hass = MagicMock()
    entry = MagicMock(data={CONF_BATTERY_TYPE: BATTERY_TYPE_SONNEN})
    coordinator = MagicMock()
    coordinator.api_key = "123"
    battery = SonnenBattery.__new__(SonnenBattery)
    battery.coordinator = MagicMock()
    coordinator.battery_api = battery
    hass.data = {DOMAIN: {entry.entry_id: coordinator}}
    async_add_entities = MagicMock()

    await async_setup_entry(hass, entry, async_add_entities)
    entities = async_add_entities.call_args[0][0]
    assert len(entities) == 26
    # Sonnen har egen virtuell last-sensor, så den generiska ska inte skapas
    assert not any(isinstance(e, BatteryLightVirtualLoadSensor) for e in entities)
    assert sum(isinstance(e, SonnenInternalSensor) for e in entities) == 7
    assert any(isinstance(e, SonnenVirtualLoadSensor) for e in entities)
    assert any(isinstance(e, SonnenControlModeSensor) for e in entities)

def test_basic_sensors():
    coordinator = MagicMock()
    coordinator.api_key = "12345"
    coordinator.data = {
        "action": "CHARGE",
        "target_power_kw": 5.5,
        "reason": "Cheap price",
        "min_soc_buffer": 20.0,
        "peak_power_kw": 10.0,
        "next_action": "DISCHARGE",
        "next_action_time": "2026-05-13T18:00:00+00:00"
    }

    action_sensor = BatteryLightActionSensor(coordinator)
    assert action_sensor.state == "CHARGE"

    coordinator.peak_guard = MagicMock()
    coordinator.peak_guard.is_active = False
    coordinator.data["action"] = "HOLD"
    # Molnets HOLD ska aldrig skrivas om till IDLE lokalt
    assert action_sensor.state == "HOLD"

    reason_sensor = BatteryLightReasonSensor(coordinator)
    assert reason_sensor.state == "Cheap price"

    coordinator.peak_guard.is_active = True
    assert reason_sensor.state == "Local Peak Guard Triggered"

    assert BatteryLightBufferSensor(coordinator).state == 20.0
    assert BatteryLightPeakSensor(coordinator).state == 10.0

    coordinator.data["action"] = "CHARGE"
    assert BatteryLightChargeTargetSensor(coordinator).state == 5500

    coordinator.data["action"] = "DISCHARGE"
    assert BatteryLightDischargeTargetSensor(coordinator).state == 5500

    coordinator.current_load_w = 2500.5
    assert BatteryLightHouseConsumptionSensor(coordinator).state == 2500.5

    next_action_time_sensor = BatteryLightNextActionTimeSensor(coordinator)
    next_action_time = next_action_time_sensor.state
    assert BatteryLightNextActionSensor(coordinator).state == "DISCHARGE"
    assert next_action_time is not None
    if not isinstance(next_action_time, MagicMock):
        assert next_action_time.isoformat() == "2026-05-13T18:00:00+00:00"
    assert next_action_time_sensor.extra_state_attributes.get("next_action") == "DISCHARGE"

    # Testa felhantering när data är None
    coordinator.data = None
    assert BatteryLightActionSensor(coordinator).state == "UNKNOWN"
    assert BatteryLightBufferSensor(coordinator).state == 0.0
    assert BatteryLightPeakSensor(coordinator).state == 12.0
    assert BatteryLightChargeTargetSensor(coordinator).state == 0
    assert BatteryLightDischargeTargetSensor(coordinator).state == 0
    assert BatteryLightNextActionSensor(coordinator).state == "UNKNOWN"
    assert BatteryLightNextActionTimeSensor(coordinator).state is None

    delattr(coordinator, "current_load_w")
    assert BatteryLightHouseConsumptionSensor(coordinator).state is None

    delattr(coordinator, "peak_guard")
    assert BatteryLightReasonSensor(coordinator).state == "Unknown"

@pytest.mark.asyncio
async def test_huawei_wrapper_sensor():
    coordinator = MagicMock(api_key="123")
    sensor = HuaweiWrapperSensor(coordinator, "sensor.test", "Test", "test_id", "mdi:test")

    state_obj = MagicMock(state="Active")
    coordinator.hass.states.get.return_value = state_obj
    assert sensor.state == "Active"

    state_obj.state = "unavailable"
    assert sensor.state is None

    sensor._source_entity = None
    assert sensor.state is None

    patch_target = "custom_components.battery_optimizer_light_plus.sensor.async_track_state_change_event"
    with patch(patch_target) as mock_track:
        sensor._source_entity = "sensor.test"
        await sensor.async_added_to_hass()
        mock_track.assert_called_once()

    sensor.async_write_ha_state = MagicMock()
    sensor._update_state(None)
    sensor.async_write_ha_state.assert_called_once()

def test_sonnen_internal_sensor():
    main_coordinator = MagicMock(api_key="123")
    sonnen_coord = MagicMock(data={"TestKey": "12.5", "StringKey": "Status"})

    sensor1 = SonnenInternalSensor(main_coordinator, sonnen_coord, "TestKey", "T", "W", "power")
    assert sensor1.state == 12.5
    assert sensor1.device_info["identifiers"] == {(DOMAIN, "123")}

    sensor2 = SonnenInternalSensor(main_coordinator, sonnen_coord, "StringKey", "T", None, None)
    assert sensor2.state == "Status"

    sensor3 = SonnenInternalSensor(main_coordinator, sonnen_coord, "MissingKey", "T", None, None)
    assert sensor3.state is None

    sonnen_coord.data["BadFloat"] = "NotAFloat"
    sensor4 = SonnenInternalSensor(main_coordinator, sonnen_coord, "BadFloat", "T", None, "power")
    assert sensor4.state == "NotAFloat"

    # Testa inverterad sensor
    sensor5 = SonnenInternalSensor(main_coordinator, sonnen_coord, "TestKey", "T", "W", "power", invert=True)
    assert sensor5.state == -12.5

def test_sonnen_virtual_load_sensor():
    main_coordinator = MagicMock(api_key="123")
    sonnen_coord = MagicMock(data={"Consumption_W": "2000", "Production_W": "500"})

    sensor = SonnenVirtualLoadSensor(main_coordinator, sonnen_coord)
    assert sensor.state == 1500.0
    assert sensor.device_info["identifiers"] == {(DOMAIN, "123")}

    sonnen_coord.data = {}
    assert sensor.state is None

    sonnen_coord.data = {"Consumption_W": "Bad", "Production_W": "Data"}
    assert sensor.state is None

def test_battery_light_virtual_load_sensor_extra():
    coordinator = MagicMock(api_key="123")
    delattr(coordinator, "peak_guard")
    sensor = BatteryLightVirtualLoadSensor(coordinator)

    assert sensor.device_info["identifiers"] == {(DOMAIN, "123")}
    assert sensor.state is None

    coordinator.peak_guard = MagicMock(config={"virtual_load_sensor": "sensor.custom_load"})
    state_obj = MagicMock(state="1234")
    coordinator.hass.states.get.return_value = state_obj

    assert sensor.state == 1234.0

    state_obj.state = "bad_val"
    assert sensor.state is None

    coordinator.peak_guard.config = {
        "virtual_load_sensor": None,
        "grid_sensor": "sensor.grid",
        "battery_power_sensor": "sensor.bat",
        "grid_sensor_invert": False
    }
    coordinator.hass.states.get.return_value = MagicMock(state="bad_val")
    assert sensor.state == 0.0

    coordinator.hass.states.get.return_value = None
    assert sensor.state == 0.0

def test_ai_summary_sensor():
    """Testar att AI-sensorn hanterar 255-teckensgränsen genom att spara texten i attribut."""
    coordinator = MagicMock(api_key="123")
    coordinator.data = {
        "ai_summary": "Detta är en jättelång text som förklarar exakt vad batteriet har gjort under dagen..."
    }

    sensor = BatteryLightAISummarySensor(coordinator)

    # Statusen ska bara vara kort
    assert sensor.state == "Tillgänglig"

    # Texten ligger skyddad i ett attribut
    attrs = sensor.extra_state_attributes
    assert "summary_text" in attrs
    assert "jättelång text" in attrs["summary_text"]

    # Testa när data saknas
    coordinator.data = None
    assert sensor.state == "Väntar på data"
    assert sensor.extra_state_attributes == {}

def test_dynamic_export_limit_sensor_none():
    """Testa att sensorn hanterar None (Molnet lägger sig inte i) korrekt."""
    coordinator = MagicMock()
    coordinator.api_key = "test_key"
    coordinator.data = {"dynamic_export_limit_kw": None}

    sensor = BatteryLightDynamicExportLimitSensor(coordinator)

    assert sensor.state is None
    assert sensor.extra_state_attributes["limit_active"] is False
    assert sensor.extra_state_attributes["status_text"] == "Unlimited"

def test_dynamic_export_limit_sensor_zero():
    """Testa att sensorn hanterar 0.0 (Zero Export) korrekt."""
    coordinator = MagicMock()
    coordinator.api_key = "test_key"
    coordinator.data = {"dynamic_export_limit_kw": 0.0}

    sensor = BatteryLightDynamicExportLimitSensor(coordinator)

    assert sensor.state == 0.0
    assert sensor.extra_state_attributes["limit_active"] is True
    assert sensor.extra_state_attributes["status_text"] == "0.0 kW"

def test_dynamic_export_limit_sensor_value():
    """Testa att sensorn hanterar ett reellt värde korrekt (Partiell gräns)."""
    coordinator = MagicMock()
    coordinator.api_key = "test_key"
    coordinator.data = {"dynamic_export_limit_kw": 2.5}

    sensor = BatteryLightDynamicExportLimitSensor(coordinator)

    assert sensor.state == 2.5
    assert sensor.extra_state_attributes["limit_active"] is True
    assert sensor.extra_state_attributes["status_text"] == "2.5 kW"

def test_dynamic_export_limit_sensor_empty_data():
    """Testa att sensorn inte kraschar om data saknas."""
    coordinator = MagicMock()
    coordinator.api_key = "test_key"
    coordinator.data = None

    sensor = BatteryLightDynamicExportLimitSensor(coordinator)

    assert sensor.state is None
    assert sensor.extra_state_attributes["limit_active"] is False
    assert sensor.extra_state_attributes["status_text"] == "Unlimited"

def test_water_heater_reason_sensor():
    coordinator = MagicMock()
    coordinator.api_key = "test_key"
    coordinator.data = {
        "water_heater_reason": "Solöverskott (1.4 kW) | Batteri 94%"
    }
    entry = MagicMock(entry_id="entry_xyz")

    sensor = BatteryOptimizerWaterHeaterReasonSensor(coordinator, entry)
    assert sensor.native_value == "Solöverskott (1.4 kW) | Batteri 94%"
    assert sensor.state == "Solöverskott (1.4 kW) | Batteri 94%"
    assert sensor._attr_unique_id == "test_key_water_heater_reason"
    assert sensor._attr_has_entity_name is True
    assert sensor._attr_translation_key == "water_heater_reason"
    assert sensor._attr_entity_category == EntityCategory.DIAGNOSTIC

    # Test without entry
    sensor_no_entry = BatteryOptimizerWaterHeaterReasonSensor(coordinator)
    assert sensor_no_entry._attr_unique_id == "test_key_water_heater_reason"

    # Test with default fallback when reason key is missing in non-empty dict
    coordinator.data = {"action": "HOLD"}
    assert sensor.native_value == "Normal"

    # Test with no data at all (or empty dict)
    coordinator.data = None
    assert sensor.native_value == "Okänd"

    # Test device info
    assert sensor.device_info["identifiers"] == {(DOMAIN, "test_key")}

def test_sonnen_control_mode_sensor_modern():
    """Testar SonnenControlModeSensor när modernt EMS är aktivt."""
    main_coordinator = MagicMock()
    main_coordinator.api_key = "test_sonnen_key"
    battery_api = MagicMock()
    battery_api.is_modern_ems = True
    battery_api.supports_bess_export_limit = True
    battery_api.software_version = "1.35.14"
    main_coordinator.battery_api = battery_api
    main_coordinator.data = {"client_mode": "ACTIVE"}

    sonnen_coord = MagicMock()
    sonnen_coord.data = {
        "site_limits": {
            "p_gcp_max_import_limit": 4500,
            "p_gcp_max_export_limit": 0,
            "p_bess_inv_max_export_limit": 0,
            "p_bess_inv_max_import_limit": 3300,
        }
    }

    sensor = SonnenControlModeSensor(main_coordinator, sonnen_coord)
    assert sensor.state == "Site Power Limits (EMS v1.35+)"
    assert sensor.entity_id == "sensor.battery_optimizer_sonnen_control_mode"
    assert sensor.unique_id == "test_sonnen_key_sonnen_control_mode"
    assert sensor.extra_state_attributes["software_version"] == "1.35.14"
    assert sensor.extra_state_attributes["active_gcp_import_limit"] == 4500
    assert sensor.extra_state_attributes["active_gcp_export_limit"] == 0
    assert sensor.extra_state_attributes["active_bess_export_limit"] == 0
    assert sensor.extra_state_attributes["active_bess_import_limit"] == 3300

def test_sonnen_control_mode_sensor_legacy():
    """Testar SonnenControlModeSensor när legacy-läge körs."""
    main_coordinator = MagicMock()
    main_coordinator.api_key = "test_sonnen_key"
    battery_api = MagicMock()
    battery_api.is_modern_ems = False
    battery_api.supports_bess_export_limit = False
    battery_api.software_version = "1.30.0"
    main_coordinator.battery_api = battery_api
    main_coordinator.data = {"client_mode": "ACTIVE"}

    sonnen_coord = MagicMock()
    sonnen_coord.data = {}

    sensor = SonnenControlModeSensor(main_coordinator, sonnen_coord)
    assert sensor.state == "Legacy (Manual Mode)"
    assert sensor.extra_state_attributes["software_version"] == "1.30.0"
    assert sensor.extra_state_attributes["active_gcp_import_limit"] is None
    assert sensor.extra_state_attributes["active_gcp_export_limit"] is None
    assert sensor.extra_state_attributes["active_bess_export_limit"] is None


def _modern_unverified_sensor(client_mode):
    main_coordinator = MagicMock()
    main_coordinator.api_key = "test_sonnen_key"
    battery_api = MagicMock()
    battery_api.is_modern_ems = True
    battery_api.supports_bess_export_limit = False
    battery_api.software_version = "1.40.5"
    main_coordinator.battery_api = battery_api
    main_coordinator.data = {"client_mode": client_mode}
    sonnen_coord = MagicMock()
    sonnen_coord.data = {"site_limits": {"p_gcp_max_import_limit": None}}
    return SonnenControlModeSensor(main_coordinator, sonnen_coord)


def test_sonnen_control_mode_sensor_active_modern_unverified():
    """Aktivt läge, modern firmware men PUT-probe ej lyckad ännu -> ej verifierad."""
    sensor = _modern_unverified_sensor("ACTIVE")
    assert sensor.state == "Legacy (Site Limits ej verifierad)"
    attrs = sensor.extra_state_attributes
    assert attrs["client_mode"] == "ACTIVE"
    assert attrs["firmware_supports_site_limits"] is True
    assert attrs["site_limits_verified"] is False


def test_sonnen_control_mode_sensor_passive_modern_unverified():
    """Passivt läge (Homey styr): HA proberar aldrig -> Legacy (Manual Mode), inte Site Limits."""
    sensor = _modern_unverified_sensor("PASSIVE")
    assert sensor.state == "Legacy (Manual Mode)"
    attrs = sensor.extra_state_attributes
    assert attrs["client_mode"] == "PASSIVE"
    assert attrs["firmware_supports_site_limits"] is True
    assert attrs["site_limits_verified"] is False
    assert attrs["software_version"] == "1.40.5"


def test_sensors_localized_fallbacks_english():
    """Testar att lokala fallback- och statustexter i sensor.py följer valt språk 'en'."""
    from custom_components.battery_optimizer_light_plus.const import CONF_LANGUAGE, DEFAULT_AI_SUMMARY_EN
    from custom_components.battery_optimizer_light_plus.sensor import (
        BatteryLightEVScheduleSensor,
        BatteryLightStatusSensor,
    )

    coordinator = MagicMock()
    coordinator.api_key = "test_en_key"
    coordinator.config = {CONF_LANGUAGE: "en"}
    coordinator.data = None
    coordinator.ev_schedules = {}

    # VVB Orsak fallback
    vvb_sensor = BatteryOptimizerWaterHeaterReasonSensor(coordinator)
    assert vvb_sensor.native_value == "Unknown"

    # AI Summary fallback & state
    ai_sensor = BatteryLightAISummarySensor(coordinator)
    assert ai_sensor.state == "Waiting for data"
    coordinator.data = {"action": "IDLE"}
    assert ai_sensor.extra_state_attributes["summary_text"] == DEFAULT_AI_SUMMARY_EN
    coordinator.data = {"ai_summary": "Today's plan looks great."}
    assert ai_sensor.state == "Available"

    # EV Schedule state (0, 1, 2 bilar)
    ev_sensor = BatteryLightEVScheduleSensor(coordinator)
    assert ev_sensor.state == "No schedules"
    coordinator.ev_schedules = {"Car 1": [{"start": "01:00"}]}
    assert ev_sensor.state == "1 car scheduled"
    coordinator.ev_schedules = {"Car 1": [{"start": "01:00"}], "Car 2": [{"start": "02:00"}]}
    assert ev_sensor.state == "2 cars scheduled"

    # PeakGuard Status fallback vid lokal EV-paus
    coordinator.data = {"client_mode": "ACTIVE", "is_active": True, "is_peak_shaving_active": True}
    coordinator.peak_guard = MagicMock(
        is_active=False, in_maintenance=False, maintenance_reason=None, ev_charging_paused=True
    )
    status_sensor = BatteryLightStatusSensor(coordinator)
    assert status_sensor.state == "Paused (EV Charging)"
    assert status_sensor._attr_entity_registry_enabled_default is False


@pytest.mark.parametrize(
    ("pg_status", "expected_state", "expected_icon"),
    [
        (
            {
                "state": "off",
                "is_enabled": False,
                "is_intervening_now": False,
                "active_limit_kw": None,
                "is_peak_period": False,
                "trigger_kind": None,
                "last_intervention_at": None,
                "last_intervention_power_kw": None,
                "message": None,
            },
            "off",
            "mdi:shield-off",
        ),
        (
            {
                "state": "armed",
                "is_enabled": True,
                "is_intervening_now": False,
                "active_limit_kw": None,
                "is_peak_period": False,
                "trigger_kind": None,
                "last_intervention_at": None,
                "last_intervention_power_kw": None,
                "message": None,
            },
            "armed",
            "mdi:shield-check",
        ),
        (
            {
                "state": "intervening",
                "is_enabled": True,
                "is_intervening_now": True,
                "active_limit_kw": 4.5,
                "is_peak_period": True,
                "trigger_kind": "tariff",
                "last_intervention_at": "2026-12-01T15:15:00Z",
                "last_intervention_power_kw": 5.2,
                "message": None,
            },
            "intervening",
            "mdi:shield-alert",
        ),
        (
            {
                "state": "recent",
                "is_enabled": True,
                "is_intervening_now": False,
                "active_limit_kw": 4.5,
                "is_peak_period": True,
                "trigger_kind": "main_fuse",
                "last_intervention_at": "2026-12-01T15:15:00Z",
                "last_intervention_power_kw": 11.4,
                "message": None,
            },
            "recent",
            "mdi:shield-refresh",
        ),
    ],
)
def test_peak_guard_state_sensor_all_states(pg_status, expected_state, expected_icon):
    """Testar alla fyra ADR-049-tillstånd (inkl. pausad låglasttid med active_limit_kw=None)."""
    coordinator = MagicMock()
    coordinator.api_key = "pg_key"
    coordinator.data = {"graph_data": {"peak_guard_status": pg_status}}

    sensor = BatteryLightPeakGuardStateSensor(coordinator)
    assert sensor._attr_unique_id == "pg_key_peak_guard_state"
    assert sensor._attr_translation_key == "peak_guard_state"
    assert sensor._attr_entity_category == EntityCategory.DIAGNOSTIC
    assert sensor._attr_options == ["off", "armed", "intervening", "recent"]
    assert sensor.native_value == expected_state
    assert sensor.icon == expected_icon
    assert sensor.extra_state_attributes == {
        "is_enabled": pg_status["is_enabled"],
        "is_intervening_now": pg_status["is_intervening_now"],
        "active_limit_kw": pg_status["active_limit_kw"],
        "is_peak_period": pg_status["is_peak_period"],
        "trigger_kind": pg_status["trigger_kind"],
        "last_intervention_at": pg_status["last_intervention_at"],
        "last_intervention_power_kw": pg_status["last_intervention_power_kw"],
    }


def test_peak_guard_state_sensor_missing_or_legacy_backend():
    """Bakåtkompatibilitet: saknat peak_guard_status-fält eller None-data ger None och tomt attribut-dict."""
    coordinator = MagicMock()
    coordinator.api_key = "pg_key"
    sensor = BatteryLightPeakGuardStateSensor(coordinator)

    # 1. coordinator.data saknas
    coordinator.data = None
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {}
    assert sensor.icon == "mdi:shield-outline"

    # 2. Äldre backend utan peak_guard_status i /ha_graph_data
    coordinator.data = {"graph_data": {"history": [], "forecast": []}}
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {}

    # 3. Okänt state-värde ignoreras graciöst
    coordinator.data = {"graph_data": {"peak_guard_status": {"state": "unknown_future_state"}}}
    assert sensor.native_value is None


def test_only_actual_soc_uses_battery_device_class():
    """Endast verklig batterinivå (SoC) får ha SensorDeviceClass.BATTERY så HA visar rätt batteriikon på enheten."""
    from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
    from custom_components.battery_optimizer_light_plus.batteries.sonnen.sensor import (
        build_sensor_entities,
    )

    coordinator = MagicMock()
    coordinator.api_key = "soc_key"
    coordinator.data = {"min_soc_buffer": 0.0}

    buffer_sensor = BatteryLightBufferSensor(coordinator)
    assert getattr(buffer_sensor, "_attr_device_class", None) != SensorDeviceClass.BATTERY

    sonnen_coord = MagicMock()
    sonnen_coord.data = {"USOC": 8, "EM_USOC": "5"}
    sonnen_entities = build_sensor_entities(coordinator, sonnen_coord)

    battery_class_entities = [
        e for e in sonnen_entities
        if getattr(e, "_attr_device_class", None) == SensorDeviceClass.BATTERY
    ]
    assert len(battery_class_entities) == 1
    assert battery_class_entities[0]._key == "USOC"
    assert battery_class_entities[0].state == 8.0

    backup_reserve = next(e for e in sonnen_entities if getattr(e, "_key", None) == "EM_USOC")
    assert backup_reserve._attr_device_class is None
    assert backup_reserve._attr_state_class == SensorStateClass.MEASUREMENT
    assert backup_reserve._attr_icon == "mdi:battery-lock"
    assert backup_reserve.state == 5.0



def test_forecast_fallback_reasons_on_decision_sensors():
    """Reservläges-orsaker vid Nord Pool-bortfall visas som normala IDLE/HOLD-beslut på sensorerna."""
    from custom_components.battery_optimizer_light_plus.sensor import BatteryLightStatusSensor

    coordinator = MagicMock()
    coordinator.api_key = "forecast_key"
    coordinator.config = {}
    coordinator.inverter_online = True
    coordinator.inverter_error = None
    coordinator.peak_guard = MagicMock(
        is_active=False,
        in_maintenance=False,
        maintenance_reason=None,
        ev_charging_paused=False,
    )

    action_sensor = BatteryLightActionSensor(coordinator)
    reason_sensor = BatteryLightReasonSensor(coordinator)
    status_sensor = BatteryLightStatusSensor(coordinator)

    base = {
        "client_mode": "ACTIVE",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    # 1. Reservläge IDLE (svenska)
    coordinator.data = {
        **base,
        "action": "IDLE",
        "reason": "Nord Pool-priser saknas, egenförbrukning enligt prisprognos",
        "reason_code": "forecast_fallback_self_consumption",
    }
    assert action_sensor.state == "IDLE"
    assert reason_sensor.state == "Nord Pool-priser saknas, egenförbrukning enligt prisprognos"
    assert reason_sensor.extra_state_attributes["reason_code"] == "forecast_fallback_self_consumption"
    assert status_sensor.state == "Monitoring"
    assert status_sensor.extra_state_attributes["reason_code"] == "forecast_fallback_self_consumption"

    # 2. Reservläge HOLD (engelska)
    coordinator.data = {
        **base,
        "action": "HOLD",
        "reason": "Nord Pool prices missing, saving battery per price forecast",
        "reason_code": "forecast_fallback_saving_battery",
    }
    assert action_sensor.state == "HOLD"
    assert reason_sensor.state == "Nord Pool prices missing, saving battery per price forecast"
    assert reason_sensor.extra_state_attributes["reason_code"] == "forecast_fallback_saving_battery"
    assert status_sensor.state == "Monitoring"
