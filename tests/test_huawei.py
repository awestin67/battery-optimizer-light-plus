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

import time

import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from custom_components.battery_optimizer_light_plus.battery_factory import create_battery_api
from homeassistant.exceptions import ServiceNotFound
from custom_components.battery_optimizer_light_plus.batteries.huawei.huawei import HuaweiBattery
from custom_components.battery_optimizer_light_plus.const import (
    CONF_BATTERY_TYPE,
    BATTERY_TYPE_HUAWEI,
    CONF_BATTERY_DEVICE_ID,
    CONF_DEVICE_STATUS_ENTITY,
    CONF_SOC_SENSOR,
)

@pytest.mark.asyncio
async def test_create_huawei_battery():
    """Test the instantiation of HuaweiBattery through the factory."""
    hass = MagicMock()
    config = {
        CONF_BATTERY_TYPE: BATTERY_TYPE_HUAWEI,
        CONF_BATTERY_DEVICE_ID: "test_device_id",
        CONF_DEVICE_STATUS_ENTITY: "sensor.huawei_status",
        CONF_SOC_SENSOR: "sensor.huawei_soc",
    }

    battery_api = create_battery_api(hass, config)

    assert isinstance(battery_api, HuaweiBattery)

@pytest.fixture
def huawei_battery():
    """Skapar en instans av HuaweiBattery med en mockad Home Assistant."""
    hass = MagicMock()
    hass.services.async_call = AsyncMock()
    hass.services.has_service = MagicMock(return_value=True)
    hass.states.get = MagicMock()
    return HuaweiBattery(
        hass=hass,
        device_id="test_device_id",
        soc_entity="sensor.huawei_soc",
        grid_entity="sensor.huawei_grid",
        invert_grid=True
    )

@pytest.mark.asyncio
async def test_get_status_text(huawei_battery):
    """Testar att enhetsstatus hämtas korrekt för PeakGuard."""
    huawei_battery._device_status_entity = "sensor.huawei_status"
    mock_state = MagicMock()
    mock_state.state = "On-grid"
    huawei_battery._hass.states.get.return_value = mock_state

    status = await huawei_battery.get_status_text()
    assert status == "On-grid"
    huawei_battery._hass.states.get.assert_called_with("sensor.huawei_status")

@pytest.mark.asyncio
async def test_get_current_soc_valid(huawei_battery):
    """Testar att SoC hämtas korrekt när sensorn har ett giltigt värde."""
    mock_state = MagicMock()
    mock_state.state = "45.5"
    huawei_battery._hass.states.get.return_value = mock_state

    soc = await huawei_battery.get_current_soc()
    assert soc == 45.5
    huawei_battery._hass.states.get.assert_called_once_with("sensor.huawei_soc")

@pytest.mark.asyncio
async def test_get_current_soc_invalid(huawei_battery):
    """Testar att get_current_soc returnerar None om sensorn är ogiltig."""
    mock_state = MagicMock()
    mock_state.state = "unavailable"
    huawei_battery._hass.states.get.return_value = mock_state

    soc = await huawei_battery.get_current_soc()
    assert soc is None

@pytest.mark.asyncio
async def test_get_house_consumption(huawei_battery):
    """Testar att husförbrukningen hämtas från registret om den finns."""
    with patch("homeassistant.helpers.entity_registry.async_get"), \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):

        mock_entry = MagicMock()
        mock_entry.domain = "sensor"
        mock_entry.translation_key = "load_power"
        mock_entry.entity_id = "sensor.huawei_house_consumption"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "1500"
        huawei_battery._hass.states.get.return_value = mock_state

        consumption = await huawei_battery.get_house_consumption()
        assert consumption == 1500.0

@pytest.mark.asyncio
async def test_get_house_consumption_sdongle(huawei_battery):
    """Testar att husförbrukningen från SDongle konverteras från kW till W."""
    with patch("homeassistant.helpers.entity_registry.async_get"), \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):

        mock_entry = MagicMock()
        mock_entry.domain = "sensor"
        mock_entry.translation_key = "sdongle_load_power"
        mock_entry.entity_id = "sensor.huawei_sdongle_consumption"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "1.5" # 1.5 kW
        huawei_battery._hass.states.get.return_value = mock_state

        consumption = await huawei_battery.get_house_consumption()
        assert consumption == 1500.0 # Ska returnera i Watt

@pytest.mark.asyncio
async def test_get_calculated_consumption(huawei_battery):
    """Testar att beräknade lasten räknas ut som Grid + Inverter Active Power när solen skiner."""
    with patch("homeassistant.helpers.entity_registry.async_get"), \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):

        # Inga EMMA/SDongle sensorer finns, bara active_power
        mock_entry = MagicMock()
        mock_entry.domain = "sensor"
        mock_entry.translation_key = "active_power"
        mock_entry.entity_id = "sensor.huawei_active_power"
        mock_entries.return_value = [mock_entry]

        def get_state_side_effect(entity_id):
            mock_state = MagicMock()
            if entity_id == "sensor.huawei_grid":
                mock_state.state = "5000" # Säljer 5000W (Inverteras till -5000 Import pga inställning)
            elif entity_id == "sensor.huawei_active_power":
                mock_state.state = "6500" # Inverter producerar 6500W ut mot hus/nät
            else:
                return None
            return mock_state

        huawei_battery._hass.states.get.side_effect = get_state_side_effect

        consumption = await huawei_battery.get_calculated_consumption()
        # -5000W + 6500W = 1500W
        assert consumption == 1500.0

@pytest.mark.asyncio
async def test_get_calculated_consumption_unavailable_grid(huawei_battery):
    """Testar att get_calculated_consumption returnerar None om grid-sensorn är unavailable."""
    mock_state = MagicMock()
    mock_state.state = "unavailable"
    huawei_battery._hass.states.get.return_value = mock_state
    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        assert await huawei_battery.get_calculated_consumption() is None

@pytest.mark.asyncio
async def test_get_solar_power(huawei_battery):
    """Testar att solproduktionen hämtas och summeras korrekt, inklusive omvandling från kW till W."""
    with patch("homeassistant.helpers.entity_registry.async_get"), \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):

        mock_entry1 = MagicMock()
        mock_entry1.domain = "sensor"
        mock_entry1.translation_key = "inverter_input_power"
        mock_entry1.entity_id = "sensor.huawei_input_power_1"

        mock_entry2 = MagicMock()
        mock_entry2.domain = "sensor"
        mock_entry2.translation_key = "pv_power"
        mock_entry2.entity_id = "sensor.huawei_pv_power_2"

        mock_entries.return_value = [mock_entry1, mock_entry2]

        def get_state_side_effect(entity_id):
            mock_state = MagicMock()
            if entity_id == "sensor.huawei_input_power_1":
                mock_state.state = "2500"
                mock_state.attributes = {"unit_of_measurement": "W"}
            elif entity_id == "sensor.huawei_pv_power_2":
                mock_state.state = "1.5" # 1.5 kW
                mock_state.attributes = {"unit_of_measurement": "kW"}
            else:
                return None
            return mock_state

        huawei_battery._hass.states.get.side_effect = get_state_side_effect

        solar_power = await huawei_battery.get_solar_power()
        # 2500 W + 1.5 kW (1500 W) = 4000.0 W
        assert solar_power == 4000.0

@pytest.mark.asyncio
async def test_get_solar_power_none(huawei_battery):
    """Testar att get_solar_power returnerar None om inga sol-sensorer hittas."""
    with patch("homeassistant.helpers.entity_registry.async_get"), \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):

        mock_entries.return_value = []
        solar_power = await huawei_battery.get_solar_power()
        assert solar_power is None

@pytest.mark.asyncio
async def test_get_solar_power_value_error(huawei_battery):
    """Testar att get_solar_power hanterar ogiltiga värden (ValueError)."""
    with patch("homeassistant.helpers.entity_registry.async_get"), \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_entry = MagicMock()
        mock_entry.domain = "sensor"
        mock_entry.translation_key = "pv_power"
        mock_entry.entity_id = "sensor.huawei_pv_power_error"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "invalid_string"
        huawei_battery._hass.states.get.return_value = mock_state

        solar_power = await huawei_battery.get_solar_power()
        assert solar_power is None

@pytest.mark.asyncio
async def test_apply_action_charge(huawei_battery):
    """Testar att CHARGE översätts till forcible_charge."""
    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        await huawei_battery.apply_action("CHARGE", target_kw=3.5)

    # 3.5 kW ska bli 3500 W
    huawei_battery._hass.services.async_call.assert_called_once_with(
        "huawei_solar", "forcible_charge",
        {"device_id": "test_device_id", "power": 3500, "duration": 60},
        blocking=True
    )

@pytest.mark.asyncio
async def test_apply_action_discharge(huawei_battery):
    """Testar att DISCHARGE översätts till forcible_discharge."""
    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        await huawei_battery.apply_action("DISCHARGE", target_kw=2.0)

    huawei_battery._hass.services.async_call.assert_called_once_with(
        "huawei_solar", "forcible_discharge",
        {"device_id": "test_device_id", "power": 2000, "duration": 60},
        blocking=True
    )


@pytest.mark.asyncio
async def test_apply_action_discharge_clamps_power_to_max_discharge(huawei_battery):
    """Testar att DISCHARGE begränsas mot batteriets konfigurerade maxeffekt."""
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_er_get.return_value = MagicMock()

        mock_entry = MagicMock()
        mock_entry.domain = "number"
        mock_entry.translation_key = "storage_maximum_discharging_power"
        mock_entry.entity_id = "number.batteries_maximum_discharging_power"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "2500"
        mock_state.attributes = {"unit_of_measurement": "W"}
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("DISCHARGE", target_kw=5.0)

        huawei_battery._hass.services.async_call.assert_called_once_with(
            "huawei_solar",
            "forcible_discharge",
            {"device_id": "test_device_id", "power": 2500, "duration": 60},
            blocking=True,
        )


@pytest.mark.asyncio
async def test_apply_action_charge_ignores_changes_within_250w(huawei_battery):
    """Testar att mindre effektändringar inom ±250 W inte skickar upprepade Huawei-kommandon."""
    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        await huawei_battery.apply_action("CHARGE", target_kw=3.0)
        await huawei_battery.apply_action("CHARGE", target_kw=3.2)

    huawei_battery._hass.services.async_call.assert_called_once_with(
        "huawei_solar",
        "forcible_charge",
        {"device_id": "test_device_id", "power": 3000, "duration": 60},
        blocking=True,
    )


@pytest.mark.asyncio
async def test_apply_action_charge_sends_change_over_250w(huawei_battery):
    """Testar att en effektändring större än ±250 W skickar ett nytt Huawei-kommandon."""
    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        await huawei_battery.apply_action("CHARGE", target_kw=3.0)
        await huawei_battery.apply_action("CHARGE", target_kw=3.3)

    assert huawei_battery._hass.services.async_call.await_count == 2
    huawei_battery._hass.services.async_call.assert_any_call(
        "huawei_solar",
        "forcible_charge",
        {"device_id": "test_device_id", "power": 3300, "duration": 60},
        blocking=True,
    )


@pytest.mark.asyncio
async def test_apply_action_charge_cache_does_not_skip_discharge_restore(huawei_battery):
    """Cache för forcible_charge får inte hindra återställning av urladdningsspärren."""
    mock_coord = MagicMock()
    mock_coord.data = {"max_discharge_kw": 4.5}
    huawei_battery._hass.data = {"battery_optimizer_light_plus": {"test_entry": mock_coord}}

    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_er_get.return_value = MagicMock()
        mock_entry = MagicMock()
        mock_entry.domain = "number"
        mock_entry.translation_key = "maximum_discharging_power"
        mock_entry.entity_id = "number.battery_max_discharge"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "0"
        mock_state.attributes = {"max": 5000.0}
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("CHARGE", target_kw=3.0)
        await huawei_battery.apply_action("CHARGE", target_kw=3.2)

        huawei_battery._hass.services.async_call.assert_any_call(
            "number",
            "set_value",
            {"entity_id": "number.battery_max_discharge", "value": 4500.0},
            blocking=True,
        )


@pytest.mark.asyncio
async def test_apply_action_charge_reasserts_after_action_cache_ttl(huawei_battery):
    """Huawei-kommandot återassertas efter cache-TTL trots att effekten är inom ±250 W."""
    huawei_battery._last_applied_action = ("CHARGE", 3000, time.monotonic() - 301)

    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        await huawei_battery.apply_action("CHARGE", target_kw=3.1)

    huawei_battery._hass.services.async_call.assert_called_once_with(
        "huawei_solar",
        "forcible_charge",
        {"device_id": "test_device_id", "power": 3100, "duration": 60},
        blocking=True,
    )

@pytest.mark.asyncio
async def test_apply_action_hold(huawei_battery):
    """Testar att HOLD sätter max urladdning till 0 och stoppar forcible charge."""
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_registry = MagicMock()
        mock_er_get.return_value = mock_registry

        mock_entry = MagicMock()
        mock_entry.domain = "number"
        mock_entry.translation_key = "maximum_discharging_power"
        mock_entry.entity_id = "number.battery_max_discharge"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "5000"
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("HOLD")

        huawei_battery._hass.services.async_call.assert_any_call(
            "number",
            "set_value",
            {"entity_id": "number.battery_max_discharge", "value": 0},
            blocking=True,
        )
        huawei_battery._hass.services.async_call.assert_any_call(
            "huawei_solar",
            "stop_forcible_charge",
            {"device_id": "test_device_id"},
            blocking=True,
        )

@pytest.mark.asyncio
async def test_apply_action_hold_already_zero(huawei_battery):
    """Testar att HOLD inte skickar onödiga set_value=0 om max urladdning redan är 0 (sparar EEPROM)."""
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_registry = MagicMock()
        mock_er_get.return_value = mock_registry

        mock_entry = MagicMock()
        mock_entry.domain = "number"
        mock_entry.translation_key = "maximum_discharging_power"
        mock_entry.entity_id = "number.battery_max_discharge"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "0" # Redan 0
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("HOLD")

        # set_value ska inte anropas för 'number' eftersom gränsen redan är 0
        calls = huawei_battery._hass.services.async_call.call_args_list
        for call in calls:
            assert call[0][0] != "number", "Skickade onödigt set_value kommando trots att gränsen är 0!"

@pytest.mark.asyncio
async def test_apply_action_idle_restores_discharge(huawei_battery):
    """Testar att IDLE återställer max urladdningseffekt om den är 0."""
    # Mocka Coordinator-data för att testa The Restart Trap (Skydd #1)
    mock_coord = MagicMock()
    mock_coord.data = {"max_discharge_kw": 4.5}
    huawei_battery._hass.data = {"battery_optimizer_light_plus": {"test_entry": mock_coord}}

    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_registry = MagicMock()
        mock_er_get.return_value = mock_registry

        mock_entry = MagicMock()
        mock_entry.domain = "number"
        mock_entry.translation_key = "maximum_discharging_power"
        mock_entry.entity_id = "number.battery_max_discharge"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "0"
        mock_state.attributes = {"max": 5000.0}
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("IDLE")

        # 4.5 kW från cloud datan = 4500 W
        huawei_battery._hass.services.async_call.assert_any_call(
            "number",
            "set_value",
            {"entity_id": "number.battery_max_discharge", "value": 4500.0},
            blocking=True,
        )
        huawei_battery._hass.services.async_call.assert_any_call(
            "huawei_solar",
            "stop_forcible_charge",
            {"device_id": "test_device_id"},
            blocking=True,
        )

@pytest.mark.asyncio
async def test_apply_action_idle(huawei_battery):
    """Testar att IDLE släpper spärren med stop_forcible_charge."""
    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        await huawei_battery.apply_action("IDLE")

    huawei_battery._hass.services.async_call.assert_called_once_with(
        "huawei_solar", "stop_forcible_charge", {"device_id": "test_device_id"}, blocking=True
    )


@pytest.mark.asyncio
async def test_apply_action_accepts_coordinator_site_limits(huawei_battery):
    """Testar att Huawei-adaptern accepterar site_limits från molncoordinatorn."""
    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        await huawei_battery.apply_action(
            "IDLE",
            site_limits={"p_bess_inv_max_export_limit": 5000},
            sonnen_site_limits={"p_bess_inv_max_export_limit": 5000},
        )

    huawei_battery._hass.services.async_call.assert_called_once_with(
        "huawei_solar",
        "stop_forcible_charge",
        {"device_id": "test_device_id"},
        blocking=True,
    )


@pytest.mark.asyncio
async def test_apply_action_skips_when_huawei_services_are_not_ready(huawei_battery):
    """Testar att startup-race innan Huawei Solar-tjänsterna finns inte skickar styrkommandon."""
    huawei_battery._hass.services.has_service.return_value = False

    await huawei_battery.apply_action("IDLE")

    huawei_battery._hass.services.async_call.assert_not_awaited()

@pytest.mark.asyncio
async def test_apply_action_service_not_found(huawei_battery):
    """Test that ServiceNotFound is caught and logged gracefully."""
    huawei_battery._hass.services.async_call.side_effect = ServiceNotFound(
        "huawei_solar", "forcible_charge"
    )

    with patch("custom_components.battery_optimizer_light_plus.batteries.huawei.huawei._LOGGER") as mock_logger, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        # This call should not raise an exception
        await huawei_battery.apply_action("CHARGE", target_kw=2.0)

        mock_logger.warning.assert_called_once()
        assert "Huawei service not found" in mock_logger.warning.call_args[0][0]


@pytest.mark.asyncio
async def test_apply_action_charge_enables_charge_from_grid_when_off(huawei_battery):
    """Testar att CHARGE slår på charge_from_grid-switchen om den är avstängd."""
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_er_get.return_value = MagicMock()

        mock_entry = MagicMock()
        mock_entry.domain = "switch"
        mock_entry.translation_key = "storage_charge_from_grid_function"
        mock_entry.entity_id = "switch.batteries_charge_from_grid"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "off"
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("CHARGE", target_kw=3.0)

        huawei_battery._hass.services.async_call.assert_any_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.batteries_charge_from_grid"},
            blocking=True,
        )
        huawei_battery._hass.services.async_call.assert_any_call(
            "huawei_solar",
            "forcible_charge",
            {"device_id": "test_device_id", "power": 3000, "duration": 60},
            blocking=True,
        )


@pytest.mark.asyncio
async def test_apply_action_charge_skips_charge_from_grid_when_already_on(huawei_battery):
    """Testar att CHARGE inte skickar onödig switch.turn_on om charge_from_grid redan är på."""
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_er_get.return_value = MagicMock()

        mock_entry = MagicMock()
        mock_entry.domain = "switch"
        mock_entry.translation_key = "storage_charge_from_grid_function"
        mock_entry.entity_id = "switch.batteries_charge_from_grid"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "on"
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("CHARGE", target_kw=3.0)

        huawei_battery._hass.services.async_call.assert_called_once_with(
            "huawei_solar",
            "forcible_charge",
            {"device_id": "test_device_id", "power": 3000, "duration": 60},
            blocking=True,
        )


@pytest.mark.asyncio
async def test_apply_action_charge_enables_charge_from_grid_entity_id_fallback(huawei_battery):
    """Testar att charge_from_grid hittas via entity_id-suffix om translation_key saknas."""
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_er_get.return_value = MagicMock()

        mock_entry = MagicMock()
        mock_entry.domain = "switch"
        mock_entry.translation_key = None
        mock_entry.entity_id = "switch.luna2000_charge_from_grid"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "off"
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("CHARGE", target_kw=2.5)

        huawei_battery._hass.services.async_call.assert_any_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.luna2000_charge_from_grid"},
            blocking=True,
        )


@pytest.mark.asyncio
async def test_apply_action_charge_enables_charge_from_grid_unique_id_fallback(huawei_battery):
    """Testar att charge_from_grid hittas via unique_id även med svensk entity_id och utan translation_key."""
    sleep_target = "custom_components.battery_optimizer_light_plus.batteries.huawei.huawei.asyncio.sleep"
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}), \
         patch(sleep_target, new_callable=AsyncMock) as mock_sleep:
        mock_er_get.return_value = MagicMock()

        mock_entry = MagicMock()
        mock_entry.domain = "switch"
        mock_entry.translation_key = None
        mock_entry.unique_id = "HV123456_storage_charge_from_grid_function"
        mock_entry.entity_id = "switch.batterier_ladda_fran_elnatet"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "off"
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("CHARGE", target_kw=2.5)

        huawei_battery._hass.services.async_call.assert_any_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.batterier_ladda_fran_elnatet"},
            blocking=True,
        )
        mock_sleep.assert_awaited_once_with(1.0)


@pytest.mark.asyncio
async def test_apply_action_charge_raises_grid_cutoff_and_grid_max_power(huawei_battery):
    """Testar att CHARGE höjer grid_charge_cutoff_soc och grid_charge_maximum_power om de blockerar AC-laddning."""
    sleep_target = "custom_components.battery_optimizer_light_plus.batteries.huawei.huawei.asyncio.sleep"
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}), \
         patch(sleep_target, new_callable=AsyncMock) as mock_sleep:
        mock_er_get.return_value = MagicMock()

        cutoff_entry = MagicMock()
        cutoff_entry.domain = "number"
        cutoff_entry.translation_key = "storage_grid_charge_cutoff_state_of_charge"
        cutoff_entry.unique_id = "HV123_storage_grid_charge_cutoff_state_of_charge"
        cutoff_entry.entity_id = "number.batteries_grid_charge_cutoff_soc"

        gmax_entry = MagicMock()
        gmax_entry.domain = "number"
        gmax_entry.translation_key = "storage_power_of_charge_from_grid"
        gmax_entry.unique_id = "HV123_storage_power_of_charge_from_grid"
        gmax_entry.entity_id = "number.batteries_grid_charge_maximum_power"

        mock_entries.return_value = [cutoff_entry, gmax_entry]

        def get_state(entity_id):
            st = MagicMock()
            if entity_id == "number.batteries_grid_charge_cutoff_soc":
                st.state = "50"
                st.attributes = {"min": 20.0, "max": 100.0}
            elif entity_id == "number.batteries_grid_charge_maximum_power":
                st.state = "0"
                st.attributes = {"min": 0.0, "max": 5000.0, "unit_of_measurement": "W"}
            else:
                return None
            return st

        huawei_battery._hass.states.get.side_effect = get_state

        await huawei_battery.apply_action("CHARGE", target_kw=3.0)

        huawei_battery._hass.services.async_call.assert_any_call(
            "number",
            "set_value",
            {"entity_id": "number.batteries_grid_charge_cutoff_soc", "value": 100.0},
            blocking=True,
        )
        huawei_battery._hass.services.async_call.assert_any_call(
            "number",
            "set_value",
            {"entity_id": "number.batteries_grid_charge_maximum_power", "value": 3000.0},
            blocking=True,
        )
        huawei_battery._hass.services.async_call.assert_any_call(
            "huawei_solar",
            "forcible_charge",
            {"device_id": "test_device_id", "power": 3000, "duration": 60},
            blocking=True,
        )
        mock_sleep.assert_awaited_with(1.0)
        assert mock_sleep.await_count == 2


@pytest.mark.asyncio
async def test_apply_action_charge_clamps_power_to_max_charging_power(huawei_battery):
    """Testar att forcible_charge-effekten begränsas mot batteriets max laddningseffekt."""
    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
         patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
         patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}):
        mock_er_get.return_value = MagicMock()

        mc_entry = MagicMock()
        mc_entry.domain = "number"
        mc_entry.translation_key = "storage_maximum_charging_power"
        mc_entry.unique_id = "HV123_storage_maximum_charging_power"
        mc_entry.entity_id = "number.batteries_maximum_charging_power"
        mock_entries.return_value = [mc_entry]

        mock_state = MagicMock()
        mock_state.state = "2500"
        mock_state.attributes = {"unit_of_measurement": "W"}
        huawei_battery._hass.states.get.return_value = mock_state

        await huawei_battery.apply_action("CHARGE", target_kw=5.0)

        huawei_battery._hass.services.async_call.assert_called_once_with(
            "huawei_solar",
            "forcible_charge",
            {"device_id": "test_device_id", "power": 2500, "duration": 60},
            blocking=True,
        )


@pytest.mark.asyncio
async def test_apply_action_retries_on_transient_modbus_connection_error(huawei_battery):
    """Testar att tillfälligt Modbus-anslutningsfel återförsöks en gång efter 2 s paus."""
    huawei_battery._hass.services.async_call.side_effect = [
        RuntimeError("Connection lost before response was received."),
        None,
    ]
    sleep_target = "custom_components.battery_optimizer_light_plus.batteries.huawei.huawei.asyncio.sleep"
    with patch.object(huawei_battery, "_get_related_devices", return_value={"test_device_id"}), \
         patch(sleep_target, new_callable=AsyncMock) as mock_sleep:
        await huawei_battery.apply_action("IDLE")

    assert huawei_battery._hass.services.async_call.await_count == 2
    mock_sleep.assert_awaited_once_with(2.0)
