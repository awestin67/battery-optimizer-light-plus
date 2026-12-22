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

from unittest.mock import MagicMock
import datetime

import pytest  # noqa: E402
from unittest.mock import AsyncMock, patch  # noqa: E402
from homeassistant.core import CoreState  # noqa: E402
from custom_components.battery_optimizer_light_plus.coordinator import BatteryOptimizerLightCoordinator, UpdateFailed  # noqa: E402
from custom_components.battery_optimizer_light_plus import PeakGuard  # noqa: E402
from custom_components.battery_optimizer_light_plus import ( # noqa: E402
    async_setup_entry,
    async_unload_entry,
    update_listener,
)
from custom_components.battery_optimizer_light_plus.const import DOMAIN # noqa: E402
from custom_components.battery_optimizer_light_plus.sensor import BatteryLightStatusSensor  # noqa: E402
from custom_components.battery_optimizer_light_plus.sensor import BatteryLightVirtualLoadSensor  # noqa: E402

# --- MOCK DATA ---
MOCK_CONFIG = {
    "api_url": "http://test-api",
    "api_key": "12345",
    "soc_sensor": "sensor.soc",
    "grid_sensor": "sensor.grid",
    "battery_power_sensor": "sensor.bat_power",
    "virtual_load_sensor": "sensor.husets_netto_last_virtuell",
}

@pytest.fixture
def mock_hass_instance():
    """Skapar en fejkad Home Assistant-instans."""
    hass = MagicMock()
    hass.data = {}
    hass.states.get = MagicMock()
    hass.services.async_call = AsyncMock()
    hass.config_entries.async_forward_entry_setups = AsyncMock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    hass.config_entries.async_reload = AsyncMock()
    return hass

@pytest.fixture
def mock_battery():
    """Mockerar den nya Battery Controller Factoryn."""
    mock = MagicMock()
    mock.software_version = None
    mock.is_modern_ems = False
    mock.get_current_soc = AsyncMock(return_value=None)
    mock.get_virtual_load = AsyncMock(return_value=None)
    mock.get_calculated_consumption = AsyncMock(return_value=None)
    mock.get_battery_power = AsyncMock(return_value=None)
    mock.get_grid_power = AsyncMock(return_value=None)
    mock.get_house_consumption = AsyncMock(return_value=None)
    mock.get_status_text = AsyncMock(return_value=None)
    mock.apply_action = AsyncMock()
    mock.get_min_soc = AsyncMock(return_value=None)
    mock.get_solar_power = AsyncMock(return_value=None)
    return mock

@pytest.mark.asyncio
async def test_coordinator_handles_unavailable_soc(mock_hass_instance, mock_battery):
    """
    Krav (ADR-053): Om SoC är otillgänglig ska koordinatorn fortsätta anropa POST /signal
    med inverter_online=false och kort inverter_error, utelämna soc/effektfält, inte krascha
    på site_limits=null och inte skriva några styrkommandon till växelriktaren.
    """
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG, version="1.2.3")
    coordinator.battery_api = mock_battery

    # Mocka get_current_soc att returnera None och HA-sensorn som unavailable
    mock_battery.get_current_soc.return_value = None
    unavail_state = MagicMock()
    unavail_state.state = "unavailable"
    mock_hass_instance.states.get.return_value = unavail_state

    patch_session = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_session) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(
            return_value={
                "action": "IDLE",
                "target_power_kw": 0.0,
                "reason": "Växelriktaren ej nåbar lokalt",
                "reason_code": "inverter_offline",
                "reason_params": {},
                "site_limits": None,
                "sonnen_site_limits": None,
                "client_mode": "ACTIVE",
            }
        )
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        data = await coordinator._async_update_data()

        # Ska ha postat till /signal med inverter_online=False och utan telemetrifält
        mock_session.post.assert_called_once()
        payload = mock_session.post.call_args.kwargs["json"]
        assert payload["inverter_online"] is False
        assert isinstance(payload["inverter_error"], str)
        assert 0 < len(payload["inverter_error"]) <= 200
        assert "\n" not in payload["inverter_error"]
        assert payload["ha_version"] == "1.2.3"
        for forbidden_key in (
            "soc",
            "current_consumption_kw",
            "current_solar_kw",
            "hours_since_full_charge",
            "hours_until_full_charge",
        ):
            assert forbidden_key not in payload

        # Ska inte ha försökt skriva styrkommandon till växelriktaren
        mock_battery.apply_action.assert_not_called()
        assert coordinator.inverter_online is False
        assert data["reason_code"] == "inverter_offline"
        assert data["reason"] == "Växelriktaren ej nåbar lokalt"

@pytest.mark.asyncio
async def test_peak_guard_triggers_discharge(mock_hass_instance, mock_battery):
    """Krav: Om lasten är högre än gränsen ska batteriet urladdas."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    # Mocka _report_peak för att verifiera argument och undvika nätverksanrop
    guard._report_peak = AsyncMock()

    # Setup av sensorvärden
    # Gräns: 5 kW
    limit_state = MagicMock()
    limit_state.state = "5.0"

    # Last: 7 kW (2 kW över gränsen)
    load_state = MagicMock()
    load_state.state = "7000"

    # SoC: 50% (Tillräckligt för att agera)
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör logiken
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Verifiera att scriptet anropades
    # Behovet är 7000 - 5000 = 2000 W
    mock_battery.apply_action.assert_called_with("DISCHARGE", 2.0)

    # Verifiera att _report_peak anropades med (current_load, limit_w)
    guard._report_peak.assert_called_with(7000.0, 5000.0)

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,expect_discharge",
    [
        ("Active", True),
        ("Active (Low-Peak)", True),
        ("Active (Kapning: 25A Säkr)", True),
        ("Kapar till 5.0 kW", True),
        ("Tillåter max 5.0 kW", True),
        ("Paused", False),
        ("Pausad (Elbilsladdning)", False),
        ("Pausad (Sol > Elbil)", False),
        ("Off", False),
    ],
)
async def test_peak_guard_status_strings(mock_hass_instance, mock_battery, status, expect_discharge):
    """Krav: Bara Pausad/Paused/Off-statusar stänger av peak-detektering, övriga Active-varianter ska fungera."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": status,
    }
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)
    guard._report_peak = AsyncMock()

    limit_state = MagicMock()
    limit_state.state = "5.0"
    load_state = MagicMock()
    load_state.state = "7000"
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    if expect_discharge:
        mock_battery.apply_action.assert_called_with("DISCHARGE", 2.0)
    else:
        discharge_calls = [c for c in mock_battery.apply_action.call_args_list if c.args and c.args[0] == "DISCHARGE"]
        assert not discharge_calls

@pytest.mark.asyncio
async def test_peak_guard_respects_safe_limit(mock_hass_instance, mock_battery):
    """Krav: Om lasten är låg ska vi återgå till molnets plan (eller Auto)."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "IDLE",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)
    guard._has_reported = True # Låtsas att vi var i ett larm-läge

    # Mocka _report_peak_clear för att verifiera argument
    guard._report_peak_clear = AsyncMock()

    # Gräns: 5 kW, Safe limit blir 4 kW
    limit_state = MagicMock()
    limit_state.state = "5.0"
    # Last: 3 kW (Väl under safe limit)
    load_state = MagicMock()
    load_state.state = "3000"
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör logiken
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Eftersom molnet sa IDLE, ska vi anropa auto_mode
    mock_battery.apply_action.assert_called_with("IDLE")

    # Verifiera att _report_peak_clear anropades med (current_load, limit_w)
    guard._report_peak_clear.assert_called_with(3000.0, 5000.0)

@pytest.mark.asyncio
async def test_peak_guard_disabled_by_backend(mock_hass_instance, mock_battery):
    """Krav: Om backend säger att peak shaving är inaktivt ska inget hända."""
    coordinator = MagicMock()
    # is_peak_shaving_active = False
    coordinator.data = {"action": "HOLD", "is_active": True, "is_peak_shaving_active": False, "peakguard_status": "Off"}

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    # Setup sensor values that WOULD trigger a peak
    limit_state = MagicMock()
    limit_state.state = "5.0"
    load_state = MagicMock()
    load_state.state = "7000" # 7kW > 5kW
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Run logic
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Verify NO calls were made
    mock_battery.apply_action.assert_not_called()

@pytest.mark.asyncio
async def test_charge_throttling_respects_peak_shaving_active(mock_hass_instance, mock_battery):
    """Krav: Laddning ska strypas om PeakGuard är aktivt, men ALDRIG när PeakGuard är inaktivt."""
    coordinator = MagicMock()
    limit_state = MagicMock()
    limit_state.state = "5.0"  # 5000 W limit
    load_state = MagicMock()
    load_state.state = "4000"  # 4000 W load (available = 5000 - 4000 - 200 = 800 W)
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Fall 1: PeakGuard är AKTIVT -> Laddning ska strypas till 800 W (0.8 kW)
    coordinator.data = {
        "action": "CHARGE",
        "target_power_kw": 3.0,
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_with("CHARGE", 0.8)

    # Fall 2: PeakGuard är INAKTIVT -> Laddning ska INTE strypas (full 3.0 kW)
    mock_battery.apply_action.reset_mock()
    coordinator.data = {
        "action": "CHARGE",
        "target_power_kw": 3.0,
        "is_active": True,
        "is_peak_shaving_active": False,
        "peakguard_status": "Off",
    }
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_with("CHARGE", 3.0)

    # Fall 3: Statussträng som inte är "Active"/"Monitoring" men gräns gäller -> ska strypas
    mock_battery.apply_action.reset_mock()
    coordinator.data = {
        "action": "CHARGE",
        "target_power_kw": 3.0,
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active (Low-Peak)",
    }
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_with("CHARGE", 0.8)

def test_status_sensor():
    """Testar att status-sensorn visar rätt text (Disabled/Monitoring/Triggered)."""
    coordinator = MagicMock()
    coordinator.api_key = "12345"
    coordinator.data = {"is_active": True, "is_peak_shaving_active": True, "peakguard_status": "Active"}

    # Mocka peak_guard på coordinatorn
    peak_guard = MagicMock()
    peak_guard.is_active = False
    peak_guard.in_maintenance = False
    peak_guard.maintenance_reason = None
    coordinator.peak_guard = peak_guard

    sensor = BatteryLightStatusSensor(coordinator)

    # Fall 1: Monitoring (Aktiv men inte triggad)
    assert sensor.state == "Monitoring"
    assert sensor.icon == "mdi:shield-search"

    # Fall 2: Triggered
    peak_guard.is_active = True
    assert sensor.state == "Triggered"
    assert sensor.icon == "mdi:shield-alert"

    # Fall 3: Disabled
    coordinator.data = {"is_active": True, "is_peak_shaving_active": False, "peakguard_status": "Off"}
    peak_guard.is_active = False
    assert sensor.state == "Off"
    assert sensor.icon == "mdi:shield-off"

    # Fall 3b: Paused
    coordinator.data = {"is_active": True, "is_peak_shaving_active": False, "peakguard_status": "Paused"}
    assert sensor.state == "Paused"
    assert sensor.icon == "mdi:pause-circle-outline"

    # Fall 3c: Global optimerare avstängd (is_active=False men pg_status=Active)
    coordinator.data = {"is_active": False, "is_peak_shaving_active": False, "peakguard_status": "Active"}
    assert sensor.state == "Disabled"
    assert sensor.icon == "mdi:shield-off"

    # Fall 3d: Global optimerare helt avstängd (is_active i payload är False)
    coordinator.data = {"is_active": False}
    assert sensor.state == "Disabled"
    assert sensor.icon == "mdi:shield-off"

    # Fall 4: Maintenance
    coordinator.data = {"is_active": True, "is_peak_shaving_active": True, "peakguard_status": "Active"}
    peak_guard.is_active = False
    peak_guard.in_maintenance = True
    peak_guard.maintenance_reason = "Service Mode"
    assert sensor.state == "Maintenance mode detected (Service Mode). Pausing control."
    assert sensor.icon == "mdi:tools"

@pytest.mark.asyncio
async def test_peak_guard_reports_failure_on_overload(mock_hass_instance, mock_battery):
    """Krav: Om behovet överstiger max växelriktareffekt ska failure rapporteras."""
    coordinator = MagicMock()
    # Sätt max_discharge_kw till 3.3 kW (3300 W)
    coordinator.data = {
        "action": "HOLD",
        "max_discharge_kw": 3.3,
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    # Vi simulerar att vi redan är i ett peak-läge (har rapporterat start)
    guard._has_reported = True

    # Mocka _report_peak_failure metoden för att verifiera anrop utan att göra nätverksanrop
    guard._report_peak_failure = AsyncMock()

    # Setup sensorvärden
    # Gräns: 5 kW
    limit_state = MagicMock()
    limit_state.state = "5.0"

    # Last: 9 kW. Behov = 9000 - 5000 = 4000 W.
    # Max inverter = 3300 W.
    # 4000 > 3300 -> Failure.
    load_state = MagicMock()
    load_state.state = "9000"

    # SoC: 50%
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör logiken
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Verifiera att _report_peak_failure anropades med (current_load, limit_w)
    guard._report_peak_failure.assert_called_with(9000.0, 5000.0)

@pytest.mark.asyncio
async def test_coordinator_sends_solar_kw(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska hämta solproduktion och skicka med current_solar_kw till backend."""
    config = MOCK_CONFIG.copy()
    config["solar_sensor"] = "sensor.solar_production"
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.0.0")

    # Låtsas att batteriets interna sökning inte hittar solcellerna (så vi testar config-fallback)
    mock_battery.get_solar_power = AsyncMock(return_value=None)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    def mock_get_state(entity_id):
        mock_state = MagicMock()
        if entity_id == "sensor.soc":
            mock_state.state = "50"
        elif entity_id == "sensor.solar_production":
            mock_state.state = "4200" # 4200 W solproduktion
        return mock_state
    mock_hass_instance.states.get.side_effect = mock_get_state

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()

        _, kwargs = mock_session.post.call_args
        payload = kwargs['json']

        assert "current_solar_kw" in payload
        assert payload["current_solar_kw"] == 4.2

@pytest.mark.asyncio
async def test_coordinator_solar_kw_value_error(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska hantera ValueError på sol-sensorn snyggt och exkludera fältet."""
    config = MOCK_CONFIG.copy()
    config["solar_sensor"] = "sensor.solar_production"
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.0.0")

    mock_battery.get_solar_power = AsyncMock(return_value=None)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    def mock_get_state(entity_id):
        mock_state = MagicMock()
        if entity_id == "sensor.soc":
            mock_state.state = "50"
        elif entity_id == "sensor.solar_production":
            mock_state.state = "invalid_string" # Ogiltigt värde
        return mock_state
    mock_hass_instance.states.get.side_effect = mock_get_state

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session
        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()
        _, kwargs = mock_session.post.call_args
        payload = kwargs['json']

        assert "current_solar_kw" not in payload

@pytest.mark.asyncio
async def test_coordinator_solar_kw_clamps_negative(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska sätta negativa sol-värden till 0.0 kW."""
    config = MOCK_CONFIG.copy()
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.0.0")

    # Batteriet rapporterar in ett negativt sol-värde (brus/natt)
    mock_battery.get_solar_power = AsyncMock(return_value=-15.0)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session
        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()
        _, kwargs = mock_session.post.call_args
        payload = kwargs['json']

        assert payload.get("current_solar_kw") == 0.0

@pytest.mark.asyncio
async def test_coordinator_converts_kw_units(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska konvertera enheter från kW till W för virtuell last."""
    config = MOCK_CONFIG.copy()
    config["virtual_load_sensor"] = "sensor.virtual_load"

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.0.0")

    # Använd inte get_calculated_consumption så vi faller tillbaka till sensorer
    mock_battery.get_calculated_consumption = AsyncMock(return_value=None)
    mock_battery.get_current_soc.return_value = 50.0
    coordinator.battery_api = mock_battery

    def mock_get_state(entity_id):
        mock_state = MagicMock()
        mock_state.attributes = {}
        if entity_id == "sensor.soc":
            mock_state.state = "50"
        elif entity_id == "sensor.virtual_load":
            mock_state.state = "15.0" # 15 kW
            mock_state.attributes["unit_of_measurement"] = "kW"
        return mock_state
    mock_hass_instance.states.get.side_effect = mock_get_state

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()

        _, kwargs = mock_session.post.call_args
        payload = kwargs['json']

        assert payload["current_consumption_kw"] == 15.0

@pytest.mark.asyncio
async def test_coordinator_excludes_solar_kw_if_missing(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska exkludera current_solar_kw om solproduktion saknas (både modbus och HA-sensor)."""
    config = MOCK_CONFIG.copy()
    config["solar_sensor"] = None
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.0.0")

    # Batteriet rapporterar in None (hittar inget värde)
    mock_battery.get_solar_power = AsyncMock(return_value=None)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    def mock_get_state(entity_id):
        mock_state = MagicMock()
        if entity_id == "sensor.soc":
            mock_state.state = "50"
        return mock_state
    mock_hass_instance.states.get.side_effect = mock_get_state

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session
        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()
        _, kwargs = mock_session.post.call_args
        payload = kwargs['json']

        assert "current_solar_kw" not in payload

@pytest.mark.asyncio
async def test_coordinator_respects_hardware_reserve(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska skala SoC för molnet och avbryta DISCHARGE lokalt om SoC <= reserv."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)

    # Ta bort metoden från mocken just här så att testet beter sig exakt som ett Sonnen-batteri
    del mock_battery.get_min_soc

    coordinator.battery_api = mock_battery
    # Sätt fysisk SoC till 14.5%
    mock_battery.get_current_soc.return_value = 14.5

    # Mocka fram en EM_USOC (Backup-reserv) på 5%
    mock_battery.coordinator = MagicMock()
    mock_battery.coordinator.data = {"EM_USOC": "5"}

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        # Backend skickar DISCHARGE
        mock_post.json = AsyncMock(return_value={"action": "DISCHARGE", "target_power_kw": 2.0})

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()

        # Verifiera att molnet fick den SKALADE SoC:n
        # (14.5 - 5) / (100 - 5) * 100 = 9.5 / 95 * 100 = 10.0%
        payload = mock_session.post.call_args[1]["json"]
        assert payload["soc"] == 10.0
        assert "hardware_reserve_soc" not in payload

        # Verifiera att DISCHARGE går igenom eftersom 14.5 > 5.0
        mock_battery.apply_action.assert_called_with("DISCHARGE", 2.0)

        # --- Test 2: Nå botten (SoC = 5.0%) ---
        mock_battery.get_current_soc.return_value = 5.0
        mock_battery.apply_action.reset_mock()

        await coordinator._async_update_data()

        payload2 = mock_session.post.call_args[1]["json"]
        assert payload2["soc"] == 0.0  # Skalad SoC ska bli 0.0%

        # Verifiera att action blev IDLE istället för DISCHARGE eftersom vi nått reserven
        mock_battery.apply_action.assert_called_with("IDLE", 2.0)

@pytest.mark.asyncio
async def test_coordinator_respects_generic_min_soc(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska skala SoC för Generic om min_soc är angivet i config."""
    config = MOCK_CONFIG.copy()
    config["min_soc"] = 20.0
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config)

    del mock_battery.get_min_soc # Simulera Generic (har ej get_min_soc)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 60.0 # 60% fysisk

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()

        # (60 - 20) / (100 - 20) * 100 = 40 / 80 * 100 = 50.0%
        payload = mock_session.post.call_args[1]["json"]
        assert payload["soc"] == 50.0

@pytest.mark.asyncio
async def test_peak_guard_calculates_load_with_inverted_grid(mock_hass_instance, mock_battery):
    """Krav: Om grid_sensor_invert är True ska grid-värdet negeras vid beräkning."""
    # Konfiguration med inverterad grid sensor och INGEN virtuell sensor
    config = MOCK_CONFIG.copy()
    config["grid_sensor_invert"] = True
    config["virtual_load_sensor"] = None

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    guard._report_peak = AsyncMock()

    limit_state = MagicMock(state="5.0")
    # Grid: -7000 W. Med invert=True betyder detta Import (+7000 W) -> över gränsen 5000 W.
    grid_state = MagicMock(state="-7000")
    bat_state = MagicMock(state="0")
    soc_state = MagicMock(state="50")

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.grid":
            return grid_state
        if entity_id == "sensor.bat_power":
            return bat_state
        if entity_id == "sensor.soc":
            return soc_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör update utan virtuell sensor-ID
    await guard.update(None, "sensor.optimizer_light_peak_limit")

    # Om inverteringen fungerade är lasten +7000 W > 5000 W -> Peak detekteras
    guard._report_peak.assert_called_with(7000.0, 5000.0)
    assert guard.is_active is True

@pytest.mark.asyncio
async def test_peak_guard_calculates_load_with_inverted_battery(mock_hass_instance, mock_battery):
    """Krav: Om battery_sensor_invert är True ska batterivärdet negeras vid beräkning."""
    config = MOCK_CONFIG.copy()
    config["battery_sensor_invert"] = True
    config["virtual_load_sensor"] = None

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    guard._report_peak = AsyncMock()

    limit_state = MagicMock(state="5.0")
    # Grid: 4000 W
    grid_state = MagicMock(state="4000")
    # Batteri: -2000 W (Vilket pga invert=True betyder +2000 W i lastberäkningen)
    bat_state = MagicMock(state="-2000")
    soc_state = MagicMock(state="50")

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.grid":
            return grid_state
        if entity_id == "sensor.bat_power":
            return bat_state
        if entity_id == "sensor.soc":
            return soc_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    await guard.update(None, "sensor.optimizer_light_peak_limit")

    # Lasten beräknas till 4000 + (-(-2000)) = 6000 W > 5000 W -> Peak detekteras
    guard._report_peak.assert_called_with(6000.0, 5000.0)

def test_virtual_load_sensor_calculation():
    """Testar att den virtuella lastsensorn räknar rätt."""
    coordinator = MagicMock()
    coordinator.api_key = "12345"
    coordinator.hass = MagicMock()

    # Mocka config via peak_guard
    peak_guard = MagicMock()
    peak_guard.config = {
        "grid_sensor": "sensor.grid",
        "battery_power_sensor": "sensor.bat",
        "grid_sensor_invert": False,
        "virtual_load_sensor": None
    }
    coordinator.peak_guard = peak_guard

    sensor = BatteryLightVirtualLoadSensor(coordinator)

    # Mocka states
    grid_state = MagicMock()
    grid_state.state = "5000"
    bat_state = MagicMock()
    bat_state.state = "1000"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.grid":
            return grid_state
        if entity_id == "sensor.bat":
            return bat_state
        return None
    coordinator.hass.states.get.side_effect = get_state_side_effect

    # Fall 1: Normal beräkning (5000 + 1000 = 6000)
    assert sensor.state == 6000

    # Fall 2: Inverterad grid
    peak_guard.config["grid_sensor_invert"] = True
    # (-5000 + 1000 = -4000)
    assert sensor.state == -4000

@pytest.mark.asyncio
async def test_peak_guard_pauses_on_custom_keyword(mock_hass_instance, mock_battery):
    """Krav: Användaren ska kunna konfigurera egna nyckelord för underhåll."""
    config = MOCK_CONFIG.copy()
    config["battery_status_sensor"] = "sensor.generic_battery_status"
    # Konfigurera ett eget nyckelord
    config["battery_status_keywords"] = "service mode, critical error"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)

    # Setup sensorer
    limit_state = MagicMock()
    limit_state.state = "5.0"

    # Status: "Service Mode" (matchar vårt egna nyckelord)
    status_state = MagicMock()
    status_state.state = "System is in Service Mode"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.generic_battery_status":
            return status_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör update
    await guard.update(None, "sensor.optimizer_light_peak_limit")

    # Verifiera att flaggan sattes
    assert guard._in_maintenance is True

@pytest.mark.asyncio
async def test_peak_guard_pauses_on_external_control_sensor(mock_hass_instance, mock_battery):
    """Krav: Om external_control_sensor är 'on' ska PeakGuard pausa systemet direkt (t.ex. CheckWatt)."""
    config = MOCK_CONFIG.copy()
    config["external_control_sensor"] = "input_boolean.checkwatt_active"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)

    limit_state = MagicMock()
    limit_state.state = "5.0"

    # Sensorn för CheckWatt är på!
    external_state = MagicMock()
    external_state.state = "on"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "input_boolean.checkwatt_active":
            return external_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    await guard.update(None, "sensor.optimizer_light_peak_limit")

    # Verifiera att PeakGuard gick in i underhållsläge och släppte batteriet till IDLE
    assert guard._in_maintenance is True
    assert guard._maintenance_reason == "External Control Active"
    mock_battery.apply_action.assert_called_with("IDLE")

@pytest.mark.asyncio
async def test_peak_guard_stops_at_zero_soc(mock_hass_instance, mock_battery):
    """Krav: PeakGuard ska sluta urladda när SoC når 0%."""
    coordinator = MagicMock()
    coordinator.data = {
        "cloud_action": "HOLD",
        "cloud_target_power_kw": 0.0,
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)
    guard._has_reported = True # Vi simulerar att PeakGuard redan är aktivt

    # Setup sensorer
    limit_state = MagicMock()
    limit_state.state = "5.0" # 5 kW gräns

    load_state = MagicMock()
    load_state.state = "7000" # 7 kW last (behöver urladdning)

    # Fall 1: SoC = 1% -> Ska fortsätta urladda
    soc_state = MagicMock()
    soc_state.state = "1"

    # Batteriet står stilla just nu
    bat_state = MagicMock()
    bat_state.state = "0"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        if entity_id == "sensor.bat_power":
            return bat_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör update (SoC 1%)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Verifiera att vi urladdar (7000 - 5000 = 2000)
    mock_battery.apply_action.assert_called_with("DISCHARGE", 2.0)

    # Återställ mock
    mock_battery.apply_action.reset_mock()

    # Fall 2: SoC = 0% -> Ska sluta tvinga urladdning
    soc_state.state = "0"

    # Simulera att batteriet fortfarande laddar ur (eftersom vi tvingade det nyss)
    bat_state.state = "2000"

    # Kör update (SoC 0%)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Nu ska den skicka HOLD (force_charge 0) eftersom vi faller ur if-satsen (soc > 0 är False)
    # och hamnar i else-satsen där molnet säger HOLD.
    mock_battery.apply_action.assert_called_with("HOLD")

@pytest.mark.asyncio
async def test_peak_guard_throttles_charge(mock_hass_instance, mock_battery):
    """Krav: Om molnet vill ladda men lasten är hög, ska laddningen strypas."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "CHARGE",
        "target_power_kw": 3.0,
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    # Setup sensorer
    limit_state = MagicMock()
    limit_state.state = "5.0" # 5000W

    load_state = MagicMock()
    load_state.state = "4000" # 4000W House Load

    # SoC spelar ingen roll här, men vi sätter den
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör update
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Available = 5000 - 4000 - 200 (marginal) = 800W.
    # Target = 3000W.
    # Should throttle to 800W.
    mock_battery.apply_action.assert_called_with("CHARGE", 0.8)

@pytest.mark.asyncio
async def test_peak_guard_respects_cloud_hold_during_high_export(mock_hass_instance, mock_battery):
    """Regression: Molnets HOLD får aldrig brytas lokalt pga stor solexport (t.ex. morgonexport)."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    limit_state = MagicMock(state="5.0")
    load_state = MagicMock(state="-4500")  # Stor export
    bat_state = MagicMock(state="0")  # Batteriet är stilla
    soc_state = MagicMock(state="50")

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.bat_power":
            return bat_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör flera uppdateringar, även efter att en gammal override-timer skulle ha löpt ut
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Molnets HOLD ska ligga kvar: inget IDLE får skickas och action får inte skrivas om
    mock_battery.apply_action.assert_not_called()
    assert coordinator.data["action"] == "HOLD"

    # Om batteriet däremot börjar röra sig under HOLD ska HOLD fortfarande upprätthållas
    bat_state.state = "500"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_with("HOLD")
    assert coordinator.data["action"] == "HOLD"

@pytest.mark.asyncio
async def test_peak_guard_prioritizes_ha_sensors_over_internal_api(mock_hass_instance, mock_battery):
    """Krav: PeakGuard ska prioritera manuellt konfigurerade HA-sensorer framför interna batterimetoder."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    config = MOCK_CONFIG.copy()

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    guard._report_peak = AsyncMock()

    # Interna batterimetoder indikerar låg last (skulle inte trigga någon peak)
    mock_battery.get_virtual_load.return_value = 1000.0
    mock_battery.get_grid_power.return_value = 1000.0
    mock_battery.get_battery_power.return_value = 0.0
    mock_battery.get_current_soc.return_value = 50.0

    # HA-sensorer indikerar hög last (7000 W > gräns 5000 W)
    good_state = MagicMock()
    good_state.state = "7000"
    limit_state = MagicMock()
    limit_state.state = "5.0"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        return good_state  # Alla andra (last, batteri, soc) ger värdet "7000"

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    await guard.update(config.get("virtual_load_sensor"), "sensor.optimizer_light_peak_limit")

    assert guard.is_active is True, "Peak detekterades inte! HA-sensorerna ignorerades till förmån för interna metoder."
    guard._report_peak.assert_called_with(7000.0, 5000.0)
    mock_battery.apply_action.assert_called_with("DISCHARGE", 2.0)

@pytest.mark.asyncio
async def test_coordinator_scheduling_and_cleanup(mock_hass_instance):
    """
    Krav: Koordinatorn ska schemalägga uppdateringar med async_track_time_interval
    och städa upp lyssnaren korrekt vid unload.
    """
    entry = MagicMock()
    entry.data = MOCK_CONFIG.copy()
    entry.entry_id = "test_scheduling"

    # Mocka bort factoryn så vi inte behöver bry oss om batteri-API:et
    patch_factory = "custom_components.battery_optimizer_light_plus.coordinator.create_battery_api"
    # Vi måste patcha den globala timern i __init__.py också
    patch_track_init = "custom_components.battery_optimizer_light_plus.async_track_state_change_event"
    # Och den vi vill testa i coordinator.py
    patch_track_coord = "custom_components.battery_optimizer_light_plus.coordinator.async_track_time_change"

    with patch(patch_factory), patch(patch_track_init), patch(patch_track_coord) as mock_track_change:

        # Skapa en mock för unsub-funktionen som returneras av timern
        mock_unsub = MagicMock()
        mock_track_change.return_value = mock_unsub

        # Mocka bort beroenden i setup
        mock_hass_instance.config_entries.async_forward_entry_setups = AsyncMock()
        patch_get_int = "custom_components.battery_optimizer_light_plus.async_get_integration"
        with patch(patch_get_int, new_callable=AsyncMock) as mock_get_int:
            mock_get_int.return_value = MagicMock(version="1.0.0")
            # Kör setup, detta kommer att skapa vår coordinator
            await async_setup_entry(mock_hass_instance, entry)

        # 1. Verifiera att timern sattes upp korrekt
        coordinator = mock_hass_instance.data[DOMAIN][entry.entry_id]
        assert mock_track_change.call_count == 1
        args, kwargs = mock_track_change.call_args_list[0]

        # args[0] är hass, args[1] är callback
        callback = args[1]
        assert kwargs["minute"] == list(range(0, 60, 5))
        assert kwargs["second"] == 30

        # Verifiera att wrappern anropar async_request_refresh
        coordinator.async_request_refresh = AsyncMock()
        await callback(datetime.datetime.now(datetime.timezone.utc))
        coordinator.async_request_refresh.assert_called_once()


        # 2. Verifiera att unload städar upp
        mock_hass_instance.config_entries.async_unload_platforms.return_value = True
        await async_unload_entry(mock_hass_instance, entry)

        # unsub_timer() ska ha anropats för timer
        assert mock_unsub.call_count == 1

@pytest.mark.asyncio
async def test_peak_guard_fallback_to_ha_sensors(mock_hass_instance):
    """Krav: Om batteriet saknar interna metoder (Huawei/Generic), ska HA-sensorer användas."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    # Skapa en klass som representerar Huawei/Generic (saknar get_virtual_load osv)
    class DummyGenericBattery:
        async def apply_action(self, action, target_kw=0):
            pass
        async def get_current_soc(self):
            return 50.0
        # get_virtual_load, get_grid_power och get_battery_power SAKNAS med flit.

    dummy_battery = DummyGenericBattery()
    dummy_battery.apply_action = AsyncMock()

    # Konfiguration som tvingar PeakGuard att räkna Grid + Batteri manuellt
    config = MOCK_CONFIG.copy()
    config["virtual_load_sensor"] = None

    guard = PeakGuard(mock_hass_instance, config, coordinator, dummy_battery)
    guard._report_peak = AsyncMock()

    # Setup HA-sensorer: Grid importerar 6500W, Batteriet är stilla
    limit_state = MagicMock()
    limit_state.state = "5.0"
    grid_state = MagicMock()
    grid_state.state = "6500"
    bat_state = MagicMock()
    bat_state.state = "0"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.grid":
            return grid_state
        if entity_id == "sensor.bat_power":
            return bat_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    await guard.update(None, "sensor.optimizer_light_peak_limit")

    # Lasten (6500 W) beräknades från HA-sensorerna och triggade peak
    guard._report_peak.assert_called_with(6500.0, 5000.0)
    dummy_battery.apply_action.assert_called_with("DISCHARGE", 1.5)

@pytest.mark.asyncio
async def test_coordinator_auth_failure(mock_hass_instance, mock_battery):
    """Krav: Om API-nyckeln är fel (401) ska ett tydligt fel kastas direkt utan retries."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value
        mock_post.__aenter__.return_value = mock_post
        mock_post.status = 401
        mock_post.text = AsyncMock(return_value="Invalid API Key")

        with pytest.raises(UpdateFailed) as excinfo:
            await coordinator._async_update_data()

        assert "Authentication failed" in str(excinfo.value)
        # Verifiera att den avbröt direkt och inte gjorde 3 försök
        assert mock_session.post.call_count == 1

@pytest.mark.asyncio
async def test_coordinator_retry_success(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska göra 3 försök. Om den lyckas på andra försöket ska den returnera datan."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    patch_sleep = "custom_components.battery_optimizer_light_plus.coordinator.asyncio.sleep"

    with patch(patch_target) as mock_get_session, patch(patch_sleep) as mock_sleep:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        # Första anropet: Fel 500
        mock_fail = MagicMock()
        mock_fail.__aenter__.return_value = mock_fail
        mock_fail.status = 500
        mock_fail.text = AsyncMock(return_value="Server Error")

        # Andra anropet: OK 200
        mock_success = MagicMock()
        mock_success.__aenter__.return_value = mock_success
        mock_success.status = 200
        mock_success.json = AsyncMock(return_value={"action": "CHARGE", "target_power_kw": 5.0})

        mock_session.post.side_effect = [mock_fail, mock_success]

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        data = await coordinator._async_update_data()

        assert data["action"] == "CHARGE"
        assert mock_session.post.call_count == 2
        mock_sleep.assert_called_once_with(5)

@pytest.mark.asyncio
async def test_coordinator_total_failure(mock_hass_instance, mock_battery):
    """Krav: Efter 3 misslyckade försök ska UpdateFailed kastas."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    patch_sleep = "custom_components.battery_optimizer_light_plus.coordinator.asyncio.sleep"

    with patch(patch_target) as mock_get_session, patch(patch_sleep) as mock_sleep:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_fail = MagicMock()
        mock_fail.__aenter__.return_value = mock_fail
        mock_fail.status = 500
        mock_fail.text = AsyncMock(return_value="Server Error")

        mock_session.post.return_value = mock_fail

        with pytest.raises(UpdateFailed) as excinfo:
            await coordinator._async_update_data()

        assert mock_session.post.call_count == 3
        assert mock_sleep.call_count == 2
        assert "Update error after 3 attempts" in str(excinfo.value)
        mock_battery.apply_action.assert_called_with("IDLE")

@pytest.mark.asyncio
async def test_lifecycle_and_services(mock_hass_instance):
    """Testar setup, migrering, registrering av tjänster, unload och reload."""
    entry = MagicMock()
    entry.data = MOCK_CONFIG.copy()
    entry.entry_id = "test_id"

    patch_int = "custom_components.battery_optimizer_light_plus.async_get_integration"
    patch_coord = "custom_components.battery_optimizer_light_plus.BatteryOptimizerLightCoordinator"
    patch_guard = "custom_components.battery_optimizer_light_plus.PeakGuard"
    patch_track = "custom_components.battery_optimizer_light_plus.async_track_state_change_event"

    with patch(patch_int, new_callable=AsyncMock) as mock_get_int, patch(patch_coord) as mock_coord_class, \
         patch(patch_guard) as mock_guard_class, patch(patch_track) as mock_track:

        mock_int = MagicMock()
        mock_int.version = "1.0.0"
        mock_get_int.return_value = mock_int

        mock_coord = mock_coord_class.return_value
        mock_coord.async_config_entry_first_refresh = AsyncMock()
        mock_coord.battery_api = MagicMock()
        mock_coord.battery_api.coordinator = MagicMock()
        mock_coord.battery_api.apply_action = AsyncMock()
        mock_guard = mock_guard_class.return_value
        mock_guard.update = AsyncMock()

        # Test setup
        assert await async_setup_entry(mock_hass_instance, entry) is True

        # Verifiera att background tracker sattes upp och kör dess on_load_change
        mock_track.assert_called_once()
        on_load_change = mock_track.call_args[0][2]
        mock_hass_instance.state = CoreState.running # Låtsas att HA är 'running'
        await on_load_change(None)
        mock_guard.update.assert_called()

        # Verifiera tjänster (services)
        assert mock_hass_instance.services.async_register.call_count == 2
        services = {call[0][1]: call[0][2] for call in mock_hass_instance.services.async_register.call_args_list}

        await services["run_peak_guard"](MagicMock(data={"virtual_load_entity": "v", "limit_entity": "l"}))
        mock_guard.update.assert_called_with("v", "l")

        # Test unload
        mock_hass_instance.config_entries.async_unload_platforms.return_value = True
        assert await async_unload_entry(mock_hass_instance, entry) is True

        # Test update listener
        await update_listener(mock_hass_instance, entry)
        mock_hass_instance.config_entries.async_reload.assert_called_once_with("test_id")

@pytest.mark.asyncio
async def test_setup_sonnen_listener(mock_hass_instance):
    """Testar att Sonnen får sin lokala polling uppsatt och kopplad till PeakGuard."""
    entry = MagicMock()
    entry.data = MOCK_CONFIG.copy()
    entry.data["battery_type"] = "sonnen"
    entry.entry_id = "test_sonnen"

    patch_int = "custom_components.battery_optimizer_light_plus.async_get_integration"
    patch_coord = "custom_components.battery_optimizer_light_plus.BatteryOptimizerLightCoordinator"
    with patch(patch_int, new_callable=AsyncMock) as mock_get_int, patch(patch_coord) as mock_coord_class:
        mock_get_int.return_value = MagicMock()
        mock_coord = mock_coord_class.return_value
        mock_coord.async_config_entry_first_refresh = AsyncMock()
        mock_coord.battery_api.coordinator = MagicMock()
        mock_coord.battery_api.coordinator.async_config_entry_first_refresh = AsyncMock()

        await async_setup_entry(mock_hass_instance, entry)

        # Verifiera att listener lades till och anropa den
        mock_coord.battery_api.coordinator.async_add_listener.assert_called_once()
        callback_func = mock_coord.battery_api.coordinator.async_add_listener.call_args[0][0]
        callback_func()
        mock_hass_instance.async_create_task.assert_called_once()
        coro = mock_hass_instance.async_create_task.call_args[0][0]
        coro.close()

@pytest.mark.asyncio
async def test_peakguard_reporting_methods(mock_hass_instance, mock_battery):
    """Testar de interna HTTP-anropen för _report_* metoderna."""
    coordinator = MagicMock()
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    patch_target = "custom_components.battery_optimizer_light_plus.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_session.post.return_value.__aenter__.return_value = mock_response

        await guard._report_peak(5000, 4000)
        await guard._report_peak_clear(3000, 4000)
        await guard._report_peak_failure(7000, 4000)

        assert mock_session.post.call_count == 3

@pytest.mark.asyncio
async def test_peak_guard_update_exception(mock_hass_instance, mock_battery):
    """Testar den breda except-satsen i PeakGuard.update för att säkerställa att den inte kraschar."""
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, MagicMock(), mock_battery)
    mock_hass_instance.states.get.side_effect = Exception("Simulerad krasch")
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")


@pytest.mark.asyncio
async def test_huawei_battery_apply_action_hold():
    """Krav: Huawei HOLD ska sätta max urladdning till 0 och stoppa forcible charge."""
    from custom_components.battery_optimizer_light_plus.batteries.huawei.huawei import HuaweiBattery

    mock_hass = MagicMock()
    mock_hass.services.async_call = AsyncMock()

    battery = HuaweiBattery(
        hass=mock_hass,
        device_id="huawei_inv_1",
        soc_entity="sensor.soc",
    )

    with patch("homeassistant.helpers.entity_registry.async_get") as mock_er_get, \
             patch("homeassistant.helpers.entity_registry.async_entries_for_device") as mock_entries, \
             patch.object(battery, "_get_related_devices", return_value={"huawei_inv_1"}):
        mock_registry = MagicMock()
        mock_er_get.return_value = mock_registry

        mock_entry = MagicMock()
        mock_entry.domain = "number"
        mock_entry.translation_key = "maximum_discharging_power"
        mock_entry.entity_id = "number.battery_max_discharge"
        mock_entries.return_value = [mock_entry]

        mock_state = MagicMock()
        mock_state.state = "5000"
        mock_hass.states.get.return_value = mock_state

        await battery.apply_action("HOLD")

        # Verifiera att rätt anrop gjordes för att "pausa" batteriet
        mock_hass.services.async_call.assert_any_call(
            "number",
            "set_value",
            {"entity_id": "number.battery_max_discharge", "value": 0},
            blocking=True,
        )
        mock_hass.services.async_call.assert_any_call(
            "huawei_solar",
            "stop_forcible_charge",
            {"device_id": "huawei_inv_1"},
            blocking=True,
        )

@pytest.mark.asyncio
async def test_huawei_battery_apply_action_idle():
    """Krav: Huawei IDLE ska släppa spärren med stop_forcible_charge."""
    from custom_components.battery_optimizer_light_plus.batteries.huawei.huawei import HuaweiBattery

    mock_hass = MagicMock()
    mock_hass.services.async_call = AsyncMock()

    battery = HuaweiBattery(
        hass=mock_hass,
        device_id="huawei_inv_1",
        soc_entity="sensor.soc",
    )

    with patch.object(battery, "_get_related_devices", return_value={"huawei_inv_1"}):
        await battery.apply_action("IDLE")

    mock_hass.services.async_call.assert_called_once_with(
        "huawei_solar", "stop_forcible_charge", {"device_id": "huawei_inv_1"}, blocking=True
    )

@pytest.mark.asyncio
async def test_end_to_end_power_conversion(mock_hass_instance):
    """Krav: Säkerställ att molnets target_power_kw översätts korrekt till Watt för Huawei och Homevolt."""
    from custom_components.battery_optimizer_light_plus.batteries.huawei.huawei import HuaweiBattery
    from custom_components.battery_optimizer_light_plus.batteries.homevolt.homevolt import HomevoltBattery

    # --- 1. Testa Huawei ---
    huawei = HuaweiBattery(mock_hass_instance, "huawei_1", "sensor.soc")
    mock_hass_instance.services.async_call.reset_mock()

    with patch.object(huawei, "_get_related_devices", return_value={"huawei_1"}):
        await huawei.apply_action("CHARGE", target_kw=3.5)

    huawei_call = mock_hass_instance.services.async_call.call_args_list[0]
    assert huawei_call[0][0] == "huawei_solar"
    assert huawei_call[0][1] == "forcible_charge"
    assert huawei_call[0][2]["power"] == 3500, "3.5 kW ska översättas till 3500 W för Huawei"

    # --- 2. Testa Homevolt ---
    homevolt = HomevoltBattery(
        mock_hass_instance, "homevolt_1", "sensor.soc", None, "sensor.bat", None, None
    )
    mock_hass_instance.services.async_call.reset_mock()

    await homevolt.apply_action("DISCHARGE", target_kw=2.2)

    homevolt_call = mock_hass_instance.services.async_call.call_args_list[0]
    assert homevolt_call[0][0] == "homevolt_local"
    assert homevolt_call[0][1] == "add_schedule"
    assert homevolt_call[0][2]["setpoint"] == 2200, "2.2 kW ska översättas till 2200 W för Homevolt"
    assert homevolt_call[0][2]["mode"] == "2", "DISCHARGE ska sätta mode '2' för Homevolt"

@pytest.mark.asyncio
async def test_coordinator_graph_data_fetch(mock_hass_instance, mock_battery):
    """Testar att koordinatorn hämtar grafdata och lägger den i coordinator.data."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        # Mocka post-anropet (/signal)
        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        # Mocka get-anropet (/ha_graph_data)
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={
            "history": [{"timestamp": "2026-04-13T10:00:00Z", "savings_sek": 5.0, "current_solar_kw": 2.5}],
            "forecast": [{"timestamp": "2026-04-13T12:00:00Z", "soc": 40.0}]
        })

        data = await coordinator._async_update_data()

        # Verifiera att datan hamnade rätt
        assert "graph_data" in data
        assert len(data["graph_data"]["history"]) == 1
        assert data["graph_data"]["history"][0]["savings_sek"] == 5.0
        # Verifiera normalisering av current_solar_kw till solar_kw
        assert "current_solar_kw" not in data["graph_data"]["history"][0]
        assert data["graph_data"]["history"][0]["solar_kw"] == 2.5

def test_graph_data_sensor():
    """Testar att graf-sensorn returnerar attributen som förväntat."""
    from custom_components.battery_optimizer_light_plus.sensor import BatteryLightGraphDataSensor
    coordinator = MagicMock()
    coordinator.config = {"api_key": "test_key"}
    coordinator.data = {
        "last_update_time": "2026-04-18T07:12:00+00:00",
        "graph_data": {
            "history": [{"timestamp": "1", "val": 1}],
            "forecast": [{"timestamp": "2", "val": 2}]
        }
    }

    sensor = BatteryLightGraphDataSensor(coordinator)
    assert sensor.state == "OK"
    assert sensor.extra_state_attributes["last_update_time"] == "2026-04-18T07:12:00+00:00"

    # Test utan data
    coordinator.data = None
    assert sensor.state == "Waiting for data"
    assert sensor.extra_state_attributes == {}

@patch("custom_components.battery_optimizer_light_plus.sensor.dt_util")
def test_daily_savings_sensor(mock_dt_util):
    """Testar att dagliga besparingar summeras korrekt utifrån historiken."""
    from custom_components.battery_optimizer_light_plus.sensor import BatteryLightDailySavingsSensor
    coordinator = MagicMock()
    coordinator.api_key = "test_key"

    today = datetime.datetime(2026, 4, 13, 12, 0, 0, tzinfo=datetime.timezone.utc)
    yesterday = today - datetime.timedelta(days=1)

    mock_dt_util.now.return_value = today

    def mock_parse(ts):
        if not ts:
            return None
        try:
            return datetime.datetime.fromisoformat(ts.replace('Z', '+00:00'))
        except Exception:
            return None

    mock_dt_util.parse_datetime.side_effect = mock_parse
    mock_dt_util.as_local.side_effect = lambda dt: dt

    coordinator.data = {
        "graph_data": {
            "history": [
                {"timestamp": yesterday.isoformat(), "savings_sek": 5.0},
                {"timestamp": today.isoformat(), "savings_sek": 10.5},
                {"timestamp": (today + datetime.timedelta(hours=1)).isoformat(), "savings_sek": 15.0},
                {"timestamp": None, "savings_sek": 100.0},
            ]
        }
    }

    sensor = BatteryLightDailySavingsSensor(coordinator)
    # Endast dagens poster (10.5 + 15.0) ska räknas
    assert sensor.state == 25.5

    coordinator.data = None
    assert sensor.state == 0.0

@pytest.mark.asyncio
async def test_coordinator_fetches_ai_summary_after_0600(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska hämta AI-sammanfattningen kl 06:00 lokal tid."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    # Sätt befintlig data så att den inte hämtar på grund av "första uppstart"
    coordinator.data = {"action": "IDLE", "ai_summary": "Gammal text"}
    coordinator._last_ai_fetch_day = datetime.date(2026, 4, 14)  # Igår

    patch_session = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    patch_now = "custom_components.battery_optimizer_light_plus.coordinator.dt_util.now"

    with patch(patch_session) as mock_get_session, patch(patch_now) as mock_now:
        # Fejka klockan till 06:15 idag
        fake_now = datetime.datetime(2026, 4, 15, 6, 15, 0, tzinfo=datetime.timezone.utc)
        mock_now.return_value = fake_now

        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        # Mocka POST-anropet (/signal)
        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        # Mocka GET-anropen för grafer
        mock_graph_resp = MagicMock()
        mock_graph_resp.__aenter__.return_value = mock_graph_resp
        mock_graph_resp.status = 200
        mock_graph_resp.json = AsyncMock(return_value={"history": [], "forecast": []})

        # Mocka GET-anropet för AI-sammanfattningen
        mock_ai_resp = MagicMock()
        mock_ai_resp.__aenter__.return_value = mock_ai_resp
        mock_ai_resp.status = 200
        mock_ai_resp.json = AsyncMock(return_value={"ai_summary": "Ny AI-text från 06:15"})

        # Styr vilket svar som ges beroende på vilken URL som anropas
        def get_side_effect(url, *args, **kwargs):
            if "ha_graph_data" in url:
                return mock_graph_resp
            elif "ha_ai_summary" in url:
                return mock_ai_resp
            return mock_graph_resp

        mock_session.get.side_effect = get_side_effect

        data = await coordinator._async_update_data()

        # Verifiera att datan uppdaterades
        assert data["ai_summary"] == "Ny AI-text från 06:15"
        assert coordinator._last_ai_fetch_day == fake_now.date()

        # Verifiera att GET anropades exakt två gånger (en för graph_data, en för ai_summary)
        calls = mock_session.get.call_args_list
        assert len(calls) == 2
        assert "ha_graph_data" in calls[0][0][0]
        assert "ha_ai_summary" in calls[1][0][0]

@pytest.mark.asyncio
async def test_coordinator_retries_ai_summary_within_window(mock_hass_instance, mock_battery):
    """Krav: Om AI-texten dröjer ska vi fortsätta försöka tills vi får den (öppet fönster)."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    # Vi har standardtexten, och datumet är fortfarande igår
    coordinator.data = {"action": "IDLE", "ai_summary": "Ingen AI-sammanfattning tillgänglig ännu."}
    coordinator._last_ai_fetch_day = datetime.date(2026, 4, 14)

    patch_session = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    patch_now = "custom_components.battery_optimizer_light_plus.coordinator.dt_util.now"

    with patch(patch_session) as mock_get_session, patch(patch_now) as mock_now:
        # Nu är klockan 06:45 (Inom retry-fönstret)
        fake_now = datetime.datetime(2026, 4, 15, 6, 45, 0, tzinfo=datetime.timezone.utc)
        mock_now.return_value = fake_now

        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        mock_graph_resp = MagicMock()
        mock_graph_resp.__aenter__.return_value = mock_graph_resp
        mock_graph_resp.status = 200
        mock_graph_resp.json = AsyncMock(return_value={"history": [], "forecast": []})

        # Nu lyckas AI:n leverera texten
        mock_ai_resp = MagicMock()
        mock_ai_resp.__aenter__.return_value = mock_ai_resp
        mock_ai_resp.status = 200
        mock_ai_resp.json = AsyncMock(return_value={"ai_summary": "Nu kom texten fram!"})

        def get_side_effect(url, *args, **kwargs):
            if "ha_graph_data" in url:
                return mock_graph_resp
            elif "ha_ai_summary" in url:
                return mock_ai_resp
            return mock_graph_resp

        mock_session.get.side_effect = get_side_effect

        data = await coordinator._async_update_data()

        assert data["ai_summary"] == "Nu kom texten fram!"
        assert coordinator._last_ai_fetch_day == fake_now.date()

@pytest.mark.asyncio
async def test_coordinator_ai_summary_waits_for_new_text(mock_hass_instance, mock_battery):
    """Krav: Om API-anropet returnerar samma text som igår, ska vi fortsätta försöka (inom fönstret)."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    # Vi har en gammal text från igår
    old_text = "Sammanfattning för igår: Allt var bra."
    coordinator.data = {"action": "IDLE", "ai_summary": old_text}
    yesterday = datetime.date(2026, 4, 14)
    coordinator._last_ai_fetch_day = yesterday

    patch_session = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    patch_now = "custom_components.battery_optimizer_light_plus.coordinator.dt_util.now"

    with patch(patch_session) as mock_get_session, patch(patch_now) as mock_now:
        # Klockan är 06:16
        fake_now = datetime.datetime(2026, 4, 15, 6, 16, 0, tzinfo=datetime.timezone.utc)
        mock_now.return_value = fake_now

        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        mock_graph_resp = MagicMock()
        mock_graph_resp.__aenter__.return_value = mock_graph_resp
        mock_graph_resp.status = 200
        mock_graph_resp.json = AsyncMock(return_value={"history": [], "forecast": []})

        # Backend skickar samma text som vi redan hade (t.ex. har inte hunnit generera ny)
        mock_ai_resp = MagicMock()
        mock_ai_resp.__aenter__.return_value = mock_ai_resp
        mock_ai_resp.status = 200
        mock_ai_resp.json = AsyncMock(return_value={"ai_summary": old_text})

        def get_side_effect(url, *args, **kwargs):
            if "ha_graph_data" in url:
                return mock_graph_resp
            elif "ha_ai_summary" in url:
                return mock_ai_resp
            return mock_graph_resp

        mock_session.get.side_effect = get_side_effect

        data = await coordinator._async_update_data()

        # Texten är den samma, så vi sparar INTE datumet som "klar för idag"
        assert data["ai_summary"] == old_text
        assert getattr(coordinator, "_last_ai_fetch_day", None) == yesterday

        # I nästa cykel (fortfarande inom samma fönster) gör backend klart texten
        new_text = "Sammanfattning för idag: Nya händelser."
        mock_ai_resp.json = AsyncMock(return_value={"ai_summary": new_text})

        coordinator.data = data
        data2 = await coordinator._async_update_data()

        # Nu ska datumet ha uppdaterats eftersom texten skilde sig från gårdagens
        assert data2["ai_summary"] == new_text
        assert coordinator._last_ai_fetch_day == fake_now.date()


@pytest.mark.asyncio
@pytest.mark.parametrize("ev_state_value, expected_result", [
    ("on", True),
    ("ON", True),
    ("true", True),
    ("1", True),
    ("charging", True),
    ("boosting", True),
    ("Boosting", True),
    ("på", True),
    ("PÅ", True),
    ("charge", True),
    ("sant", True),
    ("SANT", True),
    ("1500", True),  # Numeric value > 0
    ("0", False),
    ("off", False),
    ("false", False),
    ("unavailable", False),
    ("unknown", False),
    ("idle", False),
])
async def test_coordinator_ev_charging_states(mock_hass_instance, mock_battery, ev_state_value, expected_result):
    """Testar att olika tillstånd för EV-laddning hanteras korrekt."""
    config = MOCK_CONFIG.copy()
    config["ev_charging_sensor"] = "sensor.ev_charger"
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.2.3")
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    def mock_get_state(entity_id):
        mock_state = MagicMock()
        if entity_id == "sensor.ev_charger":
            mock_state.state = ev_state_value
        return mock_state
    mock_hass_instance.states.get.side_effect = mock_get_state

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session
        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})
        await coordinator._async_update_data()

        payload = mock_session.post.call_args[1]["json"]
        assert payload["is_ev_charging"] is expected_result

@pytest.mark.asyncio
async def test_peak_guard_updates_coordinator_data_for_generic(mock_hass_instance, mock_battery):
    """Krav: PeakGuard ska skriva över coordinatorns action och target_power så att
    Generic-användares sensorer uppdateras."""
    coordinator = MagicMock()
    coordinator.data = {
        "cloud_action": "HOLD",
        "cloud_target_power_kw": 0.0,
        "action": "HOLD",
        "target_power_kw": 0.0,
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }
    coordinator.async_update_listeners = MagicMock()

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    limit_state = MagicMock()
    limit_state.state = "5.0"
    load_state = MagicMock()
    load_state.state = "7000" # 2kW över gränsen
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None
    mock_hass_instance.states.get.side_effect = get_state_side_effect

    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Verifiera att datan har ändrats lokalt och eventet har avfyrats
    assert coordinator.data["action"] == "DISCHARGE"
    assert coordinator.data["target_power_kw"] == 2.0
    coordinator.async_update_listeners.assert_called()

@pytest.mark.asyncio
async def test_peak_guard_handles_unavailable_sensors(mock_hass_instance, mock_battery):
    """Krav: PeakGuard ska inte krascha eller agera felaktigt om sensorer är 'unavailable' eller 'unknown'."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    # Simulera att anslutningen till växelriktaren/mätaren är nere
    limit_state = MagicMock()
    limit_state.state = "unavailable"

    load_state = MagicMock()
    load_state.state = "unknown"

    soc_state = MagicMock()
    soc_state.state = "unavailable"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Kör logiken
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Verifiera att inga oönskade/farliga styrsignaler skickades under nätverksfelet
    mock_battery.apply_action.assert_not_called()

@pytest.mark.asyncio
async def test_coordinator_passive_mode(mock_hass_instance, mock_battery):
    """Krav: Om client_mode är PASSIVE ska HA inte styra batteriet via molnbeslut."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "CHARGE", "target_power_kw": 2.0, "client_mode": "PASSIVE"})

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()

        mock_battery.apply_action.assert_not_called()
        assert getattr(coordinator, "_is_passive_mode", False) is True

@pytest.mark.asyncio
async def test_coordinator_passive_mode_fallback(mock_hass_instance, mock_battery):
    """Krav: Om integrationen är i PASSIVE mode och tappar nätverket ska den inte tvinga fram IDLE."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    coordinator._is_passive_mode = True  # Senast kända status var passiv
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    patch_sleep = "custom_components.battery_optimizer_light_plus.coordinator.asyncio.sleep"

    with patch(patch_target) as mock_get_session, patch(patch_sleep):
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_fail = MagicMock()
        mock_fail.__aenter__.return_value = mock_fail
        mock_fail.status = 500
        mock_fail.text = AsyncMock(return_value="Server Error")

        mock_session.post.return_value = mock_fail

        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

        # Det lokala batteriet får inte röras!
        mock_battery.apply_action.assert_not_called()

@pytest.mark.asyncio
async def test_peak_guard_aborts_in_passive_mode(mock_hass_instance, mock_battery):
    """Krav: PeakGuard ska inte trigga eller skicka Modbus-anrop när client_mode = PASSIVE."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
        "client_mode": "PASSIVE"
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    # Setup av sensorvärden som normalt skulle trigga PeakGuard
    limit_state = MagicMock()
    limit_state.state = "5.0"
    load_state = MagicMock()
    load_state.state = "7000"
    soc_state = MagicMock()
    soc_state.state = "50"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Kontrollera att PeakGuard avbröt tidigt och inte anropade apply_action
    mock_battery.apply_action.assert_not_called()
    assert guard.is_active is False

@pytest.mark.asyncio
async def test_peak_guard_clears_state_when_switching_to_passive_mode(mock_hass_instance, mock_battery):
    """Krav: Om integrationen växlar till PASSIVE mode ska PeakGuard återställa sina lokala flaggor."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
        "client_mode": "PASSIVE"
    }
    coordinator.async_update_listeners = MagicMock()

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    # Sätt PeakGuard i ett "smutsigt" läge där den tidigare var aktiv med olika åtgärder
    guard._has_reported = True
    guard._in_maintenance = True
    guard._maintenance_reason = "Test Override"

    # Kör update (vi skickar in mockade sensorer även om PeakGuard kommer avbryta tidigt)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Verifiera att flaggorna omedelbart återställdes för att inte störa HA-dashboards
    assert guard.is_active is False
    assert guard.in_maintenance is False
    assert guard.maintenance_reason is None

    # Verifiera att lyssnarna uppdaterades (så att de grafiska sensorerna ritas om i Home Assistant)
    assert coordinator.async_update_listeners.call_count >= 1

@pytest.mark.asyncio
async def test_coordinator_transitions_between_active_and_passive(mock_hass_instance, mock_battery):
    """Krav: Koordinatorn ska kunna växla mellan ACTIVE och PASSIVE dynamiskt vid varje uppdatering."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        # Steg 1: Anrop 1 ger ACTIVE (Standard)
        mock_post.json = AsyncMock(
            return_value={"action": "CHARGE", "target_power_kw": 2.0, "client_mode": "ACTIVE"}
        )
        await coordinator._async_update_data()
        assert getattr(coordinator, "_is_passive_mode", False) is False
        mock_battery.apply_action.assert_called_with("CHARGE", 2.0)

        # Steg 2: Anrop 2 ger PASSIVE (Edge tog över)
        mock_battery.apply_action.reset_mock()
        mock_post.json = AsyncMock(
            return_value={"action": "DISCHARGE", "target_power_kw": 3.0, "client_mode": "PASSIVE"}
        )
        await coordinator._async_update_data()
        assert getattr(coordinator, "_is_passive_mode", False) is True
        mock_battery.apply_action.assert_not_called()  # Ska INTE utföras lokalt!

        # Steg 3: Anrop 3 ger ACTIVE igen (Edge-klienten togs bort)
        mock_post.json = AsyncMock(
            return_value={"action": "HOLD", "target_power_kw": 0.0, "client_mode": "ACTIVE"}
        )
        await coordinator._async_update_data()
        assert getattr(coordinator, "_is_passive_mode", False) is False
        mock_battery.apply_action.assert_called_with("HOLD", 0.0)

@pytest.mark.asyncio
async def test_base_battery_is_offgrid():
    """Testar att BatteryApi:s grundläggande is_offgrid-metod fungerar med en HA-sensor."""
    from custom_components.battery_optimizer_light_plus.batteries.generic import GenericBattery

    hass = MagicMock()
    battery = GenericBattery(hass, "sensor.soc")

    # 1. Om offgrid_sensor saknas helt
    assert await battery.is_offgrid() is False

    # 2. Med konfigurerad sensor som returnerar 'on'
    battery._offgrid_sensor = "binary_sensor.offgrid"
    mock_state = MagicMock()
    mock_state.state = "on"
    hass.states.get.return_value = mock_state

    assert await battery.is_offgrid() is True
    hass.states.get.assert_called_with("binary_sensor.offgrid")

    # 3. Med konfigurerad sensor som returnerar 'off'
    mock_state.state = "off"
    assert await battery.is_offgrid() is False

    # 4. Med sensor som är 'unavailable'
    mock_state.state = "unavailable"
    assert await battery.is_offgrid() is False

@pytest.mark.asyncio
async def test_coordinator_uses_virtual_load_sensor(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska använda virtual_load_sensor som prio 2 för husets förbrukning."""
    config = MOCK_CONFIG.copy()
    config["virtual_load_sensor"] = "sensor.my_custom_house_load"

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.0.0")

    # Batteriet rapporterar in None för förbrukning
    if hasattr(mock_battery, "get_calculated_consumption"):
        del mock_battery.get_calculated_consumption
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    def mock_get_state(entity_id):
        mock_state = MagicMock()
        if entity_id == "sensor.soc":
            mock_state.state = "50"
        elif entity_id == "sensor.my_custom_house_load":
            mock_state.state = "6200" # 6200 W
        return mock_state
    mock_hass_instance.states.get.side_effect = mock_get_state

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})


        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()
        _, kwargs = mock_session.post.call_args
        payload = kwargs['json']

        assert payload["current_consumption_kw"] == 6.2

@pytest.mark.asyncio
async def test_coordinator_payload_includes_inverter_brand(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska skicka med inverter_brand i payloaden till molnet."""
    config = MOCK_CONFIG.copy()
    config["battery_type"] = "generic"

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.0.0")
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        await coordinator._async_update_data()
        _, kwargs = mock_session.post.call_args
        payload = kwargs['json']

        assert payload["inverter_brand"] == "generic"

@pytest.mark.asyncio
async def test_coordinator_url_normalization(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska automatiskt lägga till https:// om användaren angav URL utan protokoll."""
    config = MOCK_CONFIG.copy()
    config["api_url"] = "battery-optimizer-light-development.up.railway.app"

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="1.0.0")
    assert coordinator.base_api_url == "https://battery-optimizer-light-development.up.railway.app"
    assert coordinator.api_url == "https://battery-optimizer-light-development.up.railway.app/signal"

@pytest.mark.asyncio
async def test_coordinator_water_heater_signal_data(mock_hass_instance, mock_battery):
    """Krav: Coordinator ska ta emot och spara water_heater_boost och water_heater_reason från molnet."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 94.0

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={
            "action": "HOLD",
            "reason": "Väntar på kvällstopp",
            "target_power_kw": 0.0,
            "water_heater_boost": True,
            "water_heater_reason": "Solöverskott (1.4 kW) | Batteri 94%"
        })

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        data = await coordinator._async_update_data()

        assert data["water_heater_boost"] is True
        assert data["water_heater_reason"] == "Solöverskott (1.4 kW) | Batteri 94%"

def test_coordinator_device_info(mock_hass_instance):
    """Krav: Coordinator ska exponera giltig device_info för integrationen."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    dev_info = coordinator.device_info
    assert dev_info["identifiers"] == {(DOMAIN, "12345")}
    assert dev_info["name"] == "Battery Optimizer Light Plus"

def test_peakguard_url_normalization(mock_hass_instance, mock_battery):
    """Krav: PeakGuard ska normalisera URL om https:// saknas."""
    config = MOCK_CONFIG.copy()
    config["api_url"] = "battery-optimizer-light-development.up.railway.app"

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config)
    peak_guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)

    assert peak_guard._base_api_url == "https://battery-optimizer-light-development.up.railway.app"

@pytest.mark.asyncio
async def test_water_heater_switch_automatic_control(mock_hass_instance):
    """Testar att water_heater_switch styrs automatiskt vid start och cloud update."""
    from custom_components.battery_optimizer_light_plus.const import CONF_WATER_HEATER_SWITCH

    entry = MagicMock()
    entry.data = MOCK_CONFIG.copy()
    entry.data[CONF_WATER_HEATER_SWITCH] = "switch.ivt_plusvarme"
    entry.entry_id = "test_vh"

    # Mocka initial switch state: off
    mock_switch_state = MagicMock()
    mock_switch_state.state = "off"
    mock_hass_instance.states.get.return_value = mock_switch_state

    patch_int = "custom_components.battery_optimizer_light_plus.async_get_integration"
    patch_coord = "custom_components.battery_optimizer_light_plus.BatteryOptimizerLightCoordinator"
    with patch(patch_int, new_callable=AsyncMock) as mock_get_int, patch(patch_coord) as mock_coord_class:
        mock_get_int.return_value = MagicMock()
        mock_coord = mock_coord_class.return_value
        mock_coord.async_config_entry_first_refresh = AsyncMock()
        mock_coord.data = {
            "water_heater_boost": True,
            "water_heater_reason": "Solöverskott"
        }

        # Setup entry
        assert await async_setup_entry(mock_hass_instance, entry) is True

        # Ska ha anropat switch.turn_on
        mock_hass_instance.services.async_call.assert_called_with(
            "switch",
            "turn_on",
            {"entity_id": "switch.ivt_plusvarme"},
            blocking=False,
        )

        # När switchen redan är on och molnet uppdateras till on ska inte nytt anrop ske
        mock_hass_instance.services.async_call.reset_mock()
        mock_switch_state.state = "on"

        # Hämta _cloud_updated listener
        assert mock_coord.async_add_listener.call_count >= 1
        cloud_listener = mock_coord.async_add_listener.call_args[0][0]

        # Trigga uppdatering när boost=False
        mock_coord.data["water_heater_boost"] = False

        # Utför task skapad av cloud listener
        with patch.object(mock_hass_instance, "async_create_task") as mock_create_task:
            cloud_listener()
            # Kör uppgiften som skapades
            assert mock_create_task.call_count == 2
            coro_peakguard = mock_create_task.call_args_list[0][0][0]
            coro_peakguard.close()
            coro_vvb = mock_create_task.call_args_list[1][0][0]
            await coro_vvb

            mock_hass_instance.services.async_call.assert_called_with(
                "switch",
                "turn_off",
                {"entity_id": "switch.ivt_plusvarme"},
                blocking=False,
            )


@pytest.mark.asyncio
async def test_water_heater_temp_sensor_payload(mock_hass_instance, mock_battery):
    """Testar att coordinatorn skickar med water_heater_temp till /signal när sensorn är angiven."""
    from custom_components.battery_optimizer_light_plus.coordinator import BatteryOptimizerLightCoordinator

    config = {
        "api_url": "https://test.app",
        "api_key": "test_key",
        "battery_type": "generic",
        "soc_sensor": "sensor.soc",
        "water_heater_temp_sensor": "sensor.ivt_vvb_temp",
    }

    mock_soc = MagicMock()
    mock_soc.state = "85"
    mock_temp = MagicMock()
    mock_temp.state = "56.4"

    def get_state(entity_id):
        if entity_id == "sensor.soc":
            return mock_soc
        if entity_id == "sensor.ivt_vvb_temp":
            return mock_temp
        return None

    mock_hass_instance.states.get.side_effect = get_state

    coord = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="0.14.2")
    coord.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 85.0
    mock_battery.get_min_soc.return_value = 0.0

    mock_resp = AsyncMock()
    mock_resp.status = 200
    mock_resp.json = AsyncMock(return_value={
        "action": "IDLE",
        "target_power_kw": 0.0,
        "water_heater_boost": True,
        "water_heater_reason": "Solöverskott"
    })

    mock_session = MagicMock()
    mock_session.post.return_value.__aenter__.return_value = mock_resp

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target, return_value=mock_session):
        data = await coord._async_update_data()
        assert data["water_heater_boost"] is True

        call_kwargs = mock_session.post.call_args[1]
        sent_payload = call_kwargs["json"]
        assert sent_payload["water_heater_temp"] == 56.4


@pytest.mark.asyncio
async def test_graph_view_requires_auth_and_keys_by_entry_id(mock_hass_instance):
    """Testar att BatteryOptimizerGraphView kräver auth och indexerar på entry_id istället för api_key."""
    from custom_components.battery_optimizer_light_plus import BatteryOptimizerGraphView
    from custom_components.battery_optimizer_light_plus.const import DOMAIN

    # 1. Verifiera att requires_auth INTE är False (default i HomeAssistantView är True)
    assert getattr(BatteryOptimizerGraphView, "requires_auth", True) is True

    # 2. Skapa mock-koordinator med entry_id och hemlig api_key
    mock_coord = MagicMock()
    mock_coord.api_key = "secret_credential_12345"
    mock_coord.data = {"graph_data": {"history": [{"action": "CHARGE"}]}}

    mock_hass_instance.data = {
        DOMAIN: {
            "test_entry_id_abc": mock_coord
        }
    }

    view = BatteryOptimizerGraphView(mock_hass_instance)
    mock_request = MagicMock()
    view.json = MagicMock(side_effect=lambda x: x)

    response_data = await view.get(mock_request)
    # Svaret ska vara indexerat på entry_id
    assert "test_entry_id_abc" in response_data
    # Användarens hemliga API-nyckel ska ALDRIG finnas som nyckel i svaret
    assert "secret_credential_12345" not in response_data
    assert response_data["test_entry_id_abc"] == {"history": [{"action": "CHARGE"}]}


@pytest.mark.asyncio
async def test_signal_sends_api_key_in_headers_and_sanitizes_logs(mock_hass_instance, mock_battery, caplog):
    """Testar att /signal skickar API-nyckeln i X-API-Key headern och inte läcker nyckeln i loggen."""
    import logging
    from custom_components.battery_optimizer_light_plus.coordinator import BatteryOptimizerLightCoordinator

    config = {
        "api_url": "https://test.app",
        "api_key": "my_secret_key_999",
        "battery_type": "generic",
        "soc_sensor": "sensor.soc",
    }

    mock_soc = MagicMock()
    mock_soc.state = "50"
    mock_hass_instance.states.get.return_value = mock_soc

    coord = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="0.15.1")
    coord.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0
    mock_battery.get_min_soc.return_value = 0.0

    mock_resp = AsyncMock()
    mock_resp.status = 200
    mock_resp.json = AsyncMock(return_value={"action": "IDLE", "target_power_kw": 0.0})

    mock_session = MagicMock()
    mock_session.post.return_value.__aenter__.return_value = mock_resp

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target, return_value=mock_session), caplog.at_level(logging.DEBUG):
        await coord._async_update_data()

        call_kwargs = mock_session.post.call_args[1]
        sent_headers = call_kwargs["headers"]

        # API-nyckeln ska ligga i headern
        assert sent_headers.get("X-API-Key") == "my_secret_key_999"

        # API-nyckeln ska INTE finnas i JSON-payloaden
        assert "api_key" not in call_kwargs["json"]

        # Loggarna ska ALDRIG innehålla "Light-Request" med hemligheten
        for record in caplog.records:
            if "Light-Request:" in record.message:
                assert "my_secret_key_999" not in record.message




def test_manifest_and_hacs_compliance():
    """Testar att manifest.json och hacs.json uppfyller kraven från Frenck."""
    import json
    from pathlib import Path

    base_path = Path(__file__).parent.parent
    manifest_path = base_path / "custom_components" / "battery_optimizer_light_plus" / "manifest.json"
    hacs_path = base_path / "hacs.json"

    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)

    with open(hacs_path, encoding="utf-8") as f:
        hacs = json.load(f)

    # 1. Minsta version deklarerad i hacs.json (HACS floor)
    assert hacs.get("homeassistant") == "2024.11.0"
    # manifest.json ska inte ha extra nycklar som ogiltigförklarar Hassfest
    assert "homeassistant" not in manifest

    # 2. aiohttp borttagen ur requirements (eftersom det tillhandahålls av core)
    assert not any("aiohttp" in req for req in manifest.get("requirements", []))
    assert manifest.get("requirements") == ["pymodbus>=3.6.8"]


@pytest.mark.asyncio
async def test_peak_guard_does_not_throttle_discharge_during_unrestricted_idle(mock_hass_instance, mock_battery):
    """Krav: När molnet är i obegränsad IDLE (egenförbrukning / Mode 2) täcker batteriet redan
    hela husets last ned till 0 W. PeakGuard får INTE strypa batteriet genom att tvinga fram
    manuell DISCHARGE(current_load - limit_w), och ska dessutom släppa en aktiv peak om molnet
    övergår till obegränsad IDLE. Vid Skyddad Solladdning (export_limit == 0) ska PeakGuard
    däremot gripa in som vanligt."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "IDLE",
        "cloud_action": "IDLE",
        "max_discharge_kw": 3.3,
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
        "sonnen_site_limits": {
            "p_gcp_max_import_limit": 4000,
            "p_gcp_max_export_limit": None,
            "p_bess_inv_max_export_limit": None,
            "p_bess_inv_max_import_limit": None,
        },
    }

    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)
    guard._report_peak = AsyncMock()
    guard._report_peak_clear = AsyncMock()

    limit_state = MagicMock()
    limit_state.state = "4.0"  # 4000 W
    load_state = MagicMock()
    load_state.state = "4500"  # 4500 W (> 4000 W limit)
    soc_state = MagicMock()
    soc_state.state = "55"

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect
    mock_battery.get_current_soc = AsyncMock(return_value=55.0)

    # Fall 1: Obegränsad IDLE och last > limit_w -> Ska INTE trigga PeakGuard DISCHARGE(0.5 kW)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard._has_reported is False
    guard._report_peak.assert_not_called()
    mock_battery.apply_action.assert_called_with(
        "IDLE", sonnen_site_limits=coordinator.data["sonnen_site_limits"]
    )

    # Fall 2: PeakGuard var redan låst (_has_reported=True) när molnet bytte till obegränsad IDLE
    mock_battery.apply_action.reset_mock()
    guard._has_reported = True
    guard._last_sent_command = "PEAK"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard._has_reported is False
    guard._report_peak_clear.assert_called_once_with(4500.0, 4000.0)
    mock_battery.apply_action.assert_called_with(
        "IDLE", sonnen_site_limits=coordinator.data["sonnen_site_limits"]
    )

    # Fall 3: Skyddad Solladdning (p_bess_inv_max_export_limit == 0) -> Batteriurladdning är spärrad,
    # så PeakGuard MÅSTE gripa in vid överlast!
    mock_battery.apply_action.reset_mock()
    coordinator.data["sonnen_site_limits"]["p_bess_inv_max_export_limit"] = 0
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard._has_reported is True
    guard._report_peak.assert_called_once_with(4500.0, 4000.0)
    mock_battery.apply_action.assert_called_with("DISCHARGE", 0.5)


@pytest.mark.asyncio
async def test_peak_guard_waits_for_first_cloud_response(mock_hass_instance, mock_battery):
    """Krav: PeakGuard får inte agera (eller sätta underhållsläge) innan första molnsvaret
    har inkommit och bekräftat client_mode (coordinator.data är None eller tom)."""
    config = MOCK_CONFIG.copy()
    config["external_control_sensor"] = "input_boolean.checkwatt_active"

    coordinator = MagicMock()
    coordinator.data = None

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    guard._report_peak = AsyncMock()

    limit_state = MagicMock(state="5.0")
    load_state = MagicMock(state="7000")
    soc_state = MagicMock(state="50")
    ext_state = MagicMock(state="on")

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        if entity_id == "input_boolean.checkwatt_active":
            return ext_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Fall 1: coordinator.data är None -> ska avbryta direkt
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.is_active is False
    assert guard.in_maintenance is False
    mock_battery.apply_action.assert_not_called()
    guard._report_peak.assert_not_called()

    # Fall 2: coordinator.data är tom dict {} -> ska också avbryta direkt
    coordinator.data = {}
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.is_active is False
    assert guard.in_maintenance is False
    mock_battery.apply_action.assert_not_called()
    guard._report_peak.assert_not_called()


@pytest.mark.asyncio
async def test_coordinator_passive_mode_ignores_maintenance_in_payload(mock_hass_instance, mock_battery):
    """Krav: Om koordinatorn är i passivt läge (_is_passive_mode=True) ska is_in_maintenance
    tvingas till False i signal-payloaden även om peak_guard.in_maintenance råkar vara True."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    mock_pg = MagicMock()
    mock_pg.in_maintenance = True
    coordinator.peak_guard = mock_pg

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE", "client_mode": "PASSIVE"})

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        # Fall 1: Passivt läge -> is_in_maintenance ska vara False trots att peak_guard.in_maintenance är True
        coordinator._is_passive_mode = True
        await coordinator._async_update_data()
        payload_passive = mock_session.post.call_args[1]["json"]
        assert payload_passive["is_in_maintenance"] is False

        # Fall 2: Aktivt läge -> is_in_maintenance ska spegla peak_guard.in_maintenance (True)
        coordinator._is_passive_mode = False
        mock_post.json = AsyncMock(return_value={"action": "IDLE", "client_mode": "ACTIVE"})
        await coordinator._async_update_data()
        payload_active = mock_session.post.call_args[1]["json"]
        assert payload_active["is_in_maintenance"] is True


@pytest.mark.asyncio
async def test_external_control_sensor_resumes_and_applies_cloud_action(mock_hass_instance, mock_battery):
    """Krav: När external_control_sensor är 'on' ska batteriet lämnas ifred även om elbilsladdning
    slås på/av (cloud_action=HOLD). När external_control_sensor slås 'off' ska _in_maintenance
    återställas direkt (även utan battery_status_sensor) och gällande cloud_action (t.ex. HOLD)
    ska verkställas direkt."""
    config = MOCK_CONFIG.copy()
    config["external_control_sensor"] = "input_boolean.checkwatt_active"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "cloud_action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": False,
        "peakguard_status": "Pausad (Elbilsladdning)",
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)

    limit_state = MagicMock(state="5.0")
    load_state = MagicMock(state="2000")  # Låg last (< wake_up_threshold)
    bat_state = MagicMock(state="0")      # Batteriet står på 0 W just i ögonblicket
    soc_state = MagicMock(state="50")
    external_state = MagicMock(state="on")

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.bat_power":
            return bat_state
        if entity_id == "sensor.soc":
            return soc_state
        if entity_id == "input_boolean.checkwatt_active":
            return external_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # Steg 1: Extern styrning slås PÅ -> Skickar IDLE en gång och sätter _in_maintenance = True
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.in_maintenance is True
    assert guard.maintenance_reason == "External Control Active"
    mock_battery.apply_action.assert_called_once_with("IDLE")

    # Steg 2: Elbilsladdning pågår / ändras medan extern styrning är PÅ -> Rör inte batteriet
    mock_battery.apply_action.reset_mock()
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.in_maintenance is True
    mock_battery.apply_action.assert_not_called()

    # Steg 3: Extern styrning slås AV -> _in_maintenance ska släppa direkt (trots val_display=None)
    # och gällande cloud_action (HOLD pga pågående elbilsladdning) ska skickas direkt!
    external_state.state = "off"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.in_maintenance is False
    assert guard.maintenance_reason is None
    mock_battery.apply_action.assert_called_once_with("HOLD")


@pytest.mark.asyncio
async def test_three_tier_priority_hierarchy(mock_hass_instance, mock_battery):
    """Testar de tre prioritetsnivåerna och alla övergångar dem emellan:
    Prio 1: Extern styrning (external_control_sensor)
    Prio 2: Tvinga Spara/Vila (HOLD) via Elbilsladdning (ev_charging_sensor)
    Prio 3: Automatisk BOLP-styrning (molnbeslut + PeakGuard)
    """
    config = MOCK_CONFIG.copy()
    config["external_control_sensor"] = "input_boolean.external_control"
    config["ev_charging_sensor"] = "binary_sensor.ev_charging"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "IDLE",
        "cloud_action": "IDLE",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    guard._report_peak = AsyncMock()

    limit_state = MagicMock(state="5.0")
    load_state = MagicMock(state="8000")  # Hög last (t.ex. 8 kW när elbilen drar igång)
    bat_state = MagicMock(state="0")
    soc_state = MagicMock(state="60")
    external_state = MagicMock(state="off")
    ev_state = MagicMock(state="off")

    def get_state_side_effect(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.bat_power":
            return bat_state
        if entity_id == "sensor.soc":
            return soc_state
        if entity_id == "input_boolean.external_control":
            return external_state
        if entity_id == "binary_sensor.ev_charging":
            return ev_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    # --- STEG 1 (Prio 3 -> Prio 2): Elbilsladdning startar innan molnet hunnit polla ---
    # Trots att coordinator.data har cloud_action="IDLE" och lasten är 8 kW (> 5 kW gräns),
    # ska Prio 2 direkt pausa PeakGuard och tvinga batteriet till HOLD!
    ev_state.state = "on"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.in_maintenance is False
    assert guard.ev_charging_paused is True
    assert guard.is_active is False
    guard._report_peak.assert_not_called()
    mock_battery.apply_action.assert_called_once_with("HOLD")
    assert coordinator.data["action"] == "HOLD"

    # --- STEG 2 (Prio 2 -> Prio 1): Extern styrning slås PÅ under pågående elbilsladdning ---
    # Prio 1 trumfar Prio 2: släpper batteriet till IDLE så extern styrning kan ta över.
    mock_battery.apply_action.reset_mock()
    external_state.state = "on"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.in_maintenance is True
    assert guard.ev_charging_paused is False
    mock_battery.apply_action.assert_called_once_with("IDLE")

    # --- STEG 3 (Under Prio 1): Elbilsladdning slås av och på medan extern styrning är PÅ ---
    # Inga kommandon får skickas till batteriet så länge Prio 1 är aktiv.
    mock_battery.apply_action.reset_mock()
    ev_state.state = "off"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    ev_state.state = "on"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_not_called()

    # --- STEG 4 (Prio 1 -> Prio 2): Extern styrning slås AV medan elbilsladdning fortfarande är PÅ ---
    # Även om molnet under Prio 1 svarade med cloud_action="IDLE", ska Prio 2 direkt tvinga HOLD!
    coordinator.data["cloud_action"] = "IDLE"
    coordinator.data["action"] = "IDLE"
    external_state.state = "off"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.in_maintenance is False
    assert guard.ev_charging_paused is True
    mock_battery.apply_action.assert_called_once_with("HOLD")
    assert coordinator.data["action"] == "HOLD"

    # --- STEG 5 (Prio 2 -> Prio 1 -> EV avslutas under Prio 1 -> Prio 1 AV -> Prio 3): ---
    # Molnet hade hunnit svara "HOLD" / "Pausad (Elbilsladdning)" medan bilen laddade.
    coordinator.data["cloud_action"] = "HOLD"
    coordinator.data["action"] = "HOLD"
    coordinator.data["peakguard_status"] = "Pausad (Elbilsladdning)"

    # Extern styrning slås PÅ (Prio 1)
    mock_battery.apply_action.reset_mock()
    external_state.state = "on"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("IDLE")


    # Medan extern styrning är PÅ avslutas elbilsladdningen (och lasten sjunker till 2000 W)
    mock_battery.apply_action.reset_mock()
    ev_state.state = "off"
    load_state.state = "2000"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_not_called()

    # Nu slås extern styrning AV -> Eftersom elbilsladdningen avslutades under Prio 1
    # ska vi INTE fastna i gammal EV-HOLD, utan gå direkt till Prio 3 (IDLE)!
    external_state.state = "off"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert guard.in_maintenance is False
    assert guard.ev_charging_paused is False
    mock_battery.apply_action.assert_called_once_with("IDLE")
    assert coordinator.data["action"] == "IDLE"


@pytest.mark.asyncio
async def test_coordinator_and_peak_guard_respect_ev_solar_excess_and_prio2(mock_hass_instance, mock_battery):
    """Testar att coordinator.py inte skriver över Prio 2 HOLD med vanlig IDLE/DISCHARGE,
    men tillåter backends 'Pausad (Sol > Elbil)' (IDLE) både i coordinator och PeakGuard."""
    config = MOCK_CONFIG.copy()
    config["ev_charging_sensor"] = "binary_sensor.ev_charging"

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    coordinator.peak_guard = guard
    guard._ev_charging_paused = True

    ev_state = MagicMock(state="on")
    limit_state = MagicMock(state="5.0")
    load_state = MagicMock(state="3000")
    bat_state = MagicMock(state="0")
    soc_state = MagicMock(state="50")

    def get_state_side_effect(entity_id):
        if entity_id == "binary_sensor.ev_charging":
            return ev_state
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.bat_power":
            return bat_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    mock_hass_instance.states.get.side_effect = get_state_side_effect

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})

        # 1. Om ev_charging_paused är True och molnsvaret skulle råka vara vanlig IDLE (utan Sol > Elbil)
        # får koordinatorn INTE skicka IDLE och bryta Prio 2 HOLD.
        mock_post.json = AsyncMock(return_value={"action": "IDLE", "peakguard_status": "Active"})
        await coordinator._async_update_data()
        mock_battery.apply_action.assert_not_called()

        # 2. Om backend däremot svarar "Pausad (Sol > Elbil)" + "IDLE" ska både koordinatorn
        # och PeakGuard tillåta IDLE så att solöverskottet kan ladda batteriet!
        mock_post.json = AsyncMock(return_value={"action": "IDLE", "peakguard_status": "Pausad (Sol > Elbil)"})
        data = await coordinator._async_update_data()
        coordinator.data = data
        mock_battery.apply_action.assert_called_once_with("IDLE", 0.0)

        mock_battery.apply_action.reset_mock()
        await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
        assert coordinator.data["action"] == "IDLE"


@pytest.mark.asyncio
async def test_on_load_change_only_refreshes_on_boolean_priority_transition(mock_hass_instance):
    """Testar att numeriskt effektfladder på ev_charging_sensor (t.ex. 7100 W -> 7250 W)
    INTE spammar coordinator.async_request_refresh(), utan endast vid omslag False <-> True."""
    entry = MagicMock()
    entry.data = MOCK_CONFIG.copy()
    entry.data["ev_charging_sensor"] = "sensor.ev_power_w"
    entry.data["external_control_sensor"] = "input_boolean.ext_ctrl"
    entry.options = {}
    entry.entry_id = "test_prio_debounce"

    patch_int = "custom_components.battery_optimizer_light_plus.async_get_integration"
    patch_coord = "custom_components.battery_optimizer_light_plus.BatteryOptimizerLightCoordinator"
    patch_guard = "custom_components.battery_optimizer_light_plus.PeakGuard"
    patch_track = "custom_components.battery_optimizer_light_plus.async_track_state_change_event"

    with patch(patch_int, new_callable=AsyncMock) as mock_get_int, \
         patch(patch_coord) as mock_coord_class, \
         patch(patch_guard) as mock_guard_class, \
         patch(patch_track) as mock_track:

        mock_get_int.return_value = MagicMock(version="1.0.0")
        mock_coord = mock_coord_class.return_value
        mock_coord.async_config_entry_first_refresh = AsyncMock()
        mock_coord.async_request_refresh = AsyncMock()
        mock_guard = mock_guard_class.return_value
        mock_guard.update = AsyncMock()

        assert await async_setup_entry(mock_hass_instance, entry) is True
        on_load_change = mock_track.call_args[0][2]
        mock_hass_instance.state = CoreState.running

        def make_event(entity_id, old_val, new_val):
            ev = MagicMock()
            ev.data = {
                "entity_id": entity_id,
                "old_state": MagicMock(state=old_val),
                "new_state": MagicMock(state=new_val),
            }
            return ev

        # 1. Start av laddning (0 -> 7100 W, dvs False -> True) -> Ska trigga refresh!
        await on_load_change(make_event("sensor.ev_power_w", "0", "7100"))
        assert mock_coord.async_request_refresh.call_count == 1

        # 2. Effektfladder under pågående laddning (7100 -> 7250 W, True -> True) -> Ska INTE trigga refresh!
        mock_coord.async_request_refresh.reset_mock()
        await on_load_change(make_event("sensor.ev_power_w", "7100", "7250"))
        mock_coord.async_request_refresh.assert_not_called()

        # 3. Avslutad laddning (7250 -> 0 W, True -> False) -> Ska trigga refresh!
        await on_load_change(make_event("sensor.ev_power_w", "7250", "0"))
        assert mock_coord.async_request_refresh.call_count == 1


@pytest.mark.asyncio
async def test_coordinator_sends_ev_power_kw_from_power_sensor(mock_hass_instance, mock_battery):
    """ADR-043: Om en konfigurerad EV-sensor har effektenhet (W/kW) ska ev_power_kw skickas i /signal."""
    config = MOCK_CONFIG.copy()
    config["ev_charging_sensor"] = "sensor.ev_charger_power"

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="0.18.1")
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 70.0

    def mock_get_state(entity_id):
        if entity_id == "sensor.ev_charger_power":
            st = MagicMock(state="7360")
            st.attributes = {"unit_of_measurement": "W"}
            return st
        return None

    mock_hass_instance.states.get.side_effect = mock_get_state

    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "IDLE"})

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": []})

        await coordinator._async_update_data()

        payload = mock_session.post.call_args[1]["json"]
        assert payload["is_ev_charging"] is True
        assert payload["ev_power_kw"] == 7.36


@pytest.mark.asyncio
async def test_peak_guard_stale_huslaststod_pause_releases_hold(mock_hass_instance, mock_battery):
    """När elbilsladdningen avslutats lokalt men molnet ännu har kvar 'Pausad (Huslaststöd ...)' + HOLD
    ska PeakGuard behandla det som en inaktuell EV-paus och släppa batteriet till IDLE."""
    config = MOCK_CONFIG.copy()
    config["ev_charging_sensor"] = "binary_sensor.ev_charging"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "cloud_action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Pausad (Huslaststöd 1.7 kW)",
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    guard._ev_charging_paused = True  # Bilen laddade nyss

    states = {
        "sensor.optimizer_light_peak_limit": MagicMock(state="5.0"),
        "sensor.husets_netto_last_virtuell": MagicMock(state="2000"),
        "sensor.bat_power": MagicMock(state="0"),
        "sensor.soc": MagicMock(state="50"),
        "binary_sensor.ev_charging": MagicMock(state="off"),
    }
    mock_hass_instance.states.get.side_effect = lambda e: states.get(e)

    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    assert guard.ev_charging_paused is False
    mock_battery.apply_action.assert_called_once_with("IDLE")
    assert coordinator.data["action"] == "IDLE"


def _make_ev_power_state(value_str: str, unit: str = "W", last_reported=None, last_updated=None):
    st = MagicMock()
    st.state = value_str
    st.attributes = {"unit_of_measurement": unit}
    st.last_reported = last_reported
    st.last_updated = last_updated
    return st


@pytest.mark.asyncio
async def test_adr044_kalles_scenario_ev_safe_peak_guard(mock_hass_instance, mock_battery):
    """ADR-044: Kalles scenario (6,4 kW totalt, 3,7 kW EV < 3,8 kW gräns) -> kapar 2,4 kW (0 W till bilen).
    Verifierar även att last_reported (HA >= 2024.4) håller sensorn färsk vid jämn effekt samt dödband/anti-fladder."""
    now = datetime.datetime.now(datetime.timezone.utc)
    config = MOCK_CONFIG.copy()
    config["ev_charging_sensor"] = "sensor.ev_charger_power"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "cloud_action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Pausad (Elbilsladdning)",
        "peak_power_kw": 3.8,
        "max_discharge_kw": 3.3,
        "min_soc_buffer": 10.0,
        "ev_house_support_allowed": False,
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)

    # Konstant 3700 W: last_updated är 120 s gammal men last_reported är färsk (5 s)
    ev_state = _make_ev_power_state(
        "3700",
        unit="W",
        last_reported=now - datetime.timedelta(seconds=5),
        last_updated=now - datetime.timedelta(seconds=120),
    )
    load_state = MagicMock(state="6400")
    grid_state = MagicMock(state="6400", attributes={"unit_of_measurement": "W"})
    bat_state = MagicMock(state="0")
    soc_state = MagicMock(state="60")

    states = {
        "sensor.ev_charger_power": ev_state,
        "sensor.husets_netto_last_virtuell": load_state,
        "sensor.grid": grid_state,
        "sensor.bat_power": bat_state,
        "sensor.soc": soc_state,
    }
    mock_hass_instance.states.get.side_effect = lambda e: states.get(e)

    # P_hus = 6400 - 3700 = 2700 W, P_cap = 0.9 * 2700 = 2430 W
    # need = 6400 - 3800 = 2600 W -> target_w = min(2600, 2430) = 2430 -> avrundat 2400 W (2.4 kW)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("DISCHARGE", 2.4)
    assert coordinator.data["action"] == "DISCHARGE"
    assert coordinator.data["target_power_kw"] == 2.4
    assert guard.is_ev_manual_support_active is True

    # Anti-fladder: +100 W (6500 W -> P_hus=2800, P_cap=2520 -> 2500 W; |2500 - 2400| = 100 < 150) -> inget nytt anrop
    mock_battery.apply_action.reset_mock()
    load_state.state = "6500"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_not_called()

    # Större ändring: +200 W (6700 W -> P_hus=3000, P_cap=2700 -> 2700 W; |2700 - 2400| = 300 >= 150) -> nytt anrop
    load_state.state = "6700"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("DISCHARGE", 2.7)


@pytest.mark.asyncio
async def test_adr044_high_ev_power_stays_in_hold_on_cheap_night(mock_hass_instance, mock_battery):
    """ADR-044: 11 kW EV (> 3,8 kW gräns) på billig natt (ev_house_support_allowed=False) -> stannar i HOLD."""
    now = datetime.datetime.now(datetime.timezone.utc)
    config = MOCK_CONFIG.copy()
    config["ev_charging_sensor"] = "sensor.ev_charger_power"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "cloud_action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Pausad (Elbilsladdning)",
        "peak_power_kw": 3.8,
        "max_discharge_kw": 3.3,
        "min_soc_buffer": 10.0,
        "ev_house_support_allowed": False,
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)

    ev_state = _make_ev_power_state("11.0", unit="kW", last_reported=now - datetime.timedelta(seconds=3))
    states = {
        "sensor.ev_charger_power": ev_state,
        "sensor.husets_netto_last_virtuell": MagicMock(state="12500"),
        "sensor.grid": MagicMock(state="12500", attributes={"unit_of_measurement": "W"}),
        "sensor.bat_power": MagicMock(state="0"),
        "sensor.soc": MagicMock(state="80"),
    }
    mock_hass_instance.states.get.side_effect = lambda e: states.get(e)

    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    mock_battery.apply_action.assert_called_once_with("HOLD")
    assert coordinator.data["action"] == "HOLD"
    assert guard.is_ev_manual_support_active is False


@pytest.mark.asyncio
async def test_adr044_stale_ev_power_and_low_soc_fall_back_to_hold(mock_hass_instance, mock_battery):
    """ADR-044 fail-closed: Gammal ev_power_w (> 30 s) eller soc <= min_soc_buffer faller tillbaka till HOLD."""
    now = datetime.datetime.now(datetime.timezone.utc)
    config = MOCK_CONFIG.copy()
    config["ev_charging_sensor"] = "sensor.ev_charger_power"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "cloud_action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Pausad (Elbilsladdning)",
        "peak_power_kw": 3.8,
        "max_discharge_kw": 3.3,
        "min_soc_buffer": 15.0,
        "ev_house_support_allowed": True,
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)

    ev_state = _make_ev_power_state(
        "3700",
        unit="W",
        last_reported=None,
        last_updated=now - datetime.timedelta(seconds=45),
    )
    soc_state = MagicMock(state="60")
    states = {
        "sensor.ev_charger_power": ev_state,
        "sensor.husets_netto_last_virtuell": MagicMock(state="6400"),
        "sensor.grid": MagicMock(state="6400", attributes={"unit_of_measurement": "W"}),
        "sensor.bat_power": MagicMock(state="0"),
        "sensor.soc": soc_state,
    }
    mock_hass_instance.states.get.side_effect = lambda e: states.get(e)

    # 1. Gammal ev_power_w (45 s > 30 s) -> HOLD
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("HOLD")
    assert coordinator.data["action"] == "HOLD"

    # 2. Färsk sensor men soc <= min_soc_buffer (15% <= 15%) -> stannar i HOLD
    mock_battery.apply_action.reset_mock()
    ev_state.last_reported = now - datetime.timedelta(seconds=5)
    soc_state.state = "15"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    discharge_calls = [c for c in mock_battery.apply_action.call_args_list if c.args and c.args[0] == "DISCHARGE"]
    assert not discharge_calls
    assert coordinator.data["action"] == "HOLD"


@pytest.mark.asyncio
async def test_adr044_price_driven_house_support_and_export_protection(mock_hass_instance, mock_battery):
    """ADR-044: Prisstyrt huslaststöd (ev_house_support_allowed=True) täcker 90% av huslasten även under
    effektgränsen, och skickar omedelbart HOLD vid uppmätt export (grid_w < -100 W)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    config = MOCK_CONFIG.copy()
    config["ev_charging_sensor"] = "sensor.ev_charger_power"
    config["solar_sensor"] = "sensor.solar_power"

    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "cloud_action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Pausad (Elbilsladdning)",
        "peak_power_kw": 6.0,
        "max_discharge_kw": 3.3,
        "min_soc_buffer": 10.0,
        "ev_house_support_allowed": True,
    }

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)

    ev_state = _make_ev_power_state("3700", unit="W", last_reported=now - datetime.timedelta(seconds=2))
    solar_state = MagicMock(state="0", attributes={"unit_of_measurement": "W"})
    load_state = MagicMock(state="5500")
    grid_state = MagicMock(state="5500", attributes={"unit_of_measurement": "W"})
    bat_state = MagicMock(state="0")
    soc_state = MagicMock(state="70")

    states = {
        "sensor.ev_charger_power": ev_state,
        "sensor.solar_power": solar_state,
        "sensor.husets_netto_last_virtuell": load_state,
        "sensor.grid": grid_state,
        "sensor.bat_power": bat_state,
        "sensor.soc": soc_state,
    }
    mock_hass_instance.states.get.side_effect = lambda e: states.get(e)

    # 1. Under gränsen (5500 < 6000 W), ev_house_support_allowed=True:
    # P_hus = 5500 - 3700 - 0 = 1800 W -> P_cap = 1620 W -> avrundat 1600 W (1.6 kW)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("DISCHARGE", 1.6)
    assert coordinator.data["action"] == "DISCHARGE"
    assert guard.is_ev_manual_support_active is True

    # 2. Solproduktion 500 W minskar P_hus till 1300 W -> P_cap = 1170 W -> avrundat 1200 W (1.2 kW)
    mock_battery.apply_action.reset_mock()
    solar_state.state = "500"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("DISCHARGE", 1.2)

    # 3. Exportskydd: uppmätt nätimport grid_w = -150 W (< -100 W) -> omedelbart HOLD!
    mock_battery.apply_action.reset_mock()
    grid_state.state = "-150"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("HOLD")
    assert coordinator.data["action"] == "HOLD"
    assert guard.is_ev_manual_support_active is False


@pytest.mark.asyncio
async def test_adr044_two_cars_fail_closed_when_second_car_has_no_power_sensor(mock_hass_instance, mock_battery):
    """Fail-closed: Om Bil 1 rapporterar effekt (3,7 kW) men Bil 2 samtidigt laddar via en binär sensor
    utan effektenhet (kan dra 11 kW) ska både PeakGuard (HOLD) och coordinator (utelämna ev_power_kw)
    falla tillbaka till fail-closed. När Bil 2 slutar ladda fungerar Bil 1 normalt."""
    now = datetime.datetime.now(datetime.timezone.utc)
    config = MOCK_CONFIG.copy()
    config["ev_c1_is_charging"] = "sensor.car1_power"
    config["ev_c2_is_charging"] = "binary_sensor.car2_charging"

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="0.18.1")
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 70.0

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    coordinator.peak_guard = guard
    coordinator.data = {
        "action": "HOLD",
        "cloud_action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Pausad (Elbilsladdning)",
        "peak_power_kw": 3.8,
        "max_discharge_kw": 3.3,
        "min_soc_buffer": 10.0,
        "ev_house_support_allowed": True,
    }

    car1_state = _make_ev_power_state("3700", unit="W", last_reported=now - datetime.timedelta(seconds=2))
    car2_state = MagicMock(state="on", attributes={})
    states = {
        "sensor.car1_power": car1_state,
        "binary_sensor.car2_charging": car2_state,
        "sensor.husets_netto_last_virtuell": MagicMock(state="6400"),
        "sensor.grid": MagicMock(state="6400", attributes={"unit_of_measurement": "W"}),
        "sensor.bat_power": MagicMock(state="0"),
        "sensor.soc": MagicMock(state="70"),
    }
    mock_hass_instance.states.get.side_effect = lambda e: states.get(e)

    # 1. Bil 2 laddar ('on') utan effektenhet -> fail-closed (HOLD) i PeakGuard
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("HOLD")
    assert guard.is_ev_manual_support_active is False

    # 2. Coordinator utelämnar ofullständig ev_power_kw i /signal
    patch_target = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session
        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={"action": "HOLD"})
        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": []})

        await coordinator._async_update_data()
        payload = mock_session.post.call_args[1]["json"]
        assert payload["is_ev_charging"] is True
        assert "ev_power_kw" not in payload

    # 3. När Bil 2 slutar ladda ('off') har vi full effektmätning via Bil 1 -> husstöd fungerar igen!
    mock_battery.apply_action.reset_mock()
    car2_state.state = "off"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("DISCHARGE", 2.4)
    assert guard.is_ev_manual_support_active is True


def test_language_and_peakguard_status_helpers():
    """Testar språkhjälpare och språkoberoende peakguard_status-matchning i const.py."""
    from custom_components.battery_optimizer_light_plus.const import (
        CONF_LANGUAGE,
        get_configured_language,
        get_display_language,
        is_ev_pause_status,
        is_ext_pause_status,
        is_solar_exceeds_ev_status,
    )

    assert get_configured_language(None) is None
    assert get_configured_language({}) is None
    assert get_configured_language({CONF_LANGUAGE: "account"}) is None
    assert get_configured_language({CONF_LANGUAGE: "sv"}) == "sv"
    assert get_configured_language({CONF_LANGUAGE: "EN"}) == "en"

    assert get_display_language({}) == "sv"
    assert get_display_language({CONF_LANGUAGE: "account"}) == "sv"
    assert get_display_language({CONF_LANGUAGE: "sv"}) == "sv"
    assert get_display_language({CONF_LANGUAGE: "en"}) == "en"

    assert is_solar_exceeds_ev_status("Pausad (Sol > Elbil)") is True
    assert is_solar_exceeds_ev_status("Paused (Solar > EV)") is True
    assert is_solar_exceeds_ev_status("Paused (EV Charging)") is False
    assert is_solar_exceeds_ev_status("Active") is False

    assert is_ev_pause_status("Pausad (Elbilsladdning)") is True
    assert is_ev_pause_status("Paused (EV Charging)") is True
    assert is_ev_pause_status("Pausad (Huslaststöd max 1.7 kW)") is True
    assert is_ev_pause_status("Paused (House load support 1.7 kW)") is True
    assert is_ev_pause_status("Paused (Solar > EV)") is True
    assert is_ev_pause_status("Paused (External control)") is False

    assert is_ext_pause_status("Pausad (Extern styrning)") is True
    assert is_ext_pause_status("Paused (External control)") is True
    assert is_ext_pause_status("Paused (EV Charging)") is False


@pytest.mark.asyncio
@pytest.mark.parametrize("lang_setting,expected_lang", [
    ("account", None),
    ("sv", "sv"),
    ("en", "en"),
])
async def test_coordinator_sends_lang_param_based_on_config(
    mock_hass_instance, mock_battery, lang_setting, expected_lang
):
    """Testar att /signal och /ha_graph_data skickar ?lang=sv|en vid val och utelämnar vid 'account'."""
    from custom_components.battery_optimizer_light_plus.const import CONF_LANGUAGE

    config = {**MOCK_CONFIG, CONF_LANGUAGE: lang_setting}
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 50.0

    mock_session = MagicMock()
    mock_post = mock_session.post.return_value.__aenter__.return_value
    mock_post.status = 200
    mock_post.json = AsyncMock(return_value={"action": "IDLE", "reason": "Test"})

    mock_graph_resp = MagicMock()
    mock_graph_resp.__aenter__.return_value = mock_graph_resp
    mock_graph_resp.status = 200
    mock_graph_resp.json = AsyncMock(return_value={"history": [], "forecast": []})

    mock_ai_resp = MagicMock()
    mock_ai_resp.__aenter__.return_value = mock_ai_resp
    mock_ai_resp.status = 200
    mock_ai_resp.json = AsyncMock(return_value={"ai_summary": "No AI summary available yet."})

    def get_side_effect(url, *args, **kwargs):
        if "ha_ai_summary" in url:
            return mock_ai_resp
        return mock_graph_resp

    mock_session.get.side_effect = get_side_effect

    patch_session = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_session, return_value=mock_session):
        await coordinator._async_update_data()

    post_kwargs = mock_session.post.call_args[1]
    get_urls = [c[0][0] for c in mock_session.get.call_args_list]
    graph_url = next(u for u in get_urls if "ha_graph_data" in u)
    ai_url = next(u for u in get_urls if "ha_ai_summary" in u)

    if expected_lang is None:
        assert "params" not in post_kwargs
        assert "lang=" not in graph_url
    else:
        assert post_kwargs.get("params") == {"lang": expected_lang}
        assert f"&lang={expected_lang}" in graph_url

    # /ha_ai_summary ska aldrig få ?lang=
    assert "lang=" not in ai_url


@pytest.mark.asyncio
async def test_peak_guard_handles_english_peakguard_status(mock_hass_instance, mock_battery):
    """PeakGuard ska hantera engelska peakguard_status-strängar identiskt med svenska."""
    config = {
        **MOCK_CONFIG,
        "ev_charging_sensor": "binary_sensor.ev_charging",
    }
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc.return_value = 60.0

    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    coordinator.peak_guard = guard

    # 1. Aktiv EV-laddning men backend svarar "Paused (Solar > EV)" + "IDLE" -> tillåter IDLE
    coordinator.data = {
        "action": "IDLE",
        "cloud_action": "IDLE",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Paused (Solar > EV)",
        "peak_power_kw": 5.0,
    }
    states = {
        "binary_sensor.ev_charging": MagicMock(state="on", attributes={}),
        "sensor.husets_netto_last_virtuell": MagicMock(state="2000"),
        "sensor.bat_power": MagicMock(state="0"),
    }
    mock_hass_instance.states.get.side_effect = lambda e: states.get(e)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("IDLE")


    # 2. EV-laddning avslutad men gammal "Paused (House load support 1.7 kW)" + HOLD -> släpps till IDLE
    mock_battery.apply_action.reset_mock()
    states["binary_sensor.ev_charging"] = MagicMock(state="off", attributes={})
    coordinator.data["action"] = "HOLD"
    coordinator.data["cloud_action"] = "HOLD"
    coordinator.data["peakguard_status"] = "Paused (House load support 1.7 kW)"
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    mock_battery.apply_action.assert_called_once_with("IDLE")


@pytest.mark.asyncio
async def test_peakguard_report_includes_trigger_kind_tariff_and_main_fuse(mock_hass_instance, mock_battery):
    """POST /report_peak och POST /report_peak_failure ska inkludera trigger_kind ('tariff' resp. 'main_fuse')."""
    coordinator = MagicMock()
    coordinator.data = {"peakguard_status": "Active"}
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    patch_target = "custom_components.battery_optimizer_light_plus.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_session.post.return_value.__aenter__.return_value = mock_response

        # 1. Tariff-gräns
        await guard._report_peak(5200, 4500)
        await guard._report_peak_failure(9200, 4500)

        assert mock_session.post.call_args_list[0].kwargs["json"] == {
            "grid_power_kw": 5.2,
            "limit_kw": 4.5,
            "trigger_kind": "tariff",
        }
        assert mock_session.post.call_args_list[1].kwargs["json"] == {
            "grid_power_kw": 9.2,
            "limit_kw": 4.5,
            "trigger_kind": "tariff",
        }

        # 2. Huvudsäkringsgräns (svenska och engelska)
        coordinator.data = {"peakguard_status": "Active (Kapning: 25A Säkr)"}
        await guard._report_peak(17500, 17000)
        coordinator.data = {"peakguard_status": "Active (Main Fuse 20A)"}
        await guard._report_peak_failure(21000, 13800)

        assert mock_session.post.call_args_list[2].kwargs["json"]["trigger_kind"] == "main_fuse"
        assert mock_session.post.call_args_list[3].kwargs["json"]["trigger_kind"] == "main_fuse"


@pytest.mark.asyncio
async def test_peakguard_report_peak_clear_sent_once_per_episode_and_refreshes_graph(
    mock_hass_instance, mock_battery
):
    """POST /report_peak_clear får bara anropas en gång per avslutad episod och triggar snabb graf-refresh."""
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "cloud_action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
        "peak_power_kw": 5.0,
        "max_discharge_kw": 3.3,
    }
    coordinator._async_refresh_graph_data = AsyncMock()
    mock_battery.get_current_soc = AsyncMock(return_value=60.0)
    mock_battery.get_battery_power = AsyncMock(return_value=0.0)
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)

    patch_target = "custom_components.battery_optimizer_light_plus.async_get_clientsession"
    with patch(patch_target) as mock_get_session:
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_session.post.return_value.__aenter__.return_value = mock_response

        # 0. Direkt anrop i vila utan föregående peak ska INTE skicka /report_peak_clear
        await guard._report_peak_clear(2000, 5000)
        assert mock_session.post.call_count == 0

        # 1. Peak startar (7000 W > 5000 W) -> 1x /report_peak + 1x graf-refresh
        states = {"sensor.husets_netto_last_virtuell": MagicMock(state="7000")}
        mock_hass_instance.states.get.side_effect = lambda e: states.get(e)
        await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
        assert mock_session.post.call_count == 1
        assert mock_session.post.call_args_list[0].args[0].endswith("/report_peak")

        # 2. Peak klarnar (3000 W <= 4000 W) -> 1x /report_peak_clear + 1x graf-refresh
        states["sensor.husets_netto_last_virtuell"] = MagicMock(state="3000")
        await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
        assert mock_session.post.call_count == 2
        assert mock_session.post.call_args_list[1].args[0].endswith("/report_peak_clear")

        # 3. Flera efterföljande 5s-cykler i vila + extra direktanrop -> inga fler /report_peak_clear
        await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
        await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
        await guard._report_peak_clear(3000, 5000)
        assert mock_session.post.call_count == 2

        # Verifiera att snabb graf-refresh schemalades exakt 2 gånger (vid /report_peak och /report_peak_clear)
        assert mock_hass_instance.async_create_task.call_count == 2
        for call in mock_hass_instance.async_create_task.call_args_list:
            call.args[0].close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action", "reason_code", "reason"),
    [
        (
            "IDLE",
            "forecast_fallback_self_consumption",
            "Nord Pool-priser saknas, egenförbrukning enligt prisprognos",
        ),
        (
            "IDLE",
            "forecast_fallback_self_consumption",
            "Nord Pool prices missing, self-consumption per price forecast",
        ),
        (
            "HOLD",
            "forecast_fallback_saving_battery",
            "Nord Pool-priser saknas, sparar batteri enligt prisprognos",
        ),
        (
            "HOLD",
            "forecast_fallback_saving_battery",
            "Nord Pool prices missing, saving battery per price forecast",
        ),
    ],
)
async def test_forecast_fallback_reasons_handled_as_normal_idle_hold(
    mock_hass_instance, mock_battery, action, reason_code, reason
):
    """Reservläges-orsaker vid Nord Pool-bortfall behandlas som normala IDLE/HOLD-beslut utan nyckelordskrock."""
    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, MOCK_CONFIG)
    coordinator.battery_api = mock_battery
    mock_battery.get_current_soc = AsyncMock(return_value=60.0)
    mock_battery.get_battery_power = AsyncMock(return_value=0.0)
    mock_battery.apply_action = AsyncMock()

    signal_payload = {
        "action": action,
        "target_power_kw": 0.0,
        "reason": reason,
        "reason_code": reason_code,
        "client_mode": "ACTIVE",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
        "peak_power_kw": 5.0,
        "max_discharge_kw": 3.3,
    }

    mock_session = MagicMock()
    mock_post_resp = AsyncMock()
    mock_post_resp.status = 200
    mock_post_resp.json = AsyncMock(return_value=dict(signal_payload))
    mock_session.post.return_value.__aenter__.return_value = mock_post_resp

    mock_get_resp = AsyncMock()
    mock_get_resp.status = 200
    mock_get_resp.json = AsyncMock(return_value={"history": [], "forecast": []})
    mock_session.get.return_value.__aenter__.return_value = mock_get_resp

    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        data = await coordinator._async_update_data()

    coordinator.data = data
    assert data["action"] == action
    assert data["cloud_action"] == action
    assert data["reason_code"] == reason_code
    mock_battery.apply_action.assert_called_once_with(action, 0.0)

    # Kontrollera även lokal PeakGuard-hantering för HOLD resp. IDLE i reservläge
    guard = PeakGuard(mock_hass_instance, MOCK_CONFIG, coordinator, mock_battery)
    coordinator.peak_guard = guard
    mock_battery.apply_action.reset_mock()

    if action == "HOLD":
        # 1. Normal last men batteriet laddar ur -> PeakGuard tvingar HOLD normalt
        mock_battery.get_battery_power = AsyncMock(return_value=500.0)
        states = {"sensor.husets_netto_last_virtuell": MagicMock(state="2000")}
        mock_hass_instance.states.get.side_effect = lambda e: states.get(e)
        await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
        mock_battery.apply_action.assert_called_once_with("HOLD")

        # 2. Effekttopp under reservlägets HOLD -> PeakGuard ska fortfarande kapa toppen
        mock_battery.apply_action.reset_mock()
        mock_battery.get_battery_power = AsyncMock(return_value=0.0)
        states["sensor.husets_netto_last_virtuell"] = MagicMock(state="7000")
        with patch.object(guard, "_report_peak", AsyncMock()) as mock_report:
            await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
            mock_report.assert_called_once()
        mock_battery.apply_action.assert_called_once_with("DISCHARGE", 2.0)
    else:
        # Obegränsad IDLE i reservläge -> PeakGuard respekterar IDLE och begränsar inte egenförbrukning
        states = {"sensor.husets_netto_last_virtuell": MagicMock(state="7000")}
        mock_hass_instance.states.get.side_effect = lambda e: states.get(e)
        await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
        mock_battery.apply_action.assert_called_once_with("IDLE")
        assert guard.is_active is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "entry_data",
    [
        {"api_url": "https://battery-light-production.up.railway.app", "api_key": "k1"},
        {"api_url": "https://battery-light-production.up.railway.app/", "api_key": "k2"},
        {"api_url": "", "api_key": "k3"},
        {"api_key": "k4"},
        {"backend_url": "https://battery-light-production.up.railway.app/", "api_key": "k5"},
    ],
)
async def test_setup_entry_migrates_legacy_or_empty_api_url(mock_hass_instance, entry_data):
    """Krav: Befintlig entry med gamla Railway-prod-URL:en eller tom URL migreras till nya domänen."""
    from custom_components.battery_optimizer_light_plus.const import DEFAULT_API_URL

    entry = MagicMock()
    entry.entry_id = "migrate_entry"
    entry.data = dict(entry_data)
    entry.options = {}

    patch_int = "custom_components.battery_optimizer_light_plus.async_get_integration"
    patch_coord = "custom_components.battery_optimizer_light_plus.BatteryOptimizerLightCoordinator"
    with patch(patch_int, new_callable=AsyncMock) as mock_get_int, patch(patch_coord) as mock_coord_cls:
        mock_get_int.return_value = MagicMock(version="1.0.0")
        mock_coord = mock_coord_cls.return_value
        mock_coord.async_config_entry_first_refresh = AsyncMock()
        mock_coord.data = {}

        assert await async_setup_entry(mock_hass_instance, entry) is True

        mock_hass_instance.config_entries.async_update_entry.assert_called_once()
        _, kwargs = mock_hass_instance.config_entries.async_update_entry.call_args
        assert kwargs["data"]["api_url"] == DEFAULT_API_URL
        assert kwargs["data"]["api_url"] == "https://api.awestinconsulting.se"

        # Coordinatorn ska också få den migrerade URL:en direkt vid samma uppstart
        coord_config = mock_coord_cls.call_args[0][1]
        assert coord_config["api_url"] == "https://api.awestinconsulting.se"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "custom_url",
    [
        "https://api-dev.awestinconsulting.se",
        "https://battery-optimizer-light-development.up.railway.app",
        "battery-optimizer-light-development.up.railway.app",
        "https://api.awestinconsulting.se",
    ],
)
async def test_setup_entry_preserves_custom_or_current_api_url(mock_hass_instance, custom_url):
    """Krav: Egen/dev-URL (samt redan migrerad standard-URL) ska lämnas helt orörd."""
    entry = MagicMock()
    entry.entry_id = "custom_url_entry"
    entry.data = {"api_url": custom_url, "api_key": "dev-key"}
    entry.options = {}

    patch_int = "custom_components.battery_optimizer_light_plus.async_get_integration"
    patch_coord = "custom_components.battery_optimizer_light_plus.BatteryOptimizerLightCoordinator"
    with patch(patch_int, new_callable=AsyncMock) as mock_get_int, patch(patch_coord) as mock_coord_cls:
        mock_get_int.return_value = MagicMock(version="1.0.0")
        mock_coord = mock_coord_cls.return_value
        mock_coord.async_config_entry_first_refresh = AsyncMock()
        mock_coord.data = {}

        assert await async_setup_entry(mock_hass_instance, entry) is True

        mock_hass_instance.config_entries.async_update_entry.assert_not_called()
        coord_config = mock_coord_cls.call_args[0][1]
        assert coord_config["api_url"] == custom_url


@pytest.mark.asyncio
async def test_endpoints_and_api_key_auth_with_new_default_domain(mock_hass_instance, mock_battery):
    """Krav: X-API-Key och endpoints (/signal, /ha_graph_data, /ha_ai_summary, /report_peak*) fungerar."""
    from custom_components.battery_optimizer_light_plus.const import DEFAULT_API_URL

    config = {
        "api_url": DEFAULT_API_URL,
        "api_key": "secret-prod-key",
        "soc_sensor": "sensor.soc",
        "grid_sensor": "sensor.grid",
        "battery_power_sensor": "sensor.bat_power",
    }
    mock_battery.get_current_soc.return_value = 60.0

    coordinator = BatteryOptimizerLightCoordinator(mock_hass_instance, config, version="2.0.0")
    coordinator.battery_api = mock_battery
    assert coordinator.base_api_url == "https://api.awestinconsulting.se"
    assert coordinator.api_url == "https://api.awestinconsulting.se/signal"

    mock_session = MagicMock()
    mock_post_resp = AsyncMock()
    mock_post_resp.status = 200
    mock_post_resp.json = AsyncMock(return_value={"action": "IDLE", "target_power_kw": 0.0})
    mock_session.post.return_value.__aenter__.return_value = mock_post_resp

    mock_get_resp = AsyncMock()
    mock_get_resp.status = 200
    mock_get_resp.json = AsyncMock(return_value={"history": [], "forecast": [], "ai_summary": "OK"})
    mock_session.get.return_value.__aenter__.return_value = mock_get_resp

    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        await coordinator._async_update_data()

    # /signal med X-API-Key
    post_url, post_kwargs = mock_session.post.call_args[0][0], mock_session.post.call_args[1]
    assert post_url == "https://api.awestinconsulting.se/signal"
    assert post_kwargs["headers"]["X-API-Key"] == "secret-prod-key"

    # /ha_graph_data och /ha_ai_summary
    get_calls = [(c[0][0], c[1]["headers"]) for c in mock_session.get.call_args_list]
    graph_calls = [c for c in get_calls if c[0].startswith("https://api.awestinconsulting.se/ha_graph_data")]
    ai_calls = [c for c in get_calls if c[0] == "https://api.awestinconsulting.se/ha_ai_summary"]
    assert len(graph_calls) == 1
    assert graph_calls[0][1]["X-API-Key"] == "secret-prod-key"
    assert len(ai_calls) == 1
    assert ai_calls[0][1].get("x-api-key") == "secret-prod-key" or ai_calls[0][1].get("X-API-Key") == "secret-prod-key"

    # PeakGuard /report_peak, /report_peak_clear, /report_peak_failure med X-API-Key
    guard = PeakGuard(mock_hass_instance, config, coordinator, mock_battery)
    assert guard._base_api_url == "https://api.awestinconsulting.se"
    mock_session.post.reset_mock()

    with patch(
        "custom_components.battery_optimizer_light_plus.async_get_clientsession",
        return_value=mock_session,
    ):
        await guard._report_peak(6500.0, 5000.0)
        await guard._report_peak_clear(4000.0, 5000.0)
        await guard._report_peak_failure(7000.0, 5000.0)

    for call in mock_hass_instance.async_create_task.call_args_list:
        coro = call.args[0]
        if hasattr(coro, "close"):
            coro.close()

    reported = [(c[0][0], c[1]["headers"]) for c in mock_session.post.call_args_list]
    assert reported == [
        ("https://api.awestinconsulting.se/report_peak", {"X-API-Key": "secret-prod-key"}),
        ("https://api.awestinconsulting.se/report_peak_clear", {"X-API-Key": "secret-prod-key"}),
        ("https://api.awestinconsulting.se/report_peak_failure", {"X-API-Key": "secret-prod-key"}),
    ]
















