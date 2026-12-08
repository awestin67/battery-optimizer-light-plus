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

"""Tester för ADR-053: Rapportering av inverter_online=false och skydd mot fryst telemetri."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.battery_optimizer_light_plus import (
    PeakGuard,
    async_setup_entry,
)
from custom_components.battery_optimizer_light_plus.batteries.sonnen.sonnen import (
    SonnenBattery,
)
from custom_components.battery_optimizer_light_plus.const import (
    BATTERY_TYPE_SONNEN,
    CONF_API_TOKEN,
    CONF_BATTERY_TYPE,
    CONF_HOST,
    CONF_PORT,
)
from custom_components.battery_optimizer_light_plus.coordinator import (
    BatteryOptimizerLightCoordinator,
    UpdateFailed,
)
from custom_components.battery_optimizer_light_plus.sensor import (
    BatteryLightReasonSensor,
    BatteryLightStatusSensor,
)

FORBIDDEN_OFFLINE_KEYS = (
    "soc",
    "current_consumption_kw",
    "current_solar_kw",
    "hours_since_full_charge",
    "hours_until_full_charge",
)

OFFLINE_CLOUD_RESPONSE = {
    "action": "IDLE",
    "target_power_kw": 0.0,
    "reason": "Växelriktaren ej nåbar lokalt",
    "reason_code": "inverter_offline",
    "reason_params": {},
    "site_limits": None,
    "sonnen_site_limits": None,
    "client_mode": "ACTIVE",
}

ONLINE_CLOUD_RESPONSE = {
    "action": "CHARGE",
    "target_power_kw": 3.0,
    "reason": "Laddar vid lågt pris",
    "reason_code": "cheap_price",
    "reason_params": {},
    "site_limits": None,
    "sonnen_site_limits": None,
    "client_mode": "ACTIVE",
}


def _make_hass():
    hass = MagicMock()
    hass.data = {}
    hass.states.get = MagicMock(return_value=None)
    hass.services.async_call = AsyncMock()
    return hass


def _make_mock_session(post_json_value):
    mock_session = MagicMock()
    mock_post = mock_session.post.return_value.__aenter__.return_value
    mock_post.status = 200
    mock_post.json = AsyncMock(return_value=post_json_value)
    mock_get = mock_session.get.return_value.__aenter__.return_value
    mock_get.status = 200
    mock_get.json = AsyncMock(return_value={"history": [], "forecast": []})
    return mock_session, mock_post


@pytest.mark.asyncio
async def test_offline_inverter_exception_sends_false_and_truncates_error():
    """Lokalt växelriktarfel (TimeoutError/flerradigt fel) skickar inverter_online=false och max 200 tecken."""
    hass = _make_hass()
    config = {
        "api_url": "http://test-api",
        "api_key": "test-key",
        CONF_BATTERY_TYPE: "kostal",
        CONF_HOST: "192.168.1.50",
        CONF_PORT: 1502,
    }
    coordinator = BatteryOptimizerLightCoordinator(hass, config, version="2.0.0")
    long_multiline = "Line 1\nLine 2\t" + ("x" * 260)
    coordinator.battery_api = MagicMock()
    coordinator.battery_api.get_current_soc = AsyncMock(side_effect=TimeoutError(long_multiline))
    coordinator.battery_api.apply_action = AsyncMock()

    mock_session, _ = _make_mock_session(OFFLINE_CLOUD_RESPONSE)
    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        data = await coordinator._async_update_data()

    payload = mock_session.post.call_args.kwargs["json"]
    headers = mock_session.post.call_args.kwargs["headers"]
    assert headers == {"X-API-Key": "test-key"}
    assert payload["inverter_online"] is False
    assert payload["ha_version"] == "2.0.0"
    assert isinstance(payload["inverter_error"], str)
    assert len(payload["inverter_error"]) <= 200
    assert "\n" not in payload["inverter_error"]
    assert "\t" not in payload["inverter_error"]
    assert "192.168.1.50:1502" in payload["inverter_error"]
    assert "TimeoutError" in payload["inverter_error"]
    for key in FORBIDDEN_OFFLINE_KEYS:
        assert key not in payload

    coordinator.battery_api.apply_action.assert_not_called()
    assert data["reason_code"] == "inverter_offline"
    assert coordinator.inverter_online is False


@pytest.mark.asyncio
async def test_sonnen_offline_does_not_send_cached_telemetry_and_recovers():
    """Sonnen offline skickar omedelbart inverter_online=false (ej cachad USOC/Consumption_W) och återhämtar sig."""
    hass = _make_hass()
    config = {
        "api_url": "http://test-api",
        "api_key": "sonnen-key",
        CONF_BATTERY_TYPE: BATTERY_TYPE_SONNEN,
        CONF_HOST: "192.168.1.50",
        CONF_PORT: 80,
        CONF_API_TOKEN: "tok",
    }

    mock_sonnen_api = MagicMock()
    mock_sonnen_api._host = "192.168.1.50"
    mock_sonnen_api._port = 80
    mock_sonnen_api.async_get_software_version = AsyncMock(return_value="1.35.14")
    mock_sonnen_api.async_get_site_limits = AsyncMock(return_value=None)
    mock_sonnen_api.async_get_status = AsyncMock(
        return_value={
            "USOC": 20,
            "Consumption_W": 1500,
            "Production_W": 500,
            "SystemStatus": "OnGrid",
        }
    )
    mock_sonnen_api.async_get_full_charge_timers = AsyncMock(return_value=(36000, 72000))

    sonnen_battery = SonnenBattery(hass, mock_sonnen_api)
    sonnen_battery.apply_action = AsyncMock()

    coordinator = BatteryOptimizerLightCoordinator(hass, config, version="2.1.0")
    coordinator.battery_api = sonnen_battery

    # 1. Först frisk poll och online-signal
    sonnen_battery.coordinator.data = await sonnen_battery._async_update_data()
    sonnen_battery.coordinator.last_update_success = True

    mock_session, mock_post = _make_mock_session(ONLINE_CLOUD_RESPONSE)
    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        await coordinator._async_update_data()

    online_payload = mock_session.post.call_args.kwargs["json"]
    assert online_payload["inverter_online"] is True
    assert online_payload["soc"] == 20.0
    assert online_payload["current_consumption_kw"] == 1.5
    assert online_payload["current_solar_kw"] == 0.5
    assert online_payload["hours_since_full_charge"] == 10.0
    assert online_payload["hours_until_full_charge"] == 20.0
    sonnen_battery.apply_action.assert_called_once()

    # 2. Sonnen tappar LAN-anslutning – HA:s DataUpdateCoordinator behåller gamla .data!
    sonnen_battery.apply_action.reset_mock()
    mock_sonnen_api.async_get_status = AsyncMock(side_effect=TimeoutError())
    with pytest.raises(UpdateFailed):
        await sonnen_battery._async_update_data()
    sonnen_battery.coordinator.last_update_success = False

    # Verifiera att adaptern INTE returnerar gammal cachad telemetri
    assert await sonnen_battery.get_current_soc() is None
    assert await sonnen_battery.get_solar_power() is None
    assert await sonnen_battery.get_virtual_load() is None

    mock_post.json = AsyncMock(return_value=OFFLINE_CLOUD_RESPONSE)
    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        offline_data = await coordinator._async_update_data()

    offline_payload = mock_session.post.call_args.kwargs["json"]
    assert offline_payload["inverter_online"] is False
    assert offline_payload["inverter_error"] == "Sonnen unreachable at 192.168.1.50:80 (TimeoutError)"
    assert offline_payload["ha_version"] == "2.1.0"
    for key in FORBIDDEN_OFFLINE_KEYS:
        assert key not in offline_payload
    sonnen_battery.apply_action.assert_not_called()
    assert offline_data["reason_code"] == "inverter_offline"
    assert coordinator.inverter_online is False

    # 3. Återhämtning med stort SoC-hopp (20% -> 85%) under offline-tiden
    mock_sonnen_api.async_get_status = AsyncMock(
        return_value={
            "USOC": 85,
            "Consumption_W": 2200,
            "Production_W": 1200,
            "SystemStatus": "OnGrid",
        }
    )
    sonnen_battery.coordinator.data = await sonnen_battery._async_update_data()
    sonnen_battery.coordinator.last_update_success = True

    mock_post.json = AsyncMock(return_value=ONLINE_CLOUD_RESPONSE)
    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        await coordinator._async_update_data()

    recovery_payload = mock_session.post.call_args.kwargs["json"]
    assert recovery_payload["inverter_online"] is True
    assert "inverter_error" not in recovery_payload
    # Glitch-filtret ska ha nollställts under offline så nya färska SoC (85%) skickas direkt!
    assert recovery_payload["soc"] == 85.0
    assert recovery_payload["current_consumption_kw"] == 2.2
    assert coordinator.inverter_online is True
    assert coordinator.inverter_error is None
    sonnen_battery.apply_action.assert_called_once()


@pytest.mark.asyncio
async def test_soc_sensor_out_of_range_and_recovery():
    """Ogiltig SoC (<0 eller >100) skickar inverter_online=false och återgår till true vid giltig SoC."""
    hass = _make_hass()
    config = {
        "api_url": "http://test-api",
        "api_key": "key-1",
        "soc_sensor": "sensor.soc",
    }
    coordinator = BatteryOptimizerLightCoordinator(hass, config, version="2.0.0")
    coordinator.battery_api = MagicMock()
    coordinator.battery_api.get_current_soc = AsyncMock(return_value=150.0)
    coordinator.battery_api.get_min_soc = AsyncMock(return_value=None)
    coordinator.battery_api.get_calculated_consumption = AsyncMock(return_value=None)
    coordinator.battery_api.get_house_consumption = AsyncMock(return_value=None)
    coordinator.battery_api.get_solar_power = AsyncMock(return_value=None)
    coordinator.battery_api.apply_action = AsyncMock()

    mock_session, mock_post = _make_mock_session(OFFLINE_CLOUD_RESPONSE)
    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        await coordinator._async_update_data()

    payload = mock_session.post.call_args.kwargs["json"]
    assert payload["inverter_online"] is False
    assert "out of range" in payload["inverter_error"]
    assert "soc" not in payload
    coordinator.battery_api.apply_action.assert_not_called()

    # Återhämtning med giltig SoC
    coordinator.battery_api.get_current_soc = AsyncMock(return_value=62.5)
    mock_post.json = AsyncMock(return_value=ONLINE_CLOUD_RESPONSE)
    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        await coordinator._async_update_data()

    payload2 = mock_session.post.call_args.kwargs["json"]
    assert payload2["inverter_online"] is True
    assert payload2["soc"] == 62.5
    coordinator.battery_api.apply_action.assert_called_once_with("CHARGE", 3.0)


@pytest.mark.asyncio
async def test_stale_soc_last_reported_over_15_min_marks_offline():
    """Om HA-sensorn för SoC inte rapporterats på > 15 min skickas inverter_online=false."""
    hass = _make_hass()
    config = {
        "api_url": "http://test-api",
        "api_key": "key-stale",
        "soc_sensor": "sensor.huawei_soc",
    }
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    stale_state = MagicMock()
    stale_state.state = "55"
    stale_state.last_reported = now - timedelta(minutes=16)
    stale_state.last_updated = now - timedelta(minutes=16)
    hass.states.get.return_value = stale_state

    coordinator = BatteryOptimizerLightCoordinator(hass, config, version="2.0.0")
    coordinator.battery_api = MagicMock()
    coordinator.battery_api.get_current_soc = AsyncMock(return_value=55.0)
    coordinator.battery_api.apply_action = AsyncMock()

    mock_session, _ = _make_mock_session(OFFLINE_CLOUD_RESPONSE)
    with (
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
            return_value=mock_session,
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.dt_util.utcnow",
            return_value=now,
        ),
    ):
        await coordinator._async_update_data()

    payload = mock_session.post.call_args.kwargs["json"]
    assert payload["inverter_online"] is False
    assert "stale" in payload["inverter_error"]
    for key in FORBIDDEN_OFFLINE_KEYS:
        assert key not in payload
    coordinator.battery_api.apply_action.assert_not_called()


@pytest.mark.asyncio
async def test_frozen_telemetry_over_15_min_stops_sending_cached_values_until_changed():
    """Frysta (soc, current_consumption_kw)-värden i > 15 min växlar till inverter_online=false tills ny data kommer."""
    hass = _make_hass()
    config = {
        "api_url": "http://test-api",
        "api_key": "key-frozen",
        "soc_sensor": "sensor.soc",
        "virtual_load_sensor": "sensor.load",
    }

    soc_val = "50.0"
    load_val = "1250"

    def _get_state(ent_id):
        st = MagicMock()
        st.attributes = {"unit_of_measurement": "W"}
        # Simulera integration utan last_reported (t.ex. äldre HA / enkel sensor)
        st.last_reported = None
        st.last_updated = None
        if ent_id == "sensor.soc":
            st.state = soc_val
            return st
        if ent_id == "sensor.load":
            st.state = load_val
            return st
        return None

    hass.states.get.side_effect = _get_state

    coordinator = BatteryOptimizerLightCoordinator(hass, config, version="2.0.0")
    coordinator.battery_api = MagicMock()
    coordinator.battery_api.get_current_soc = AsyncMock(side_effect=lambda: float(soc_val))
    coordinator.battery_api.get_min_soc = AsyncMock(return_value=None)
    coordinator.battery_api.get_calculated_consumption = AsyncMock(return_value=None)
    coordinator.battery_api.get_house_consumption = AsyncMock(return_value=None)
    coordinator.battery_api.get_solar_power = AsyncMock(return_value=None)
    coordinator.battery_api.apply_action = AsyncMock()

    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    mock_session, mock_post = _make_mock_session(ONLINE_CLOUD_RESPONSE)

    with patch(
        "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
        return_value=mock_session,
    ):
        # t=0 min: första värdet -> online
        with patch(
            "custom_components.battery_optimizer_light_plus.coordinator.dt_util.utcnow",
            return_value=t0,
        ):
            await coordinator._async_update_data()
        assert mock_session.post.call_args.kwargs["json"]["inverter_online"] is True

        # t=10 min: fortfarande inom 15 min -> online
        with patch(
            "custom_components.battery_optimizer_light_plus.coordinator.dt_util.utcnow",
            return_value=t0 + timedelta(minutes=10),
        ):
            await coordinator._async_update_data()
        assert mock_session.post.call_args.kwargs["json"]["inverter_online"] is True

        # t=16 min: fryst > 15 min -> inverter_online=false, inga soc/effektfält
        coordinator.battery_api.apply_action.reset_mock()
        mock_post.json = AsyncMock(return_value=OFFLINE_CLOUD_RESPONSE)
        with patch(
            "custom_components.battery_optimizer_light_plus.coordinator.dt_util.utcnow",
            return_value=t0 + timedelta(minutes=16),
        ):
            await coordinator._async_update_data()
        payload_16 = mock_session.post.call_args.kwargs["json"]
        assert payload_16["inverter_online"] is False
        assert "frozen" in payload_16["inverter_error"]
        for key in FORBIDDEN_OFFLINE_KEYS:
            assert key not in payload_16
        coordinator.battery_api.apply_action.assert_not_called()

        # t=21 min: fortfarande fryst på exakt samma värden -> FORTSÄTTER skicka inverter_online=false!
        with patch(
            "custom_components.battery_optimizer_light_plus.coordinator.dt_util.utcnow",
            return_value=t0 + timedelta(minutes=21),
        ):
            await coordinator._async_update_data()
        payload_21 = mock_session.post.call_args.kwargs["json"]
        assert payload_21["inverter_online"] is False
        assert "soc" not in payload_21

        # t=26 min: färska mätvärden kommer in -> återgår direkt till inverter_online=true!
        soc_val = "51.0"
        load_val = "1400"
        mock_post.json = AsyncMock(return_value=ONLINE_CLOUD_RESPONSE)
        with patch(
            "custom_components.battery_optimizer_light_plus.coordinator.dt_util.utcnow",
            return_value=t0 + timedelta(minutes=26),
        ):
            await coordinator._async_update_data()
        payload_26 = mock_session.post.call_args.kwargs["json"]
        assert payload_26["inverter_online"] is True
        assert payload_26["soc"] == 51.0
        assert payload_26["current_consumption_kw"] == 1.4


@pytest.mark.asyncio
async def test_sonnen_silent_stale_poll_over_15_min_reports_offline():
    """Om Sonnens lokala poll tyst stannar > 15 min rapporterar get_inverter_health offline."""
    hass = _make_hass()
    mock_sonnen_api = MagicMock()
    mock_sonnen_api._host = "192.168.1.50"
    mock_sonnen_api._port = 80
    mock_sonnen_api.async_get_software_version = AsyncMock(return_value="1.35.14")
    mock_sonnen_api.async_get_site_limits = AsyncMock(return_value=None)
    mock_sonnen_api.async_get_status = AsyncMock(return_value={"USOC": 40, "Consumption_W": 900})

    sonnen_battery = SonnenBattery(hass, mock_sonnen_api)
    with patch(
        "custom_components.battery_optimizer_light_plus.batteries.sonnen.sonnen.time.monotonic",
        return_value=1000.0,
    ):
        sonnen_battery.coordinator.data = await sonnen_battery._async_update_data()
        assert sonnen_battery.get_inverter_health() == (True, None)
        assert await sonnen_battery.get_current_soc() == 40.0

    # 16 minuter senare utan någon ny lyckad poll
    with patch(
        "custom_components.battery_optimizer_light_plus.batteries.sonnen.sonnen.time.monotonic",
        return_value=1000.0 + 960.0,
    ):
        is_online, err = sonnen_battery.get_inverter_health()
        assert is_online is False
        assert err is not None and "stale" in err
        assert await sonnen_battery.get_current_soc() is None


@pytest.mark.asyncio
async def test_peak_guard_skips_control_when_inverter_offline():
    """PeakGuard ska aldrig skriva styrkommandon till växelriktaren vid inverter_offline."""
    hass = _make_hass()
    config = {
        "api_url": "http://test-api",
        "api_key": "key-pg",
        "virtual_load_sensor": "sensor.load",
        "soc_sensor": "sensor.soc",
    }
    coordinator = MagicMock()
    coordinator.inverter_online = False
    coordinator.data = dict(OFFLINE_CLOUD_RESPONSE)

    battery = MagicMock()
    battery.apply_action = AsyncMock()
    battery.get_current_soc = AsyncMock(return_value=None)

    guard = PeakGuard(hass, config, coordinator, battery)
    guard._has_reported = True

    load_state = MagicMock(state="9000")
    limit_state = MagicMock(state="5.0")
    hass.states.get.side_effect = lambda eid: load_state if eid == "sensor.load" else limit_state

    await guard.update("sensor.load", "sensor.limit")

    battery.apply_action.assert_not_called()
    assert guard.is_active is False


def test_status_and_reason_sensors_reflect_inverter_offline():
    """HA:s status- och orsakssensorer visar tydligt växelriktarens offline-status och attribut."""
    coordinator = MagicMock()
    coordinator.api_key = "key-sensor"
    coordinator.config = {}
    coordinator.inverter_online = False
    coordinator.inverter_error = "Sonnen unreachable at 192.168.1.50:80 (TimeoutError)"
    coordinator.data = dict(OFFLINE_CLOUD_RESPONSE)
    coordinator.peak_guard = MagicMock(
        is_active=True,
        in_maintenance=False,
        maintenance_reason=None,
        ev_charging_paused=False,
    )

    reason_sensor = BatteryLightReasonSensor(coordinator)
    status_sensor = BatteryLightStatusSensor(coordinator)

    assert reason_sensor.state == "Växelriktaren ej nåbar lokalt"
    assert reason_sensor.extra_state_attributes == {
        "reason_code": "inverter_offline",
        "inverter_online": False,
        "inverter_error": "Sonnen unreachable at 192.168.1.50:80 (TimeoutError)",
    }

    assert status_sensor.state == "Växelriktaren ej nåbar lokalt"
    assert status_sensor.icon == "mdi:lan-disconnect"
    assert status_sensor.extra_state_attributes["reason_code"] == "inverter_offline"
    assert status_sensor.extra_state_attributes["inverter_online"] is False
    assert (
        status_sensor.extra_state_attributes["inverter_error"]
        == "Sonnen unreachable at 192.168.1.50:80 (TimeoutError)"
    )

    # I passivt läge ska statussensorn behålla Passive (Read-Only)
    coordinator.data["client_mode"] = "PASSIVE"
    assert status_sensor.state == "Passive (Read-Only)"
    assert status_sensor.icon == "mdi:eye-outline"


@pytest.mark.asyncio
async def test_cloud_error_while_inverter_offline_skips_idle_command():
    """Om både växelriktaren och molnet fallerar ska vi INTE försöka skicka IDLE till växelriktaren."""
    hass = _make_hass()
    config = {"api_url": "http://test-api", "api_key": "key-both", "soc_sensor": "sensor.soc"}
    coordinator = BatteryOptimizerLightCoordinator(hass, config, version="2.0.0")
    coordinator.battery_api = MagicMock()
    coordinator.battery_api.get_current_soc = AsyncMock(return_value=None)
    coordinator.battery_api.apply_action = AsyncMock()

    mock_session = MagicMock()
    mock_post = mock_session.post.return_value.__aenter__.return_value
    mock_post.status = 500
    mock_post.text = AsyncMock(return_value="Internal Server Error")

    with (
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.async_get_clientsession",
            return_value=mock_session,
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.coordinator.asyncio.sleep",
            new_callable=AsyncMock,
        ),
    ):
        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()

    assert mock_session.post.call_count == 3
    coordinator.battery_api.apply_action.assert_not_called()


@pytest.mark.asyncio
async def test_sonnen_offline_at_startup_does_not_block_setup():
    """ADR-053: Om Sonnen är onåbar vid uppstart ska integrationen ändå starta och rapportera till molnet."""
    hass = _make_hass()
    hass.config_entries.async_forward_entry_setups = AsyncMock()
    entry = MagicMock()
    entry.entry_id = "sonnen_offline_entry"
    entry.options = {}
    entry.data = {
        "api_url": "http://test-api",
        "api_key": "sonnen-startup-key",
        CONF_BATTERY_TYPE: BATTERY_TYPE_SONNEN,
        CONF_HOST: "192.168.107.196",
        CONF_PORT: 80,
        CONF_API_TOKEN: "tok",
    }

    with (
        patch(
            "custom_components.battery_optimizer_light_plus.async_get_integration",
            new_callable=AsyncMock,
            return_value=MagicMock(version="2.1.0"),
        ),
        patch(
            "custom_components.battery_optimizer_light_plus.BatteryOptimizerLightCoordinator"
        ) as mock_coord_cls,
    ):
        mock_coord = mock_coord_cls.return_value
        mock_coord.data = dict(OFFLINE_CLOUD_RESPONSE)
        mock_coord.inverter_online = False
        mock_coord.async_config_entry_first_refresh = AsyncMock()
        mock_coord.async_request_refresh = AsyncMock()
        mock_coord.setup_timer = MagicMock()
        mock_coord.battery_api.coordinator = MagicMock()
        mock_coord.battery_api.coordinator.last_update_success = False
        # Simulera HA:s ConfigEntryNotReady när Sonnen är offline vid setup
        mock_coord.battery_api.coordinator.async_config_entry_first_refresh = AsyncMock(
            side_effect=RuntimeError("ConfigEntryNotReady: Sonnen unreachable")
        )

        result = await async_setup_entry(hass, entry)

    assert result is True
    # Huvud-koordinatorn mot molnet måste köras och timern startas trots att Sonnen var offline!
    mock_coord.async_config_entry_first_refresh.assert_awaited_once()
    mock_coord.setup_timer.assert_called_once()
    mock_coord.battery_api.coordinator.async_add_listener.assert_called_once()
    hass.config_entries.async_forward_entry_setups.assert_awaited_once()

    # När Sonnen senare kommer tillbaka online ska _sonnen_updated trigga snabb återhämtnings-refresh
    sonnen_cb = mock_coord.battery_api.coordinator.async_add_listener.call_args[0][0]
    mock_coord.battery_api.coordinator.last_update_success = True
    sonnen_cb()
    assert hass.async_create_task.call_count == 2
    for call in hass.async_create_task.call_args_list:
        call.args[0].close()


@pytest.mark.asyncio
async def test_sonnen_offline_update_does_not_spam_init_version():
    """När Sonnen är offline ska _async_update_data inte anropa async_init_version på varje 10s-poll."""
    hass = _make_hass()
    mock_sonnen_api = MagicMock()
    mock_sonnen_api._host = "192.168.107.196"
    mock_sonnen_api._port = 80
    mock_sonnen_api.async_get_status = AsyncMock(side_effect=ConnectionRefusedError("Connect call failed"))
    mock_sonnen_api.async_get_software_version = AsyncMock(return_value=None)

    sonnen_battery = SonnenBattery(hass, mock_sonnen_api)

    with pytest.raises(UpdateFailed):
        await sonnen_battery._async_update_data()

    mock_sonnen_api.async_get_software_version.assert_not_called()
    is_online, err = sonnen_battery.get_inverter_health()
    assert is_online is False
    assert "192.168.107.196:80" in err
    assert "ConnectionRefusedError" in err

