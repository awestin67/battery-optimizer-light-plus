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
import aiohttp
from unittest.mock import MagicMock, AsyncMock, patch
from custom_components.battery_optimizer_light_plus import PeakGuard
from custom_components.battery_optimizer_light_plus.battery_factory import create_battery_api
from custom_components.battery_optimizer_light_plus.batteries.sonnen.sonnen import SonnenBattery
from custom_components.battery_optimizer_light_plus.batteries.sonnen.api import SonnenAPI
from custom_components.battery_optimizer_light_plus.coordinator import BatteryOptimizerLightCoordinator
from custom_components.battery_optimizer_light_plus.const import (
    CONF_BATTERY_TYPE,
    BATTERY_TYPE_SONNEN,
    CONF_HOST,
    CONF_PORT,
    CONF_API_TOKEN,
    CONF_SOC_SENSOR,
)

@pytest.mark.asyncio
async def test_create_sonnen_battery():
    """Test the instantiation of SonnenBattery through the factory."""
    hass = MagicMock()
    config = {
        CONF_BATTERY_TYPE: BATTERY_TYPE_SONNEN,
        CONF_HOST: "1.2.3.4",
        CONF_PORT: 8080,
        CONF_API_TOKEN: "test_token",
        CONF_SOC_SENSOR: "sensor.sonnen_soc",
    }

    patch_api = "custom_components.battery_optimizer_light_plus.batteries.sonnen.api.SonnenAPI"
    patch_session = "custom_components.battery_optimizer_light_plus.battery_factory.async_get_clientsession"
    with patch(patch_api) as mock_sonnen_api, \
         patch(patch_session) as mock_session:
        mock_session.return_value = "mocked_session"
        battery_api = create_battery_api(hass, config)

        assert isinstance(battery_api, SonnenBattery)
        mock_sonnen_api.assert_called_once_with(
            host="1.2.3.4",
            port=8080,
            token="test_token",
            session="mocked_session",
        )

@pytest.mark.asyncio
async def test_create_sonnen_battery_without_soc_sensor():
    """Testar att SonnenBattery kan initieras även om soc_sensor saknas (förebygger KeyError)."""
    hass = MagicMock()
    # Konfiguration HELT UTAN CONF_SOC_SENSOR
    config = {
        CONF_BATTERY_TYPE: BATTERY_TYPE_SONNEN,
        CONF_HOST: "1.2.3.4",
        CONF_PORT: 8080,
        CONF_API_TOKEN: "test_token",
    }

    patch_api = "custom_components.battery_optimizer_light_plus.batteries.sonnen.api.SonnenAPI"
    patch_session = "custom_components.battery_optimizer_light_plus.battery_factory.async_get_clientsession"
    with patch(patch_api), patch(patch_session):
        battery_api = create_battery_api(hass, config)
        assert isinstance(battery_api, SonnenBattery)

@pytest.fixture
def mock_sonnen_api():
    """Mockerar SonnenAPI."""
    api = MagicMock()
    api.async_get_status = AsyncMock()
    api.async_set_operating_mode = AsyncMock()
    api.async_charge = AsyncMock()
    api.async_discharge = AsyncMock()
    api.async_get_software_version = AsyncMock(return_value="1.30.0")
    api.async_set_site_limits = AsyncMock(return_value=True)
    api.async_get_site_limits = AsyncMock(return_value=None)
    return api

@pytest.fixture
def sonnen_battery(mock_sonnen_api):
    """Skapar en instans av SonnenBattery."""
    hass = MagicMock()
    hass.states.get = MagicMock()
    return SonnenBattery(hass, mock_sonnen_api, "sensor.sonnen_soc")

@pytest.mark.asyncio
async def test_get_current_soc_from_api(sonnen_battery, mock_sonnen_api):
    """Testar att SoC hämtas primärt via lokalt API."""
    sonnen_battery.coordinator.data = {"USOC": 55}

    soc = await sonnen_battery.get_current_soc()

    assert soc == 55.0
    sonnen_battery._hass.states.get.assert_not_called()

@pytest.mark.asyncio
async def test_get_current_soc_fallback_sensor(sonnen_battery, mock_sonnen_api):
    """Testar att SoC faller tillbaka på HA-sensorn om API:et kraschar."""
    sonnen_battery.coordinator.data = None  # Simulerar ett kraschat nätverk

    mock_state = MagicMock()
    mock_state.state = "60"
    sonnen_battery._hass.states.get.return_value = mock_state

    soc = await sonnen_battery.get_current_soc()

    assert soc == 60.0
    sonnen_battery._hass.states.get.assert_called_once_with("sensor.sonnen_soc")

@pytest.mark.asyncio
async def test_apply_action_charge(sonnen_battery, mock_sonnen_api):
    """Testar att CHARGE aktiverar manuellt läge (1) och skickar laddning."""
    await sonnen_battery.apply_action("CHARGE", target_kw=4.0)

    # Ska sättas till manuellt läge
    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(1)
    # 4.0 kW ska bli 4000 W
    mock_sonnen_api.async_charge.assert_called_once_with(4000)

@pytest.mark.asyncio
async def test_apply_action_discharge(sonnen_battery, mock_sonnen_api):
    """Testar att DISCHARGE aktiverar manuellt läge (1) och skickar urladdning."""
    await sonnen_battery.apply_action("DISCHARGE", target_kw=1.5)

    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(1)
    mock_sonnen_api.async_discharge.assert_called_once_with(1500)

@pytest.mark.asyncio
async def test_apply_action_hold(sonnen_battery, mock_sonnen_api):
    """Testar att HOLD sätter manuellt läge (1) och nollar effekten."""
    await sonnen_battery.apply_action("HOLD")

    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(1)
    # Hold görs genom att skicka 0 W till både laddning och urladdning
    mock_sonnen_api.async_charge.assert_called_once_with(0)
    mock_sonnen_api.async_discharge.assert_called_once_with(0)

@pytest.mark.asyncio
async def test_apply_action_idle(sonnen_battery, mock_sonnen_api):
    """Testar att IDLE släpper batteriet till auto-läge (2)."""
    await sonnen_battery.apply_action("IDLE")

    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(2)
    # Inga effektkommandon ska skickas
    mock_sonnen_api.async_charge.assert_not_called()
    mock_sonnen_api.async_discharge.assert_not_called()

@pytest.mark.asyncio
async def test_get_virtual_load(sonnen_battery):
    """Testar att virtuell last beräknas korrekt (Consumption - Production)."""
    sonnen_battery.coordinator.data = {"Consumption_W": 5000, "Production_W": 2000}
    load = await sonnen_battery.get_virtual_load()
    assert load == 3000.0

    # Testar fallback om data saknas
    sonnen_battery.coordinator.data = {"Consumption_W": 5000}
    assert await sonnen_battery.get_virtual_load() is None

    # Test ValueError
    sonnen_battery.coordinator.data = {"Consumption_W": "invalid", "Production_W": 2000}
    assert await sonnen_battery.get_virtual_load() is None

@pytest.mark.asyncio
async def test_get_solar_power(sonnen_battery):
    """Testar att solproduktionen hämtas korrekt från Sonnen."""
    sonnen_battery.coordinator.data = {"Production_W": 4200}
    solar_power = await sonnen_battery.get_solar_power()
    assert solar_power == 4200.0

    sonnen_battery.coordinator.data = {}
    assert await sonnen_battery.get_solar_power() is None

    # Test ValueError
    sonnen_battery.coordinator.data = {"Production_W": "invalid_value"}
    assert await sonnen_battery.get_solar_power() is None

@pytest.mark.asyncio
async def test_get_battery_power(sonnen_battery):
    """Testar att batterieffekt hämtas korrekt."""
    sonnen_battery.coordinator.data = {"Pac_total_W": -1500}
    power = await sonnen_battery.get_battery_power()
    assert power == -1500.0

    sonnen_battery.coordinator.data = {}
    assert await sonnen_battery.get_battery_power() is None

    # Test ValueError
    sonnen_battery.coordinator.data = {"Pac_total_W": "invalid"}
    assert await sonnen_battery.get_battery_power() is None

@pytest.mark.asyncio
async def test_get_grid_power(sonnen_battery):
    """Testar att nätutbyte hämtas korrekt."""
    sonnen_battery.coordinator.data = {"GridFeedIn_W": 300}
    power = await sonnen_battery.get_grid_power()
    # Om API returnerar positivt (Export), ska metoden ge negativt.
    assert power == -300.0

    sonnen_battery.coordinator.data = {}
    assert await sonnen_battery.get_grid_power() is None

    # Test ValueError
    sonnen_battery.coordinator.data = {"GridFeedIn_W": "invalid"}
    assert await sonnen_battery.get_grid_power() is None

@pytest.mark.asyncio
async def test_get_status_text(sonnen_battery):
    """Testar att systemstatus hämtas korrekt."""
    sonnen_battery.coordinator.data = {"SystemStatus": "OnGrid"}
    status = await sonnen_battery.get_status_text()
    assert status == "OnGrid"

    sonnen_battery.coordinator.data = {}
    assert await sonnen_battery.get_status_text() is None

@pytest.mark.asyncio
async def test_is_offgrid_from_api(sonnen_battery):
    """Testar att is_offgrid använder Sonnen API:ets SystemStatus primärt."""
    sonnen_battery.coordinator.data = {"SystemStatus": "OffGrid"}
    assert await sonnen_battery.is_offgrid() is True

    sonnen_battery.coordinator.data = {"SystemStatus": "OnGrid"}
    assert await sonnen_battery.is_offgrid() is False

    # Testar okända värden
    sonnen_battery.coordinator.data = {"SystemStatus": "Backup"}
    assert await sonnen_battery.is_offgrid() is True

@pytest.mark.asyncio
async def test_is_offgrid_fallback_sensor(sonnen_battery):
    """Testar att is_offgrid faller tillbaka på HA-sensorn om API-data saknas."""
    # Data saknar SystemStatus
    sonnen_battery.coordinator.data = {}
    sonnen_battery._offgrid_sensor = "binary_sensor.my_offgrid"

    mock_state = MagicMock()
    mock_state.state = "on"
    sonnen_battery._hass.states.get.return_value = mock_state

    assert await sonnen_battery.is_offgrid() is True
    sonnen_battery._hass.states.get.assert_called_once_with("binary_sensor.my_offgrid")

    # Testa avstängd sensor
    mock_state.state = "off"
    assert await sonnen_battery.is_offgrid() is False

@pytest.mark.asyncio
async def test_sonnen_api_methods():
    """Testar att SonnenAPI sätter ihop och skickar korrekta HTTP-anrop."""
    mock_session = MagicMock()
    mock_response = AsyncMock()

    # aiohttp:s raise_for_status är synkron, så vi mockar den specifikt
    mock_response.raise_for_status = MagicMock()
    mock_response.status = 200

    # Konfigurera mock_session att returnera mock_response när den anropas med 'async with'
    mock_session.get.return_value.__aenter__.return_value = mock_response
    mock_session.put.return_value.__aenter__.return_value = mock_response
    mock_session.post.return_value.__aenter__.return_value = mock_response

    api = SonnenAPI("192.168.1.50", 80, "my-secret-token", mock_session)

    expected_headers = {"Auth-Token": "my-secret-token", "Content-Type": "application/json"}

    # 1. Test get_status
    mock_response.json.side_effect = [{"USOC": 50}, {"EM_USOC": 5}]
    status = await api.async_get_status()
    assert status == {"USOC": 50, "EM_USOC": 5}

    assert mock_session.get.call_count == 2
    mock_session.get.assert_any_call(
        "http://192.168.1.50:80/api/v2/status", headers=expected_headers
    )
    mock_session.get.assert_any_call(
        "http://192.168.1.50:80/api/v2/configurations", headers=expected_headers
    )

    # 2. Test set_operating_mode via /api/v2/site/configurations
    assert await api.async_set_operating_mode(1) is True
    mock_session.put.assert_called_once_with(
        "http://192.168.1.50:80/api/v2/site/configurations",
        json={"EM_OperatingMode": "1", "EM_USOC": "5"},
        headers=expected_headers,
        timeout=aiohttp.ClientTimeout(total=5),
    )

    # 3. Test charge
    assert await api.async_charge(3000) is True
    mock_session.post.assert_any_call(
        "http://192.168.1.50:80/api/v2/setpoint/charge/3000", json={}, headers=expected_headers
    )

    # 4. Test discharge
    assert await api.async_discharge(2500) is True
    mock_session.post.assert_any_call(
        "http://192.168.1.50:80/api/v2/setpoint/discharge/2500", json={}, headers=expected_headers
    )


@pytest.mark.asyncio
async def test_sonnen_api_set_operating_mode_form_encoded_fallback():
    """Testar att SonnenAPI faller tillbaka till form-encoded /api/v2/configurations om site/configurations misslyckas.
    """
    mock_session = MagicMock()
    mock_resp_fail = MagicMock(status=404)
    mock_resp_fail.text = AsyncMock(return_value="Not Found")
    mock_resp_ok = MagicMock(status=200)
    mock_resp_ok.text = AsyncMock(return_value="OK")

    # Anrop 1 och 2 till site/configurations misslyckas, anrop 3 till configurations (form-encoded) lyckas
    mock_session.put.side_effect = [
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_fail), __aexit__=AsyncMock()),
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_fail), __aexit__=AsyncMock()),
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_ok), __aexit__=AsyncMock()),
    ]

    api = SonnenAPI("192.168.1.50", 80, "my-secret-token", mock_session)
    api._last_em_usoc = "10"

    assert await api.async_set_operating_mode(2) is True
    assert mock_session.put.call_count == 3
    # Verifiera att det tredje anropet gjordes till /api/v2/configurations med form-encoded data
    mock_session.put.assert_called_with(
        "http://192.168.1.50:80/api/v2/configurations",
        data={"EM_OperatingMode": "2"},
        headers={"Auth-Token": "my-secret-token"},
        timeout=aiohttp.ClientTimeout(total=5),
    )
    assert api._last_operating_mode == "2"


@pytest.mark.asyncio
async def test_sonnen_api_software_version_and_site_limits():
    """Testar att SonnenAPI implementerar DE_Software och Site Limits korrekt."""
    mock_session = MagicMock()
    mock_response = AsyncMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.status = 200

    mock_session.get.return_value.__aenter__.return_value = mock_response
    mock_session.put.return_value.__aenter__.return_value = mock_response

    api = SonnenAPI("192.168.1.50", 80, "my-token", mock_session)
    expected_headers = {"Auth-Token": "my-token", "Content-Type": "application/json"}

    # 1. async_get_software_version med dict
    mock_response.json = AsyncMock(return_value={"DE_Software": "1.35.14"})
    sw = await api.async_get_software_version()
    assert sw == "1.35.14"
    mock_session.get.assert_called_with(
        "http://192.168.1.50:80/api/v2/configurations/DE_Software",
        headers=expected_headers,
        timeout=aiohttp.ClientTimeout(total=5),
    )

    # 2. async_get_software_version med raw string
    mock_response.json = AsyncMock(return_value="1.36.0")
    assert await api.async_get_software_version() == "1.36.0"

    # 2b. async_get_software_version fallback till /api/v2/configurations vid 404 på DE_Software
    mock_resp_404 = MagicMock(status=404)
    mock_resp_404.text = AsyncMock(return_value="Not Found")
    mock_resp_conf = MagicMock(status=200)
    mock_resp_conf.json = AsyncMock(return_value={"DE_Software": "1.37.0"})
    mock_session.get.side_effect = [
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_404), __aexit__=AsyncMock()),
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_conf), __aexit__=AsyncMock()),
    ]
    assert await api.async_get_software_version() == "1.37.0"
    mock_session.get.side_effect = None

    # 3. async_get_software_version felhantering
    mock_session.get.side_effect = Exception("Network timeout")
    assert await api.async_get_software_version() is None
    mock_session.get.side_effect = None

    # 4. async_set_site_limits success med standardduration
    mock_response.status = 200
    limits = {
        "p_gcp_max_import_limit": 4500,
        "p_gcp_max_export_limit": 0,
        "empty_field": None,
    }
    assert await api.async_set_site_limits(limits) is True
    # Verifiera att None rensats och duration sattes
    mock_session.put.assert_called_with(
        "http://192.168.1.50:80/api/v2/site/limits",
        json={"p_gcp_max_import_limit": 4500, "p_gcp_max_export_limit": 0, "duration": "PT600S"},
        headers=expected_headers,
        timeout=aiohttp.ClientTimeout(total=5),
    )

    # 5. async_set_site_limits med egen duration och status 204
    mock_response.status = 204
    assert await api.async_set_site_limits({"duration": "PT60S"}) is True

    # 6. async_set_site_limits vid felstatus (t.ex. gammal BMS som svarar 400 utan "EM2")
    mock_response.status = 400
    mock_response.text = AsyncMock(return_value="Bad Request")
    assert await api.async_set_site_limits({"p_gcp_max_import_limit": 4500}) is False
    assert api.site_limits_supported is False
    api.site_limits_supported = True
    api._site_limits_em2_logged = False

    # 7. async_set_site_limits vid felstatus med EM2-krav och lyckad retry
    mock_resp_em2 = MagicMock(status=400)
    mock_resp_em2.text = AsyncMock(return_value='{"error":"Site limits can only be set in EM2"}')
    mock_resp_mode2 = MagicMock(status=200)
    mock_resp_mode2.text = AsyncMock(return_value='{"EM_OperatingMode":"2"}')
    mock_resp_ok = MagicMock(status=200)
    mock_resp_ok.text = AsyncMock(return_value='{}')
    mock_session.put.side_effect = [
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_em2), __aexit__=AsyncMock()),
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_mode2), __aexit__=AsyncMock()),
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_ok), __aexit__=AsyncMock()),
    ]
    with patch("asyncio.sleep", new_callable=AsyncMock):
        assert await api.async_set_site_limits({"p_bess_inv_max_export_limit": 0}) is True
    assert api.site_limits_supported is True
    mock_session.put.side_effect = None

    # 7b. async_set_site_limits vid felstatus med EM2-krav och misslyckad retry avaktiverar site_limits_supported
    api.site_limits_supported = True
    api._site_limits_em2_logged = False
    mock_resp_em2_again = MagicMock(status=400)
    mock_resp_em2_again.text = AsyncMock(return_value='{"error":"Site limits can only be set in EM2"}')
    mock_session.put.side_effect = [
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_em2), __aexit__=AsyncMock()),
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_mode2), __aexit__=AsyncMock()),
        MagicMock(__aenter__=AsyncMock(return_value=mock_resp_em2_again), __aexit__=AsyncMock()),
    ]
    with patch("asyncio.sleep", new_callable=AsyncMock):
        assert await api.async_set_site_limits({"p_bess_inv_max_export_limit": 0}) is False
    assert api.site_limits_supported is False
    # Nästa anrop returnerar direkt False utan nätverksanrop
    mock_session.put.reset_mock()
    assert await api.async_set_site_limits({"p_bess_inv_max_export_limit": 0}) is False
    mock_session.put.assert_not_called()
    mock_session.put.side_effect = None
    api.site_limits_supported = True

    # 7c. async_set_site_limits vid exception
    mock_session.put.side_effect = Exception("Connection error")
    assert await api.async_set_site_limits({"p_gcp_max_import_limit": 4500}) is False
    mock_session.put.side_effect = None

    # 8. async_get_site_limits success
    mock_response.status = 200
    mock_response.json = AsyncMock(return_value={"p_gcp_max_import_limit": 4500})
    assert await api.async_get_site_limits() == {"p_gcp_max_import_limit": 4500}

    # 9. async_get_site_limits exception
    mock_session.get.side_effect = Exception("Get limits failed")
    assert await api.async_get_site_limits() is None


@pytest.mark.asyncio
async def test_sonnen_version_detection(sonnen_battery, mock_sonnen_api):
    """Testar att firmware-version detekteras och modern EMS aktiveras vid >= 1.35.14."""
    # 1. Version 1.35.14 aktiverar modern EMS
    mock_sonnen_api.async_get_software_version.return_value = "1.35.14"
    await sonnen_battery.async_init_version()
    assert sonnen_battery.software_version == "1.35.14"
    assert sonnen_battery.is_modern_ems is True

    # 2. Version 1.36.0 aktiverar modern EMS
    mock_sonnen_api.async_get_software_version.return_value = "1.36.0"
    await sonnen_battery.async_init_version()
    assert sonnen_battery.software_version == "1.36.0"
    assert sonnen_battery.is_modern_ems is True

    # 3. Äldre version (1.30.0) använder legacy
    mock_sonnen_api.async_get_software_version.return_value = "1.30.0"
    await sonnen_battery.async_init_version()
    assert sonnen_battery.software_version == "1.30.0"
    assert sonnen_battery.is_modern_ems is False

    # 4. Ingen version (None)
    mock_sonnen_api.async_get_software_version.return_value = None
    sonnen_battery._software_version = None
    sonnen_battery._is_modern_ems = False
    await sonnen_battery.async_init_version()
    assert sonnen_battery.software_version is None
    assert sonnen_battery.is_modern_ems is False

    # 5. Ogiltig version kraschar inte
    mock_sonnen_api.async_get_software_version.return_value = "invalid-version"
    await sonnen_battery.async_init_version()
    assert sonnen_battery.software_version == "invalid-version"


@pytest.mark.asyncio
async def test_sonnen_update_data_with_site_limits(sonnen_battery, mock_sonnen_api):
    """Testar att _async_update_data bara hämtar site limits när EMS verifierats."""
    # Modern EMS men ej verifierad ännu -> ska INTE anropa async_get_site_limits
    mock_sonnen_api.async_get_software_version.return_value = "1.35.14"
    mock_sonnen_api.async_get_status.return_value = {"USOC": 65}
    mock_sonnen_api.async_get_site_limits.return_value = {"p_gcp_max_import_limit": 4500}
    mock_sonnen_api.site_limits_verified = False

    data = await sonnen_battery._async_update_data()
    assert data["USOC"] == 65
    assert "site_limits" not in data
    mock_sonnen_api.async_get_site_limits.assert_not_called()

    # Verifierad modern EMS -> hämtar site limits
    mock_sonnen_api.site_limits_verified = True
    data = await sonnen_battery._async_update_data()
    assert data["USOC"] == 65
    assert data["site_limits"] == {"p_gcp_max_import_limit": 4500}
    mock_sonnen_api.async_get_site_limits.assert_called_once()

    # Legacy mode
    mock_sonnen_api.async_get_site_limits.reset_mock()
    mock_sonnen_api.async_get_software_version.return_value = "1.30.0"
    mock_sonnen_api.async_get_status.return_value = {"USOC": 65}
    sonnen_battery._software_version = None
    sonnen_battery._is_modern_ems = False
    data = await sonnen_battery._async_update_data()
    assert "site_limits" not in data
    mock_sonnen_api.async_get_site_limits.assert_not_called()


def test_sonnen_passive_mode_polling_interval(sonnen_battery):
    """Testar att polling-intervallet glesas ut i PASSIVE mode (30s) och återgår i ACTIVE (10s)."""
    from datetime import timedelta

    assert sonnen_battery.coordinator.update_interval == timedelta(seconds=10)
    sonnen_battery.set_passive_mode(True)
    assert sonnen_battery.coordinator.update_interval == timedelta(seconds=30)
    sonnen_battery.set_passive_mode(False)
    assert sonnen_battery.coordinator.update_interval == timedelta(seconds=10)


@pytest.mark.asyncio
async def test_sonnen_api_configurations_cache():
    """Testar att /api/v2/configurations cachas i 60s och invalideras vid driftlägesbyte."""
    mock_session = MagicMock()
    mock_response = AsyncMock()
    mock_response.status = 200
    mock_response.raise_for_status = MagicMock()
    mock_response.text = AsyncMock(return_value="OK")
    mock_session.get.return_value.__aenter__.return_value = mock_response
    mock_session.put.return_value.__aenter__.return_value = mock_response

    api = SonnenAPI("192.168.1.50", 80, "tok", mock_session)

    # Poll 1: hämtar både /status och /configurations
    mock_response.json.side_effect = [{"USOC": 50}, {"EM_USOC": 10, "EM_OperatingMode": "2"}]
    s1 = await api.async_get_status()
    assert s1 == {"USOC": 50, "EM_USOC": 10, "EM_OperatingMode": "2"}
    assert mock_session.get.call_count == 2

    # Poll 2 inom TTL: hämtar BARA /status, men återanvänder cachad config
    mock_response.json.side_effect = [{"USOC": 52}]
    s2 = await api.async_get_status()
    assert s2 == {"USOC": 52, "EM_USOC": 10, "EM_OperatingMode": "2"}
    assert mock_session.get.call_count == 3

    # Driftlägesbyte invaliderar cache -> nästa poll hämtar /configurations igen
    assert await api.async_set_operating_mode(1) is True
    mock_response.json.side_effect = [{"USOC": 53}, {"EM_USOC": 10, "EM_OperatingMode": "1"}]
    s3 = await api.async_get_status()
    assert s3["EM_OperatingMode"] == "1"
    assert mock_session.get.call_count == 5


@pytest.mark.asyncio
async def test_sonnen_apply_action_modern_ems(sonnen_battery, mock_sonnen_api):
    """Testar att modern EMS körs med PUT site/limits och förblir i Mode 2."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    limits = {
        "duration": "PT90S",
        "p_gcp_max_import_limit": 4500,
        "p_gcp_max_export_limit": 0,
        "p_bess_inv_max_export_limit": 5000,
        "p_bess_inv_max_import_limit": 3300,
    }

    result = await sonnen_battery.apply_action("HOLD", sonnen_site_limits=limits)
    assert result is True

    # Ska säkerställa Self-consumption (Mode 2)
    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(2)
    # HOLD ska alltid frysa batteriet: export och import sätts till 0 oavsett inkommande värden
    expected_limits = {
        "duration": "PT600S",
        "p_gcp_max_import_limit": 4500,
        "p_gcp_max_export_limit": 0,
        "p_bess_inv_max_export_limit": 0,
        "p_bess_inv_max_import_limit": 0,
    }
    mock_sonnen_api.async_set_site_limits.assert_called_once_with(expected_limits)
    # Inga manuella setpoint-kommandon
    mock_sonnen_api.async_charge.assert_not_called()
    mock_sonnen_api.async_discharge.assert_not_called()


@pytest.mark.asyncio
async def test_sonnen_apply_action_modern_ems_failure_fallback(sonnen_battery, mock_sonnen_api):
    """Testar att fel vid sättande av site limits faller tillbaka på legacy-styrning."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True
    mock_sonnen_api.async_set_site_limits.return_value = False

    limits = {"p_bess_inv_max_export_limit": 0}
    await sonnen_battery.apply_action("HOLD", sonnen_site_limits=limits)

    # Både mode 2 (först) och mode 1 (vid fallback) har anropats
    assert mock_sonnen_api.async_set_operating_mode.call_count == 2
    mock_sonnen_api.async_set_operating_mode.assert_called_with(1)
    mock_sonnen_api.async_charge.assert_called_with(0)
    mock_sonnen_api.async_discharge.assert_called_with(0)


@pytest.mark.asyncio
async def test_sonnen_apply_action_modern_ems_charge_and_discharge(sonnen_battery, mock_sonnen_api):
    """Testar att CHARGE och DISCHARGE alltid körs via manuellt läge (Mode 1) för aktivt nätutbyte."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    limits = {"p_gcp_max_import_limit": 4500, "p_bess_inv_max_import_limit": 3300}

    # CHARGE ska aktivera Mode 1 och skicka laddning (ej Mode 2 / site limits)
    await sonnen_battery.apply_action("CHARGE", target_kw=3.0, sonnen_site_limits=limits)
    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(1)
    mock_sonnen_api.async_charge.assert_called_once_with(3000)
    mock_sonnen_api.async_set_site_limits.assert_not_called()

    mock_sonnen_api.reset_mock()

    # DISCHARGE ska aktivera Mode 1 och skicka urladdning (ej Mode 2 / site limits)
    await sonnen_battery.apply_action("DISCHARGE", target_kw=2.5, sonnen_site_limits=limits)
    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(1)
    mock_sonnen_api.async_discharge.assert_called_once_with(2500)
    mock_sonnen_api.async_set_site_limits.assert_not_called()


@pytest.mark.asyncio
async def test_sonnen_apply_action_reuses_last_site_limits_on_hold(sonnen_battery, mock_sonnen_api):
    """Testar att apply_action("HOLD") utan limits återanvänder senast sparade limits från molnet."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    limits = {"p_bess_inv_max_export_limit": 0}
    await sonnen_battery.apply_action("HOLD", sonnen_site_limits=limits)
    mock_sonnen_api.reset_mock()

    # PeakGuard eller lokal automation anropar HOLD utan limits
    await sonnen_battery.apply_action("HOLD")
    # Ska fortfarande använda Mode 2 och de cachade gränserna
    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(2)
    mock_sonnen_api.async_set_site_limits.assert_called_once()



@pytest.mark.asyncio
async def test_coordinator_sonnen_payload_and_site_limits():
    """Testar att coordinator skickar inverter_software_version och vidarebefordrar site_limits."""
    hass = MagicMock()
    config = {
        "api_key": "test_key",
        "api_url": "https://battery-optimizer.example.com",
        "battery_type": "sonnen",
    }

    mock_battery = MagicMock()
    mock_battery.software_version = "1.35.14"
    mock_battery.is_modern_ems = True
    mock_battery.supports_bess_export_limit = True
    mock_battery.get_current_soc = AsyncMock(return_value=75.0)
    mock_battery.get_min_soc = AsyncMock(return_value=None)
    mock_battery.get_virtual_load = AsyncMock(return_value=None)
    mock_battery.get_calculated_consumption = AsyncMock(return_value=None)
    mock_battery.get_battery_power = AsyncMock(return_value=None)
    mock_battery.get_grid_power = AsyncMock(return_value=None)
    mock_battery.get_house_consumption = AsyncMock(return_value=None)
    mock_battery.get_status_text = AsyncMock(return_value=None)
    mock_battery.get_solar_power = AsyncMock(return_value=None)
    mock_battery.is_offgrid = AsyncMock(return_value=False)
    mock_battery.apply_action = AsyncMock()

    patch_factory = "custom_components.battery_optimizer_light_plus.coordinator.create_battery_api"
    patch_session = "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession"
    with patch(patch_factory, return_value=mock_battery), patch(patch_session) as mock_get_session:
        coordinator = BatteryOptimizerLightCoordinator(hass, config, version="1.0.0")
        mock_session = MagicMock()
        mock_get_session.return_value = mock_session

        mock_post = mock_session.post.return_value.__aenter__.return_value
        mock_post.status = 200
        mock_post.json = AsyncMock(return_value={
            "action": "HOLD",
            "target_power_kw": 0.0,
            "site_limits": {
                "p_bess_inv_max_export_limit": 0,
                "p_gcp_max_import_limit": 4500,
            },
            "sonnen_site_limits": {
                "p_bess_inv_max_export_limit": 0,
                "p_gcp_max_import_limit": 4500,
            }
        })

        mock_get = mock_session.get.return_value.__aenter__.return_value
        mock_get.status = 200
        mock_get.json = AsyncMock(return_value={"history": []})

        await coordinator._async_update_data()

        # Verifiera att inverter_software_version skickades med
        _, kwargs = mock_session.post.call_args
        payload = kwargs["json"]
        assert payload["inverter_brand"] == "sonnen"
        assert payload["inverter_software_version"] == "1.35.14"
        assert payload["supports_bess_export_limit"] is True
        assert "site_limits_supported" not in payload
        assert "is_modern_ems" not in payload

        # Verifiera att site_limits och sonnen_site_limits vidarebefordrades till apply_action
        mock_battery.apply_action.assert_called_once_with(
            "HOLD",
            0.0,
            site_limits={
                "p_bess_inv_max_export_limit": 0,
                "p_gcp_max_import_limit": 4500,
            },
            sonnen_site_limits={
                "p_bess_inv_max_export_limit": 0,
                "p_gcp_max_import_limit": 4500,
            },
        )


@pytest.mark.asyncio
async def test_sonnen_apply_action_clears_export_limit_on_idle(sonnen_battery, mock_sonnen_api):
    """Testar Edge Case A: apply_action("IDLE") utan limits rensar p_bess_inv_max_export_limit."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    # 1. Molnet skickar HOLD med exportspärr och GCP importgräns
    initial_limits = {
        "p_bess_inv_max_export_limit": 0,
        "p_bess_inv_max_import_limit": 0,
        "p_gcp_max_import_limit": 4500,
    }
    await sonnen_battery.apply_action("HOLD", sonnen_site_limits=initial_limits)
    mock_sonnen_api.async_set_site_limits.assert_called_with({
        "p_bess_inv_max_export_limit": 0,
        "p_bess_inv_max_import_limit": 0,
        "p_gcp_max_import_limit": 4500,
        "duration": "PT600S",
    })
    mock_sonnen_api.reset_mock()

    # 2. Lokalt anrop till IDLE utan limits (t.ex. CheckWatt släpper eller PeakGuard återställer)
    await sonnen_battery.apply_action("IDLE")
    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(2)
    mock_sonnen_api.async_set_site_limits.assert_called_once()
    sent_limits = mock_sonnen_api.async_set_site_limits.call_args[0][0]

    # Export- och importspärren ska vara borttagna så batteriet kan ladda/ladda ur normalt
    assert "p_bess_inv_max_export_limit" not in sent_limits
    assert "p_bess_inv_max_import_limit" not in sent_limits
    # GCP-begränsningen ska finnas kvar
    assert sent_limits.get("p_gcp_max_import_limit") == 4500
    assert sent_limits.get("duration") == "PT600S"


@pytest.mark.asyncio
async def test_sonnen_apply_action_idle_without_remaining_limits(sonnen_battery, mock_sonnen_api):
    """Testar att IDLE utan kvarvarande site limits sätter Mode 2 och INTE anropar PutSiteLimits med tom payload."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    # 1. Molnet skickar HOLD med enbart spärrar (inga GCP-limits)
    initial_limits = {"p_bess_inv_max_export_limit": 0, "p_bess_inv_max_import_limit": 0}
    await sonnen_battery.apply_action("HOLD", sonnen_site_limits=initial_limits)
    mock_sonnen_api.async_set_site_limits.assert_called_with({
        "p_bess_inv_max_export_limit": 0,
        "p_bess_inv_max_import_limit": 0,
        "duration": "PT600S",
    })
    mock_sonnen_api.reset_mock()

    # 2. Molnet skickar IDLE (exportspärren tas bort och inga andra gränser finns kvar)
    await sonnen_battery.apply_action("IDLE")
    # Ska sätta Mode 2 (Self-consumption)
    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(2)
    # Får ABSOLUT INTE anropa async_set_site_limits med tom payload (det gav 400 Bad Request från Sonnen)
    mock_sonnen_api.async_set_site_limits.assert_not_called()
    assert sonnen_battery._last_site_limits is None


def _create_mock_battery(is_modern_ems: bool = True):
    mock = MagicMock()
    mock.is_modern_ems = is_modern_ems
    mock.software_version = "1.35.14" if is_modern_ems else "1.34.0"
    mock.get_current_soc = AsyncMock(return_value=50.0)
    mock.get_min_soc = AsyncMock(return_value=None)
    mock.get_virtual_load = AsyncMock(return_value=None)
    mock.get_calculated_consumption = AsyncMock(return_value=None)
    mock.get_battery_power = AsyncMock(return_value=None)
    mock.get_grid_power = AsyncMock(return_value=None)
    mock.get_house_consumption = AsyncMock(return_value=None)
    mock.get_status_text = AsyncMock(return_value=None)
    mock.get_solar_power = AsyncMock(return_value=None)
    mock.is_offgrid = AsyncMock(return_value=False)
    mock.apply_action = AsyncMock()
    return mock


@pytest.mark.asyncio
async def test_peak_guard_modern_ems_hold_not_broken_by_solar_export():
    """Regression: PeakGuard får inte bryta molnets HOLD vid stor solexport (modern EMS)."""
    hass = MagicMock()
    config = {
        "api_key": "test_key",
        "api_url": "https://battery-optimizer.example.com",
        "battery_type": "sonnen",
        "virtual_load_sensor": "sensor.husets_netto_last_virtuell",
        "peak_limit_sensor": "sensor.optimizer_light_peak_limit",
        "soc_sensor": "sensor.soc",
    }
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": False,
        "peakguard_status": "Off",
    }

    mock_battery = _create_mock_battery(is_modern_ems=True)

    guard = PeakGuard(hass, config, coordinator, mock_battery)

    # Sensorer indikerar stor solexport (-500W)
    limit_state = MagicMock(state="5.0")
    load_state = MagicMock(state="-500")
    soc_state = MagicMock(state="50")

    def get_state(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        return None

    hass.states.get.side_effect = get_state

    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")

    # Molnets HOLD ska ligga kvar, batteriet ska inte tvingas till IDLE
    assert coordinator.data["action"] == "HOLD"
    mock_battery.apply_action.assert_not_called()


@pytest.mark.asyncio
async def test_peak_guard_modern_ems_hold_violation_ignores_solar_charging():
    """Testar Edge Case C: PeakGuard under HOLD larmar inte vid sol-laddning (-2000W)
    för modern EMS men vid urladdning (+500W).
    """
    hass = MagicMock()
    config = {
        "api_key": "test_key",
        "api_url": "https://battery-optimizer.example.com",
        "battery_type": "sonnen",
        "virtual_load_sensor": "sensor.husets_netto_last_virtuell",
        "peak_limit_sensor": "sensor.optimizer_light_peak_limit",
        "soc_sensor": "sensor.soc",
        "battery_power_sensor": "sensor.battery_power",
    }
    coordinator = MagicMock()
    coordinator.data = {
        "action": "HOLD",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
    }

    mock_battery = _create_mock_battery(is_modern_ems=True)

    guard = PeakGuard(hass, config, coordinator, mock_battery)

    limit_state = MagicMock(state="5.0")
    load_state = MagicMock(state="2000")
    soc_state = MagicMock(state="50")
    # Solen laddar batteriet med 2000W (negativ effekt)
    bat_charging_state = MagicMock(state="-2000")

    def get_state(entity_id):
        if entity_id == "sensor.optimizer_light_peak_limit":
            return limit_state
        if entity_id == "sensor.husets_netto_last_virtuell":
            return load_state
        if entity_id == "sensor.soc":
            return soc_state
        if entity_id == "sensor.battery_power":
            return bat_charging_state
        return None

    hass.states.get.side_effect = get_state

    # 1. Kör uppdatering när batteriet sol-laddas (-2000 W) under HOLD
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    # Ska INTE trigga HOLD-överskridelse eller skicka kommando
    mock_battery.apply_action.assert_not_called()
    assert guard._hold_command_sent is False

    # 2. Nu ändras batterieffekten till +500W (aktiv urladdning till huset) under HOLD
    bat_discharging_state = MagicMock(state="500")

    def get_state_discharging(entity_id):
        if entity_id == "sensor.battery_power":
            return bat_discharging_state
        return get_state(entity_id)

    hass.states.get.side_effect = get_state_discharging

    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    # Urladdning under HOLD är en överträdelse, ska skicka HOLD-kommando
    mock_battery.apply_action.assert_called_once_with("HOLD")
    assert guard._hold_command_sent is True


@pytest.mark.asyncio
async def test_sonnen_eco8_em1_full_lifecycle_fallback():
    """Testar komplett livscykel för eco 8.0 (EM1 med firmware 1.40.5).
    Visar att när site limits avvisas med 'EM2' faller integrationen tillbaka
    sömlöst på legacy-styrning och stannar kvar i det läget för alla kommandon.
    """
    hass = MagicMock()
    mock_session = MagicMock()

    # Firmware 1.40.5
    resp_sw = MagicMock(status=200)
    resp_sw.json = AsyncMock(return_value={"DE_Software": "1.40.5"})

    # Site limits avvisas med EM2
    resp_em2 = MagicMock(status=400)
    resp_em2.text = AsyncMock(return_value='{"error":"Site limits can only be set in EM2"}')

    # Mode-växlingar och setpoints lyckas alltid
    resp_ok = MagicMock(status=200)
    resp_ok.text = AsyncMock(return_value='{"EM_OperatingMode":"2"}')
    resp_setpoint = MagicMock(status=201)
    resp_setpoint.text = AsyncMock(return_value='true')

    api = SonnenAPI("192.168.107.196", 80, "test-token", mock_session)
    battery = SonnenBattery(hass, api, "sensor.soc")

    # 1. Start och firmware-detektering
    mock_session.get.return_value.__aenter__.return_value = resp_sw
    await battery.async_init_version()
    assert battery.software_version == "1.40.5"
    assert battery.is_modern_ems is True

    # 2. Första HOLD-kommandot med site limits
    # api.async_set_site_limits kommer att få 400 EM2, prova sätta Mode 2, och få 400 EM2 igen.
    # Därefter faller sonnen.py tillbaka till Mode 1 + setpoints (charge=0, discharge=0).
    def mock_put_router(url, *args, **kwargs):
        mock_cm = MagicMock()
        if "site/limits" in url:
            mock_cm.__aenter__ = AsyncMock(return_value=resp_em2)
        else:
            mock_cm.__aenter__ = AsyncMock(return_value=resp_ok)
        mock_cm.__aexit__ = AsyncMock()
        return mock_cm

    mock_session.put.side_effect = mock_put_router
    mock_session.post.return_value.__aenter__.return_value = resp_setpoint

    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_hold = await battery.apply_action("HOLD", sonnen_site_limits={"p_bess_inv_max_export_limit": 0})
    assert res_hold is True
    # Verifiera att fallback avaktiverade EMS och att is_modern_ems nu är False
    assert api.site_limits_supported is False
    assert battery.is_modern_ems is False

    # 3. Nästa IDLE-kommando ska gå direkt till Mode 2 UTAN anrop till site/limits
    mock_session.put.reset_mock()
    mock_session.put.side_effect = None
    mock_session.put.return_value.__aenter__.return_value = resp_ok
    res_idle = await battery.apply_action("IDLE")
    assert res_idle is True
    # Endast PUT configurations ska ha anropats, INGET till site/limits
    assert mock_session.put.call_count == 1
    assert "configurations" in mock_session.put.call_args[0][0]

    # 4. Nästa HOLD-kommando ska gå direkt till Mode 1 + setpoint 0 UTAN anrop till site/limits
    mock_session.put.reset_mock()
    mock_session.post.reset_mock()
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_hold2 = await battery.apply_action("HOLD")
    assert res_hold2 is True
    assert mock_session.put.call_count == 1
    assert "configurations" in mock_session.put.call_args[0][0]
    assert mock_session.post.call_count == 2  # charge 0 och discharge 0

    # 5. CHARGE och DISCHARGE körs som vanligt via manuellt läge (Mode 1)
    mock_session.put.reset_mock()
    mock_session.post.reset_mock()
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_charge = await battery.apply_action("CHARGE", target_kw=3.0)
    assert res_charge is True
    assert "setpoint/charge/3000" in mock_session.post.call_args[0][0]

    mock_session.put.reset_mock()
    mock_session.post.reset_mock()
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_discharge = await battery.apply_action("DISCHARGE", target_kw=2.0)
    assert res_discharge is True
    assert "setpoint/discharge/2000" in mock_session.post.call_args[0][0]


@pytest.mark.asyncio
async def test_sonnen_em2_full_lifecycle_success():
    """Testar komplett livscykel för ett system med äkta EM2-stöd.
    Visar att site limits används för HOLD och IDLE medan batteriet förblir i Mode 2,
    och att CHARGE/DISCHARGE körs via aktiva setpoints.
    """
    hass = MagicMock()
    mock_session = MagicMock()

    resp_sw = MagicMock(status=200)
    resp_sw.json = AsyncMock(return_value={"DE_Software": "1.40.5"})

    resp_limits_ok = MagicMock(status=200)
    resp_limits_ok.text = AsyncMock(return_value='{}')

    resp_ok = MagicMock(status=200)
    resp_ok.text = AsyncMock(return_value='{"EM_OperatingMode":"2"}')
    resp_setpoint = MagicMock(status=201)
    resp_setpoint.text = AsyncMock(return_value='true')

    api = SonnenAPI("192.168.1.100", 80, "test-token", mock_session)
    battery = SonnenBattery(hass, api, "sensor.soc")

    # 1. Firmware initiering
    mock_session.get.return_value.__aenter__.return_value = resp_sw
    await battery.async_init_version()
    assert battery.is_modern_ems is True

    # 2. HOLD med site limits (sätter Mode 2 och anropar PUT site/limits)
    mock_session.put.return_value.__aenter__.return_value = resp_limits_ok
    limits = {"p_gcp_max_import_limit": 4500, "duration": "PT600S"}
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_hold = await battery.apply_action("HOLD", sonnen_site_limits=limits)
    assert res_hold is True
    assert api.site_limits_supported is True
    assert battery.is_modern_ems is True
    # Verifiera att PUT anropades med site/limits och export_limit: 0
    put_urls = [call[0][0] for call in mock_session.put.call_args_list]
    assert any("site/limits" in u for u in put_urls)

    # 3. IDLE med site limits
    mock_session.put.reset_mock()
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_idle = await battery.apply_action("IDLE", sonnen_site_limits={"p_gcp_max_import_limit": 4500})
    assert res_idle is True
    put_urls = [call[0][0] for call in mock_session.put.call_args_list]
    assert any("site/limits" in u for u in put_urls)

    # 4. CHARGE växlar till Mode 1 och skickar setpoint
    mock_session.put.reset_mock()
    mock_session.post.return_value.__aenter__.return_value = resp_setpoint
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_charge = await battery.apply_action("CHARGE", target_kw=2.5)
    assert res_charge is True
    assert "setpoint/charge/2500" in mock_session.post.call_args[0][0]





@pytest.mark.asyncio
async def test_sonnen_apply_action_smart_sol_export(sonnen_battery, mock_sonnen_api):
    """Testar Smart Sol-Export: HOLD med p_bess_inv_max_export_limit=None tillåter husstöd."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    limits = {
        "duration": "PT600S",
        "p_gcp_max_import_limit": 4500,
        "p_gcp_max_export_limit": None,
        "p_bess_inv_max_export_limit": None,  # Husstöd tillåts!
        "p_bess_inv_max_import_limit": 0,     # Laddning från solel spärras
    }

    result = await sonnen_battery.apply_action("HOLD", site_limits=limits)
    assert result is True

    # Ska säkerställa Self-consumption (Mode 2)
    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(2)

    # Exportspärr ska vara borttagen (popped), importspärr ska vara 0 W
    mock_sonnen_api.async_set_site_limits.assert_called_once()
    sent_limits = mock_sonnen_api.async_set_site_limits.call_args[0][0]
    assert "p_bess_inv_max_export_limit" not in sent_limits
    assert sent_limits.get("p_bess_inv_max_import_limit") == 0
    assert sent_limits.get("p_gcp_max_import_limit") == 4500


@pytest.mark.asyncio
async def test_sonnen_apply_action_skyddad_solladdning(sonnen_battery, mock_sonnen_api):
    """Testar Skyddad Solladdning: IDLE med p_bess_inv_max_export_limit=0 sparar batteriet till kvällen."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    limits = {
        "duration": "PT600S",
        "p_gcp_max_import_limit": 4500,
        "p_gcp_max_export_limit": None,
        "p_bess_inv_max_export_limit": 0,     # Urladdning till huset spärras!
        "p_bess_inv_max_import_limit": None,  # Solladdning tillåts
    }

    result = await sonnen_battery.apply_action("IDLE", site_limits=limits)
    assert result is True

    mock_sonnen_api.async_set_operating_mode.assert_called_once_with(2)

    mock_sonnen_api.async_set_site_limits.assert_called_once()
    sent_limits = mock_sonnen_api.async_set_site_limits.call_args[0][0]
    assert sent_limits.get("p_bess_inv_max_export_limit") == 0
    assert "p_bess_inv_max_import_limit" not in sent_limits
    assert sent_limits.get("p_gcp_max_import_limit") == 4500


@pytest.mark.asyncio
async def test_sonnen_apply_action_generic_site_limits_param(sonnen_battery, mock_sonnen_api):
    """Testar att det nya generiska parameternamnet site_limits fungerar identiskt med sonnen_site_limits."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    limits = {
        "duration": "PT600S",
        "p_bess_inv_max_export_limit": 0,
        "p_bess_inv_max_import_limit": 0,
    }

    result = await sonnen_battery.apply_action("HOLD", site_limits=limits)
    assert result is True

    mock_sonnen_api.async_set_site_limits.assert_called_once_with({
        "duration": "PT600S",
        "p_bess_inv_max_export_limit": 0,
        "p_bess_inv_max_import_limit": 0,
    })


@pytest.mark.asyncio
async def test_sonnen_old_bms_disables_modern_ems_without_em2_and_on_initial_idle():
    """Om batteriet har DE_Software >= 1.35.14 men gammal BMS som avvisar PUT /api/v2/site/limits
    med HTTP 400 utan 'EM2' (även vid första Normal IDLE där gränserna är None) ska
    site_limits_supported och is_modern_ems direkt sättas till False."""
    hass = MagicMock()
    mock_session = MagicMock()

    resp_sw = MagicMock(status=200)
    resp_sw.json = AsyncMock(return_value={"DE_Software": "1.40.5"})

    # Gammal BMS svarar 400 Bad Request utan strängen "EM2"
    resp_bms_400 = MagicMock(status=400)
    resp_bms_400.text = AsyncMock(return_value='{"error":"BMS does not support power limits"}')

    resp_ok = MagicMock(status=200)
    resp_ok.text = AsyncMock(return_value='{"EM_OperatingMode":"2"}')

    api = SonnenAPI("192.168.1.55", 80, "test-token", mock_session)
    battery = SonnenBattery(hass, api, "sensor.soc")

    mock_session.get.return_value.__aenter__.return_value = resp_sw
    await battery.async_init_version()
    assert battery.is_modern_ems is True

    def mock_put_router(url, *args, **kwargs):
        mock_cm = MagicMock()
        if "site/limits" in url:
            mock_cm.__aenter__ = AsyncMock(return_value=resp_bms_400)
        else:
            mock_cm.__aenter__ = AsyncMock(return_value=resp_ok)
        mock_cm.__aexit__ = AsyncMock()
        return mock_cm

    mock_session.put.side_effect = mock_put_router

    # Molnet skickar första Normal IDLE (alla site_limits är None) -> probar PT1S och upptäcker gammal BMS direkt
    res = await battery.apply_action(
        "IDLE",
        site_limits={"p_bess_inv_max_import_limit": None, "p_bess_inv_max_export_limit": None},
    )
    assert res is True
    assert api.site_limits_supported is False
    assert battery.is_modern_ems is False
    site_limit_calls = [
        call for call in mock_session.put.call_args_list if "site/limits" in call[0][0]
    ]
    assert len(site_limit_calls) == 1
    assert site_limit_calls[0][1]["json"] == {
        "p_gcp_max_import_limit": 50000,
        "p_bess_inv_max_export_limit": 50000,
        "duration": "PT1S",
    }
    assert battery.supports_bess_export_limit is False


@pytest.mark.asyncio
async def test_sonnen_supports_bess_export_limit_fail_closed_and_idle_numeric_export_limit():
    """ADR-043: supports_bess_export_limit ska vara fail-closed (False före probe, True efter lyckad probe),
    och IDLE med numeriskt p_bess_inv_max_export_limit (t.ex. 1700 W vid EV-laddning) ska skicka PUT site/limits."""
    hass = MagicMock()
    mock_session = MagicMock()

    resp_sw = MagicMock(status=200)
    resp_sw.json = AsyncMock(return_value={"DE_Software": "1.35.14"})

    resp_ok = MagicMock(status=200)
    resp_ok.text = AsyncMock(return_value="{}")

    api = SonnenAPI("192.168.1.56", 80, "test-token", mock_session)
    battery = SonnenBattery(hass, api, "sensor.soc")

    # 1. Efter firmware-detektering (före probe) ska supports_bess_export_limit vara False (fail-closed)
    mock_session.get.return_value.__aenter__.return_value = resp_sw
    await battery.async_init_version()
    assert battery.is_modern_ems is True
    assert battery.supports_bess_export_limit is False

    # 2. Första IDLE (även med site_limits=None) kör 1s-proben -> lyckas -> supports_bess_export_limit blir True
    mock_session.put.return_value.__aenter__.return_value = resp_ok
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_probe = await battery.apply_action("IDLE")
    assert res_probe is True
    assert battery.supports_bess_export_limit is True

    # 3. IDLE under elbilsladdning med numeriskt p_bess_inv_max_export_limit=1700 och import=None
    mock_session.put.reset_mock()
    with patch("asyncio.sleep", new_callable=AsyncMock):
        res_ev_idle = await battery.apply_action(
            "IDLE",
            sonnen_site_limits={
                "p_bess_inv_max_export_limit": 1700,
                "p_bess_inv_max_import_limit": None,
            },
        )
    assert res_ev_idle is True
    site_limit_calls = [
        call for call in mock_session.put.call_args_list if "site/limits" in call[0][0]
    ]
    assert len(site_limit_calls) == 1
    assert site_limit_calls[0][1]["json"] == {
        "p_bess_inv_max_export_limit": 1700,
        "duration": "PT600S",
    }


@pytest.mark.asyncio
async def test_sonnen_api_transient_errors_do_not_disable_site_limits():
    """5xx/429/401 är tillfälliga fel och får inte stänga av Site Limits permanent. 404 ska däremot göra det."""
    mock_session = MagicMock()
    api = SonnenAPI("192.168.1.57", 80, "token", mock_session)

    for status in (500, 503, 429, 401):
        resp = MagicMock(status=status)
        resp.text = AsyncMock(return_value="Service Unavailable")
        mock_session.put.return_value.__aenter__.return_value = resp
        assert await api.async_set_site_limits({"p_gcp_max_import_limit": 4500}) is False
        assert api.site_limits_supported is True, f"Status {status} får inte stänga av Site Limits"

    resp_404 = MagicMock(status=404)
    resp_404.text = AsyncMock(return_value="Not Found")
    mock_session.put.return_value.__aenter__.return_value = resp_404
    assert await api.async_set_site_limits({"p_gcp_max_import_limit": 4500}) is False
    assert api.site_limits_supported is False


@pytest.mark.asyncio
async def test_sonnen_probe_retries_after_transient_error():
    """Om 1s-proben får ett tillfälligt fel (503) ska nästa IDLE proba igen och kunna verifiera BMS."""
    hass = MagicMock()
    mock_session = MagicMock()

    resp_sw = MagicMock(status=200)
    resp_sw.json = AsyncMock(return_value={"DE_Software": "1.35.14"})
    resp_ok = MagicMock(status=200)
    resp_ok.text = AsyncMock(return_value="{}")
    resp_503 = MagicMock(status=503)
    resp_503.text = AsyncMock(return_value="Service Unavailable")

    api = SonnenAPI("192.168.1.58", 80, "token", mock_session)
    battery = SonnenBattery(hass, api, "sensor.soc")
    mock_session.get.return_value.__aenter__.return_value = resp_sw
    await battery.async_init_version()

    limits_responses = iter([resp_503, resp_ok])

    def mock_put_router(url, *args, **kwargs):
        mock_cm = MagicMock()
        mock_cm.__aenter__ = AsyncMock(
            return_value=next(limits_responses) if "site/limits" in url else resp_ok
        )
        mock_cm.__aexit__ = AsyncMock()
        return mock_cm

    mock_session.put.side_effect = mock_put_router

    # 1. Första probe får 503 -> fortfarande modern EMS, ej verifierad, ny probe tillåten
    await battery.apply_action("IDLE")
    assert battery.is_modern_ems is True
    assert battery.supports_bess_export_limit is False
    assert battery._site_limits_probed is False

    # 2. Nästa IDLE probar igen och lyckas
    await battery.apply_action("IDLE")
    assert battery.supports_bess_export_limit is True


@pytest.mark.asyncio
async def test_sonnen_local_idle_keeps_dynamic_ev_export_limit(sonnen_battery, mock_sonnen_api):
    """Lokal IDLE från PeakGuard (utan limits) får inte ta bort en dynamisk urladdningsgräns (1700 W)
    som molnet satt under EV-laddning, men ska fortsatt släppa 0 W-spärrar från HOLD."""
    sonnen_battery._software_version = "1.35.14"
    sonnen_battery._is_modern_ems = True

    await sonnen_battery.apply_action(
        "IDLE",
        site_limits={"p_bess_inv_max_export_limit": 1700, "p_bess_inv_max_import_limit": None},
    )
    mock_sonnen_api.reset_mock()

    await sonnen_battery.apply_action("IDLE")
    mock_sonnen_api.async_set_site_limits.assert_called_once()
    sent = mock_sonnen_api.async_set_site_limits.call_args[0][0]
    assert sent.get("p_bess_inv_max_export_limit") == 1700


def _ev_peakguard_setup(supports_export_limit: bool):
    hass = MagicMock()
    config = {
        "api_key": "test_key",
        "api_url": "https://battery-optimizer.example.com",
        "battery_type": "sonnen",
        "virtual_load_sensor": "sensor.husets_netto_last_virtuell",
        "soc_sensor": "sensor.soc",
        "ev_charging_sensor": "binary_sensor.ev_charging",
    }
    coordinator = MagicMock()
    ev_limits = {"p_bess_inv_max_export_limit": 1700, "p_bess_inv_max_import_limit": None}
    # Backend skickar ENDAST den generiska nyckeln site_limits
    coordinator.data = {
        "action": "IDLE",
        "cloud_action": "IDLE",
        "is_active": True,
        "is_peak_shaving_active": True,
        "peakguard_status": "Active",
        "site_limits": ev_limits,
    }
    battery = _create_mock_battery(is_modern_ems=True)
    battery.supports_bess_export_limit = supports_export_limit

    guard = PeakGuard(hass, config, coordinator, battery)
    guard._report_peak = AsyncMock()
    guard._report_peak_clear = AsyncMock()

    states = {
        "sensor.optimizer_light_peak_limit": MagicMock(state="11.0"),
        "sensor.husets_netto_last_virtuell": MagicMock(state="9000"),
        "sensor.soc": MagicMock(state="60"),
        "binary_sensor.ev_charging": MagicMock(state="on"),
    }
    hass.states.get.side_effect = lambda e: states.get(e)
    return guard, battery, ev_limits


@pytest.mark.asyncio
async def test_peak_guard_ev_idle_uses_generic_site_limits_key():
    """PeakGuard ska läsa site_limits (inte bara sonnen_site_limits) och skicka IDLE med 1700 W-gränsen
    under EV-laddning när batteriet har verifierat stöd för BESS-exportgräns."""
    guard, battery, ev_limits = _ev_peakguard_setup(supports_export_limit=True)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    battery.apply_action.assert_called_once_with("IDLE", sonnen_site_limits=ev_limits)


@pytest.mark.asyncio
async def test_peak_guard_ev_idle_forces_hold_without_export_limit_support():
    """Fail-closed lokalt: om batteriet saknar verifierat stöd för BESS-exportgräns ska PeakGuard
    tvinga HOLD under EV-laddning även om molnet skickar IDLE med numerisk exportgräns."""
    guard, battery, _ = _ev_peakguard_setup(supports_export_limit=False)
    await guard.update("sensor.husets_netto_last_virtuell", "sensor.optimizer_light_peak_limit")
    assert battery.apply_action.call_count == 1
    assert battery.apply_action.call_args[0][0] == "HOLD"


# ---------------------------------------------------------------------------
# Tester för Sonnen cellbalansering: hours_since_full_charge (/api/v2/latestdata)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sonnen_api_get_seconds_since_full_charge_success():
    """Verifierar GET /api/v2/latestdata med Auth-Token och kort timeout."""
    mock_session = MagicMock()
    resp = MagicMock(status=200)
    resp.json = AsyncMock(return_value={"ic_status": {"secondssincefullcharge": 5400}})
    mock_session.get.return_value.__aenter__.return_value = resp

    api = SonnenAPI("192.168.1.50", 80, "my_secret_token", mock_session)
    seconds = await api.async_get_seconds_since_full_charge()

    assert seconds == 5400.0
    mock_session.get.assert_called_once()
    args, kwargs = mock_session.get.call_args
    assert args[0] == "http://192.168.1.50:80/api/v2/latestdata"
    assert kwargs["headers"]["Auth-Token"] == "my_secret_token"
    assert isinstance(kwargs["timeout"], aiohttp.ClientTimeout)
    assert kwargs["timeout"].total == 5


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw_payload",
    [
        {},
        {"ic_status": {}},
        {"ic_status": {"secondssincefullcharge": None}},
        {"ic_status": {"secondssincefullcharge": -10}},
        {"ic_status": {"secondssincefullcharge": float("nan")}},
        {"ic_status": {"secondssincefullcharge": float("inf")}},
        {"ic_status": {"secondssincefullcharge": float("-inf")}},
        {"ic_status": {"secondssincefullcharge": "unavailable"}},
        {"ic_status": {"secondssincefullcharge": True}},
        {"ic_status": {"secondssincefullcharge": False}},
        {"ic_status": "invalid"},
        None,
    ],
)
async def test_sonnen_api_get_seconds_since_full_charge_invalid_values_return_none(raw_payload):
    """Fail-safe: ogiltiga, negativa, icke-ändliga eller saknade värden ska ge None (aldrig 0.0)."""
    mock_session = MagicMock()
    resp = MagicMock(status=200)
    resp.json = AsyncMock(return_value=raw_payload)
    mock_session.get.return_value.__aenter__.return_value = resp

    api = SonnenAPI("192.168.1.50", 80, "token", mock_session)
    assert await api.async_get_seconds_since_full_charge() is None


@pytest.mark.asyncio
async def test_sonnen_api_get_seconds_since_full_charge_errors_return_none():
    """Fail-safe: HTTP-fel och nätverks-/timeout-fel ska returnera None och aldrig höja undantag."""
    mock_session = MagicMock()
    api = SonnenAPI("192.168.1.50", 80, "token", mock_session)

    # HTTP 500
    resp_err = MagicMock(status=500)
    mock_session.get.return_value.__aenter__.return_value = resp_err
    assert await api.async_get_seconds_since_full_charge() is None

    # Nätverksfel / Timeout
    mock_session.get.side_effect = TimeoutError("Connection timed out")
    assert await api.async_get_seconds_since_full_charge() is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "seconds,expected_hours",
    [
        (0, 0.0),
        (3600, 1.0),
        (5000, 1.39),
        (12600, 3.5),
        (604800, 168.0),
    ],
)
async def test_sonnen_battery_hours_since_full_charge_conversion(
    sonnen_battery, mock_sonnen_api, seconds, expected_hours
):
    """Verifierar omvandling sekunder -> timmar avrundat till 2 decimaler."""
    mock_sonnen_api.async_get_seconds_since_full_charge = AsyncMock(return_value=seconds)
    result = await sonnen_battery.get_hours_since_full_charge()
    assert result == expected_hours


@pytest.mark.asyncio
async def test_sonnen_battery_hours_since_full_charge_not_called_in_fast_loop(
    sonnen_battery, mock_sonnen_api
):
    """Verifierar att /api/v2/latestdata INTE anropas i den snabba lokala 10s-loopen."""
    sonnen_battery._software_version = "1.30.0"
    mock_sonnen_api.async_get_status = AsyncMock(return_value={"USOC": 50, "Consumption_W": 500})
    mock_sonnen_api.async_get_seconds_since_full_charge = AsyncMock(return_value=7200)

    await sonnen_battery._async_update_data()

    mock_sonnen_api.async_get_seconds_since_full_charge.assert_not_called()


def _make_signal_session_mock():
    """Hjälpfunktion som returnerar en mockad aiohttp-session för /signal + /ha_graph_data."""
    captured_payloads = []

    def mock_post(url, *args, **kwargs):
        if url.endswith("/signal"):
            captured_payloads.append(kwargs.get("json"))
        resp = MagicMock(status=200)
        resp.json = AsyncMock(return_value={"action": "IDLE", "target_power_kw": 0.0})
        resp.text = AsyncMock(return_value="")
        cm = MagicMock()
        cm.__aenter__ = AsyncMock(return_value=resp)
        cm.__aexit__ = AsyncMock(return_value=False)
        return cm

    def mock_get(url, *args, **kwargs):
        resp = MagicMock(status=200)
        resp.json = AsyncMock(return_value={"history": [], "ai_summary": "OK"})
        cm = MagicMock()
        cm.__aenter__ = AsyncMock(return_value=resp)
        cm.__aexit__ = AsyncMock(return_value=False)
        return cm

    session = MagicMock()
    session.post.side_effect = mock_post
    session.get.side_effect = mock_get
    return session, captured_payloads


@pytest.mark.asyncio
async def test_coordinator_signal_includes_hours_since_full_charge_for_sonnen():
    """Sonnen: hours_since_full_charge ska skickas med i /signal-payloaden."""
    hass = MagicMock()
    hass.states.get.return_value = None
    config = {
        "api_key": "test_key",
        "api_url": "https://api.example.com",
        "battery_type": BATTERY_TYPE_SONNEN,
        "host": "192.168.1.50",
        "port": 80,
        "api_token": "tok",
    }

    mock_sonnen_api = MagicMock()
    mock_sonnen_api.async_get_seconds_since_full_charge = AsyncMock(return_value=5000)
    sonnen_battery = SonnenBattery(hass, mock_sonnen_api)
    sonnen_battery.coordinator.data = {"USOC": 60, "Consumption_W": 1000}
    sonnen_battery.apply_action = AsyncMock()

    session, captured_payloads = _make_signal_session_mock()

    with (
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.create_battery_api",
            return_value=sonnen_battery,
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
            return_value=session,
        ),
    ):
        coordinator = BatteryOptimizerLightCoordinator(hass, config, version="1.0.0")
        await coordinator._async_update_data()

    assert len(captured_payloads) == 1
    assert captured_payloads[0]["hours_since_full_charge"] == 1.39


@pytest.mark.asyncio
async def test_coordinator_signal_omits_hours_since_full_charge_on_sonnen_error():
    """Fail-safe: vid fel från /api/v2/latestdata ska /signal lyckas utan hours_since_full_charge."""
    hass = MagicMock()
    hass.states.get.return_value = None
    config = {
        "api_key": "test_key",
        "api_url": "https://api.example.com",
        "battery_type": BATTERY_TYPE_SONNEN,
        "host": "192.168.1.50",
        "port": 80,
        "api_token": "tok",
    }

    mock_sonnen_api = MagicMock()
    mock_sonnen_api.async_get_seconds_since_full_charge = AsyncMock(side_effect=TimeoutError("timeout"))
    sonnen_battery = SonnenBattery(hass, mock_sonnen_api)
    sonnen_battery.coordinator.data = {"USOC": 60, "Consumption_W": 1000}
    sonnen_battery.apply_action = AsyncMock()

    session, captured_payloads = _make_signal_session_mock()

    with (
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.create_battery_api",
            return_value=sonnen_battery,
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
            return_value=session,
        ),
    ):
        coordinator = BatteryOptimizerLightCoordinator(hass, config, version="1.0.0")
        await coordinator._async_update_data()

    assert len(captured_payloads) == 1
    assert "hours_since_full_charge" not in captured_payloads[0]


@pytest.mark.asyncio
async def test_coordinator_signal_omits_hours_since_full_charge_for_non_sonnen():
    """Icke-Sonnen: hours_since_full_charge ska inte hämtas eller skickas i /signal-payloaden."""
    hass = MagicMock()
    hass.states.get.return_value = None
    config = {
        "api_key": "test_key",
        "api_url": "https://api.example.com",
        "battery_type": "huawei",
    }

    fake_battery = MagicMock()
    fake_battery.get_current_soc = AsyncMock(return_value=55.0)
    fake_battery.get_calculated_consumption = AsyncMock(return_value=1200.0)
    fake_battery.get_solar_power = AsyncMock(return_value=0.0)
    fake_battery.is_offgrid = AsyncMock(return_value=False)
    fake_battery.get_min_soc = AsyncMock(return_value=5.0)
    fake_battery.get_hours_since_full_charge = AsyncMock(return_value=10.0)
    fake_battery.apply_action = AsyncMock()
    fake_battery.software_version = None
    fake_battery.supports_bess_export_limit = False

    session, captured_payloads = _make_signal_session_mock()

    with (
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.create_battery_api",
            return_value=fake_battery,
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
            return_value=session,
        ),
    ):
        coordinator = BatteryOptimizerLightCoordinator(hass, config, version="1.0.0")
        await coordinator._async_update_data()

    fake_battery.get_hours_since_full_charge.assert_not_called()
    assert len(captured_payloads) == 1
    assert "hours_since_full_charge" not in captured_payloads[0]
    assert "hours_until_full_charge" not in captured_payloads[0]


@pytest.mark.asyncio
async def test_sonnen_api_get_full_charge_timers_single_request():
    """Verifierar att secondssincefullcharge och nextfullchargestarttime hämtas i ett enda anrop."""
    mock_session = MagicMock()
    resp = MagicMock(status=200)
    resp.json = AsyncMock(
        return_value={
            "ic_status": {
                "secondssincefullcharge": 5400,
                "nextfullchargestarttime": 2645698,
            }
        }
    )
    mock_session.get.return_value.__aenter__.return_value = resp

    api = SonnenAPI("192.168.1.50", 80, "my_token", mock_session)
    seconds_since, seconds_until = await api.async_get_full_charge_timers()

    assert seconds_since == 5400.0
    assert seconds_until == 2645698.0
    assert mock_session.get.call_count == 1
    args, kwargs = mock_session.get.call_args
    assert args[0] == "http://192.168.1.50:80/api/v2/latestdata"
    assert kwargs["headers"]["Auth-Token"] == "my_token"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "seconds_until,expected_hours",
    [
        (0, 0.0),
        (3600, 1.0),
        (2645698, 734.92),
        (35999964, 9999.99),
    ],
)
async def test_sonnen_battery_hours_until_full_charge_conversion(
    sonnen_battery, mock_sonnen_api, seconds_until, expected_hours
):
    """Verifierar omvandling nextfullchargestarttime (sekunder) -> hours_until_full_charge (timmar)."""
    mock_sonnen_api.async_get_full_charge_timers = AsyncMock(return_value=(7200.0, seconds_until))
    timers = await sonnen_battery.get_full_charge_timers()
    assert timers["hours_since_full_charge"] == 2.0
    assert timers["hours_until_full_charge"] == expected_hours


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_until",
    [
        None,
        -10,
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        False,
        "unavailable",
        36000000,      # exakt 10000.0 h -> ska avvisas (< 10000)
        1765000000,    # Unix epoch -> får aldrig tolkas som nedräkning
    ],
)
async def test_sonnen_battery_hours_until_full_charge_rejects_invalid_and_epoch(
    sonnen_battery, mock_sonnen_api, bad_until
):
    """Fail-safe: ogiltiga värden, >= 10000 h eller Unix-epoch ska ge None (aldrig 0.0)."""
    mock_sonnen_api.async_get_full_charge_timers = AsyncMock(return_value=(3600.0, bad_until))
    timers = await sonnen_battery.get_full_charge_timers()
    assert timers["hours_since_full_charge"] == 1.0
    assert timers["hours_until_full_charge"] is None


@pytest.mark.asyncio
async def test_coordinator_signal_includes_both_full_charge_timers_for_sonnen():
    """Sonnen: både hours_since_full_charge och hours_until_full_charge skickas i /signal via ett anrop."""
    hass = MagicMock()
    hass.states.get.return_value = None
    config = {
        "api_key": "test_key",
        "api_url": "https://api.example.com",
        "battery_type": BATTERY_TYPE_SONNEN,
        "host": "192.168.1.50",
        "port": 80,
        "api_token": "tok",
    }

    sonnen_http = MagicMock()
    latest_resp = MagicMock(status=200)
    latest_resp.json = AsyncMock(
        return_value={
            "ic_status": {
                "secondssincefullcharge": 5000,
                "nextfullchargestarttime": 2645698,
            }
        }
    )
    sonnen_http.get.return_value.__aenter__.return_value = latest_resp

    sonnen_api = SonnenAPI("192.168.1.50", 80, "tok", sonnen_http)
    sonnen_battery = SonnenBattery(hass, sonnen_api)
    sonnen_battery.coordinator.data = {"USOC": 60, "Consumption_W": 1000}
    sonnen_battery.apply_action = AsyncMock()

    session, captured_payloads = _make_signal_session_mock()

    with (
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.create_battery_api",
            return_value=sonnen_battery,
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
            return_value=session,
        ),
    ):
        coordinator = BatteryOptimizerLightCoordinator(hass, config, version="1.0.0")
        await coordinator._async_update_data()

    assert sonnen_http.get.call_count == 1
    assert len(captured_payloads) == 1
    assert captured_payloads[0]["hours_since_full_charge"] == 1.39
    assert captured_payloads[0]["hours_until_full_charge"] == 734.92


@pytest.mark.asyncio
async def test_coordinator_signal_omits_hours_until_full_charge_on_missing_or_epoch():
    """Fail-safe: saknat eller orimligt (>= 10000 h) nextfullchargestarttime utelämnas ur /signal."""
    hass = MagicMock()
    hass.states.get.return_value = None
    config = {
        "api_key": "test_key",
        "api_url": "https://api.example.com",
        "battery_type": BATTERY_TYPE_SONNEN,
        "host": "192.168.1.50",
        "port": 80,
        "api_token": "tok",
    }

    mock_sonnen_api = MagicMock()
    mock_sonnen_api.async_get_full_charge_timers = AsyncMock(return_value=(3600.0, 1765000000.0))
    sonnen_battery = SonnenBattery(hass, mock_sonnen_api)
    sonnen_battery.coordinator.data = {"USOC": 60, "Consumption_W": 1000}
    sonnen_battery.apply_action = AsyncMock()

    session, captured_payloads = _make_signal_session_mock()

    with (
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.create_battery_api",
            return_value=sonnen_battery,
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
            return_value=session,
        ),
    ):
        coordinator = BatteryOptimizerLightCoordinator(hass, config, version="1.0.0")
        await coordinator._async_update_data()

    assert len(captured_payloads) == 1
    assert captured_payloads[0]["hours_since_full_charge"] == 1.0
    assert "hours_until_full_charge" not in captured_payloads[0]


@pytest.mark.asyncio
async def test_coordinator_signal_omits_full_charge_timers_for_non_sonnen():
    """Icke-Sonnen: get_full_charge_timers anropas inte och hours_until_full_charge utelämnas."""
    hass = MagicMock()
    hass.states.get.return_value = None
    config = {
        "api_key": "test_key",
        "api_url": "https://api.example.com",
        "battery_type": "generic",
    }

    fake_battery = MagicMock()
    fake_battery.get_current_soc = AsyncMock(return_value=55.0)
    fake_battery.get_calculated_consumption = AsyncMock(return_value=1200.0)
    fake_battery.get_solar_power = AsyncMock(return_value=0.0)
    fake_battery.is_offgrid = AsyncMock(return_value=False)
    fake_battery.get_min_soc = AsyncMock(return_value=5.0)
    fake_battery.get_full_charge_timers = AsyncMock(
        return_value={"hours_since_full_charge": 10.0, "hours_until_full_charge": 500.0}
    )
    fake_battery.apply_action = AsyncMock()
    fake_battery.software_version = None
    fake_battery.supports_bess_export_limit = False

    session, captured_payloads = _make_signal_session_mock()

    with (
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.create_battery_api",
            return_value=fake_battery,
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
            return_value=session,
        ),
    ):
        coordinator = BatteryOptimizerLightCoordinator(hass, config, version="1.0.0")
        await coordinator._async_update_data()

    fake_battery.get_full_charge_timers.assert_not_called()
    assert len(captured_payloads) == 1
    assert "hours_since_full_charge" not in captured_payloads[0]
    assert "hours_until_full_charge" not in captured_payloads[0]




