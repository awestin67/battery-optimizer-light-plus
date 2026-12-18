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
from custom_components.battery_optimizer_light_plus.binary_sensor import (
    async_setup_entry, HuaweiConnectionSensor, SonnenConnectionSensor,
    BatteryOptimizerWaterHeaterBoostBinarySensor,
    BatteryLightPeakGuardInterveningBinarySensor,
)
from custom_components.battery_optimizer_light_plus.const import (
    DOMAIN, CONF_BATTERY_TYPE, BATTERY_TYPE_HUAWEI, BATTERY_TYPE_SONNEN
)

@pytest.mark.asyncio
async def test_binary_sensor_setup_entry_sonnen():
    hass = MagicMock()
    entry = MagicMock()
    entry.data = {CONF_BATTERY_TYPE: BATTERY_TYPE_SONNEN}
    coordinator = MagicMock()
    hass.data = {DOMAIN: {entry.entry_id: coordinator}}

    async_add_entities = MagicMock()
    await async_setup_entry(hass, entry, async_add_entities)

    entities = async_add_entities.call_args[0][0]
    assert any(isinstance(e, BatteryOptimizerWaterHeaterBoostBinarySensor) for e in entities)
    assert any(isinstance(e, BatteryLightPeakGuardInterveningBinarySensor) for e in entities)
    assert any(isinstance(e, SonnenConnectionSensor) for e in entities)

@pytest.mark.asyncio
async def test_binary_sensor_setup_entry_huawei():
    hass = MagicMock()
    entry = MagicMock()
    entry.data = {CONF_BATTERY_TYPE: BATTERY_TYPE_HUAWEI}
    coordinator = MagicMock()
    hass.data = {DOMAIN: {entry.entry_id: coordinator}}

    async_add_entities = MagicMock()
    await async_setup_entry(hass, entry, async_add_entities)

    entities = async_add_entities.call_args[0][0]
    assert any(isinstance(e, BatteryOptimizerWaterHeaterBoostBinarySensor) for e in entities)
    assert any(isinstance(e, HuaweiConnectionSensor) for e in entities)

def test_water_heater_boost_binary_sensor():
    coordinator = MagicMock()
    coordinator.api_key = "12345"
    coordinator.data = {
        "water_heater_boost": True,
        "water_heater_reason": "Solöverskott (1.4 kW) | Batteri 94%"
    }
    entry = MagicMock(entry_id="entry_abc")

    sensor = BatteryOptimizerWaterHeaterBoostBinarySensor(coordinator, entry)
    assert sensor.is_on is True
    assert sensor.extra_state_attributes == {"reason": "Solöverskott (1.4 kW) | Batteri 94%"}
    assert sensor._attr_unique_id == "12345_water_heater_boost"
    assert sensor._attr_has_entity_name is True
    assert sensor._attr_translation_key == "water_heater_boost"

    # Test without entry and with False boost
    sensor_no_entry = BatteryOptimizerWaterHeaterBoostBinarySensor(coordinator)
    coordinator.data["water_heater_boost"] = False
    assert sensor_no_entry.is_on is False
    assert sensor_no_entry._attr_unique_id == "12345_water_heater_boost"

    # Test with no data
    coordinator.data = None
    assert sensor.is_on is False
    assert sensor.extra_state_attributes == {"reason": "Väntar på data"}

    # Test device info
    assert sensor.device_info["identifiers"] == {(DOMAIN, "12345")}


@pytest.mark.asyncio
async def test_huawei_connection_sensor():
    coordinator = MagicMock()
    coordinator.config = {"soc_sensor": "sensor.soc"}
    coordinator.hass.states.get.return_value = MagicMock(state="50")

    sensor = HuaweiConnectionSensor(coordinator)
    assert sensor.is_on is True

    coordinator.hass.states.get.return_value = MagicMock(state="unavailable")
    assert sensor.is_on is False

    patch_target = "custom_components.battery_optimizer_light_plus.binary_sensor.async_track_state_change_event"
    with patch(patch_target) as mock_track:
        await sensor.async_added_to_hass()
        mock_track.assert_called_once()

@pytest.mark.asyncio
async def test_huawei_connection_sensor_no_soc_entity():
    coordinator = MagicMock()
    coordinator.config = {"soc_sensor": None}

    sensor = HuaweiConnectionSensor(coordinator)
    assert sensor.is_on is False

    await sensor.async_added_to_hass() # Ska köras utan fel, men inte binda någon lyssnare

def test_huawei_connection_sensor_device_info():
    coordinator = MagicMock()
    coordinator.api_key = "12345"
    sensor = HuaweiConnectionSensor(coordinator)

    assert sensor.device_info["identifiers"] == {(DOMAIN, "12345")}
    assert sensor.device_info["name"] == "Battery Optimizer Light Plus"

def test_huawei_connection_sensor_update_state():
    coordinator = MagicMock()
    sensor = HuaweiConnectionSensor(coordinator)
    sensor.async_write_ha_state = MagicMock()

    sensor._update_state(None)
    sensor.async_write_ha_state.assert_called_once()

def test_sonnen_connection_sensor():
    main_coordinator = MagicMock()
    main_coordinator.api_key = "12345"
    sonnen_coord = MagicMock()

    sensor = SonnenConnectionSensor(main_coordinator, sonnen_coord)

    sonnen_coord.last_update_success = True
    assert sensor.available is True
    assert sensor.is_on is True

    sonnen_coord.last_update_success = False
    assert sensor.available is True
    assert sensor.is_on is False

def test_sonnen_connection_sensor_device_info():
    main_coordinator = MagicMock()
    main_coordinator.api_key = "12345"
    sonnen_coord = MagicMock()
    sensor = SonnenConnectionSensor(main_coordinator, sonnen_coord)

    assert sensor.device_info["identifiers"] == {(DOMAIN, "12345")}
    assert sensor.device_info["name"] == "Battery Optimizer Light Plus"


def test_water_heater_boost_binary_sensor_english_fallback():
    """Testar att VVB Boost-attributets fallback-text följer valt språk 'en'."""
    from custom_components.battery_optimizer_light_plus.const import CONF_LANGUAGE

    coordinator = MagicMock()
    coordinator.api_key = "12345"
    coordinator.config = {CONF_LANGUAGE: "en"}
    coordinator.data = None

    sensor = BatteryOptimizerWaterHeaterBoostBinarySensor(coordinator)
    assert sensor.is_on is False
    assert sensor.extra_state_attributes == {"reason": "Waiting for data"}


def test_peak_guard_intervening_binary_sensor():
    """Testar binary_sensor.peak_guard_intervening för aktivt ingripande, vila och äldre backend."""
    coordinator = MagicMock()
    coordinator.api_key = "12345"

    sensor = BatteryLightPeakGuardInterveningBinarySensor(coordinator)
    assert sensor._attr_unique_id == "12345_peak_guard_intervening"
    assert sensor._attr_translation_key == "peak_guard_intervening"
    assert sensor.device_info["identifiers"] == {(DOMAIN, "12345")}

    # 1. Aktivt ingripande
    coordinator.data = {
        "graph_data": {
            "peak_guard_status": {
                "state": "intervening",
                "is_intervening_now": True,
            }
        }
    }
    assert sensor.is_on is True

    # 2. Armed / vila
    coordinator.data = {
        "graph_data": {
            "peak_guard_status": {
                "state": "armed",
                "is_intervening_now": False,
            }
        }
    }
    assert sensor.is_on is False

    # 3. Saknat peak_guard_status (äldre backend)
    coordinator.data = {"graph_data": {"history": []}}
    assert sensor.is_on is False

    # 4. None-data
    coordinator.data = None
    assert sensor.is_on is False


@pytest.mark.asyncio
async def test_ev_active_binary_sensor_setup_and_multi_slot_behavior():
    """Testar att EV-binärsensorer registreras per konfigurerad bil och växlar korrekt mellan delblock."""
    from datetime import datetime, timezone
    from custom_components.battery_optimizer_light_plus.binary_sensor import (
        BatteryLightEVActiveBinarySensor,
    )
    from custom_components.battery_optimizer_light_plus.const import (
        CONF_EV_C1_NAME,
        CONF_EV_C1_TARGET_KWH,
        CONF_EV_C2_NAME,
    )

    # 1. Registrering i async_setup_entry: bara konfigurerade bilar skapas
    hass = MagicMock()
    entry = MagicMock()
    entry.data = {
        CONF_BATTERY_TYPE: BATTERY_TYPE_SONNEN,
        CONF_EV_C1_NAME: "Gladys R5",
        CONF_EV_C1_TARGET_KWH: "input_number.ev1_kwh",
        CONF_EV_C2_NAME: "Skoda",
    }
    coordinator = MagicMock()
    coordinator.api_key = "12345"
    coordinator.config = dict(entry.data)
    hass.data = {DOMAIN: {entry.entry_id: coordinator}}

    async_add_entities = MagicMock()
    await async_setup_entry(hass, entry, async_add_entities)
    entities = async_add_entities.call_args[0][0]
    ev_sensors = [e for e in entities if isinstance(e, BatteryLightEVActiveBinarySensor)]
    assert len(ev_sensors) == 2
    assert ev_sensors[0].entity_id == "binary_sensor.optimizer_light_ev_car1_active"
    assert ev_sensors[1].entity_id == "binary_sensor.optimizer_light_ev_car2_active"

    # 2. Utvärdering före block 1, under block 1, i pausen, och under block 2 (fryst tid)
    sensor_c1 = ev_sensors[0]
    coordinator.ev_preliminary_cars = {"car1"}
    coordinator.ev_schedules = {
        "gladys r5": [  # skiftlägesokänslig matchning
            {"start": "2026-12-18T23:30:00+01:00", "end": "2026-12-19T00:00:00+01:00", "charge_kw": 9.9},
            {"start": "2026-12-19T02:30:00+01:00", "end": "2026-12-19T03:15:00+01:00", "charge_kw": 9.9},
        ]
    }

    patch_dt = "custom_components.battery_optimizer_light_plus.binary_sensor.dt_util"
    with patch(patch_dt) as mock_dt:
        # Kl 23:00+01 (22:00 UTC): Före block 1 -> OFF, next_start = block 1
        mock_dt.utcnow.return_value = datetime(2026, 12, 18, 22, 0, 0, tzinfo=timezone.utc)
        assert sensor_c1.is_on is False
        attrs = sensor_c1.extra_state_attributes
        assert attrs["car_name"] == "Gladys R5"
        assert attrs["target_kw"] == 0.0
        assert attrs["current_start"] is None
        assert attrs["next_start"] == "2026-12-18T23:30:00+01:00"
        assert attrs["is_preliminary"] is True

        # Kl 23:30+01 (22:30 UTC): Inne i block 1 -> ON, target_kw=9.9, next_start=block 2
        mock_dt.utcnow.return_value = datetime(2026, 12, 18, 22, 30, 0, tzinfo=timezone.utc)
        assert sensor_c1.is_on is True
        attrs = sensor_c1.extra_state_attributes
        assert attrs["target_kw"] == 9.9
        assert attrs["current_start"] == "2026-12-18T23:30:00+01:00"
        assert attrs["current_end"] == "2026-12-19T00:00:00+01:00"
        assert attrs["next_start"] == "2026-12-19T02:30:00+01:00"

        # Kl 00:00+01 (23:00 UTC): Exakt vid slutet av block 1 (paus) -> OFF
        mock_dt.utcnow.return_value = datetime(2026, 12, 18, 23, 0, 0, tzinfo=timezone.utc)
        assert sensor_c1.is_on is False
        assert sensor_c1.extra_state_attributes["target_kw"] == 0.0
        assert sensor_c1.extra_state_attributes["next_start"] == "2026-12-19T02:30:00+01:00"

        # Kl 02:45+01 (01:45 UTC): Inne i block 2 -> ON, next_start=None
        mock_dt.utcnow.return_value = datetime(2026, 12, 19, 1, 45, 0, tzinfo=timezone.utc)
        assert sensor_c1.is_on is True
        attrs = sensor_c1.extra_state_attributes
        assert attrs["target_kw"] == 9.9
        assert attrs["next_start"] is None

    # 3. Minut-timer registreras vid async_added_to_hass och uppdaterar state vid tick
    sensor_c1.hass = hass
    sensor_c1.async_write_ha_state = MagicMock()
    patch_tick = "custom_components.battery_optimizer_light_plus.binary_sensor.async_track_time_change"
    with patch(patch_tick) as mock_track_time:
        await sensor_c1.async_added_to_hass()
        mock_track_time.assert_called_once()
        sensor_c1._handle_time_tick(None)
        sensor_c1.async_write_ha_state.assert_called_once()


@pytest.mark.asyncio
async def test_ev_active_binary_sensor_setup_with_mapping_proxy_type():
    """Regressionstest: ConfigEntry.data och .options är MappingProxyType i riktiga HA, inte dict."""
    from types import MappingProxyType
    from custom_components.battery_optimizer_light_plus.binary_sensor import (
        BatteryLightEVActiveBinarySensor,
    )
    from custom_components.battery_optimizer_light_plus.const import (
        CONF_EV_C1_CABLE_CONNECTED,
        CONF_EV_C2_NAME,
    )

    hass = MagicMock()
    entry = MagicMock()
    entry.data = MappingProxyType({
        CONF_BATTERY_TYPE: BATTERY_TYPE_SONNEN,
        CONF_EV_C1_CABLE_CONNECTED: "binary_sensor.car1_cable",
    })
    entry.options = MappingProxyType({
        CONF_EV_C2_NAME: "Bil 2",
    })
    coordinator = MagicMock()
    coordinator.api_key = "12345"
    coordinator.config = {**entry.data, **entry.options}
    hass.data = {DOMAIN: {entry.entry_id: coordinator}}

    async_add_entities = MagicMock()
    await async_setup_entry(hass, entry, async_add_entities)
    entities = async_add_entities.call_args[0][0]
    ev_sensors = [e for e in entities if isinstance(e, BatteryLightEVActiveBinarySensor)]
    assert len(ev_sensors) == 2
    assert ev_sensors[0].entity_id == "binary_sensor.optimizer_light_ev_car1_active"
    assert ev_sensors[1].entity_id == "binary_sensor.optimizer_light_ev_car2_active"



