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

import logging
import asyncio
import math
from datetime import datetime
import aiohttp
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.entity import DeviceInfo
import homeassistant.util.dt as dt_util
from .battery_factory import create_battery_api
from .const import (
    BATTERY_TYPE_SONNEN,
    CONF_API_URL,
    DEFAULT_AI_SUMMARY_EN,
    DEFAULT_AI_SUMMARY_SV,
    DEFAULT_API_URL,
    DOMAIN,
    LANGUAGE_EN,
    get_configured_language,
    get_display_language,
    is_solar_exceeds_ev_status,
)

_LOGGER = logging.getLogger(__name__)

INVERTER_ERROR_MAX_LEN = 200
TELEMETRY_STALE_TIMEOUT_SECONDS = 900  # 15 minuter (ADR-053)
API_TIMEOUT_S = 15
GRAPH_EXECUTOR_THRESHOLD = 500  # historikposter över detta normaliseras utanför event-loopen


def _normalize_graph_history(graph_data: dict) -> None:
    """Normaliserar current_solar_kw till solar_kw i historiken (in-place)."""
    for entry in graph_data.get("history", []):
        if "current_solar_kw" in entry:
            entry["solar_kw"] = entry.pop("current_solar_kw")


def _sanitize_inverter_error(error: str | None) -> str | None:
    """Normaliserar inverter_error till enkelradstext på max 200 tecken (ADR-053)."""
    if not error:
        return None
    cleaned = " ".join(str(error).split())
    if not cleaned:
        return None
    if len(cleaned) > INVERTER_ERROR_MAX_LEN:
        return cleaned[: INVERTER_ERROR_MAX_LEN - 3] + "..."
    return cleaned


def _as_utc_datetime(val) -> datetime | None:
    """Returnerar en UTC-medveten datetime om val är en datetime, annars None."""
    if not isinstance(val, datetime):
        return None
    if val.tzinfo is None:
        return dt_util.as_utc(val)
    return val


def _match_schedule_key(schedules_dict: dict, target_name: str):
    """Matchar bilnamn exakt först, sedan skiftlägesokänsligt."""
    if target_name in schedules_dict:
        return target_name
    norm = str(target_name).strip().lower()
    for key in schedules_dict:
        if str(key).strip().lower() == norm:
            return key
    return None

class BatteryOptimizerLightCoordinator(DataUpdateCoordinator):
    """Hanterar kommunikationen för Light-versionen."""

    def __init__(self, hass, config, version="0.0.0"):
        super().__init__(
            hass,
            _LOGGER,
            name="Battery Optimizer Light Plus",
        )
        raw_url = str(config.get(CONF_API_URL, "") or "").strip().rstrip("/")
        if not raw_url:
            raw_url = DEFAULT_API_URL
        elif not (raw_url.startswith("http://") or raw_url.startswith("https://")):
            raw_url = f"https://{raw_url}"
        self.base_api_url = raw_url
        self.api_url = f"{raw_url}/signal"
        self.api_key = config['api_key']
        self.version = version
        self.config = config
        self.battery_api = create_battery_api(hass, config)

        # --- DEV OVERRIDE (Avkommentera vid lokal utveckling) ---
        # self.api_url = "https://api-dev.awestinconsulting.se/signal"

        # Säkerhetsvarning om vi kör mot dev
        if "development" in self.api_url or "api-dev." in self.api_url:
            _LOGGER.warning("⚠️ VARNING: Integrationen körs mot DEVELOPMENT-backend: %s", self.api_url)

        self.unsub_timer = None
        self.current_load_w = None
        self._is_passive_mode = False
        self.inverter_online = True
        self.inverter_error = None
        self._last_telemetry_signature = None
        self._last_telemetry_change_ts = None
        self._ev_lock = asyncio.Lock()
        self.ev_schedules = {}
        self.ev_preliminary_cars = set()
        self._ev_schedules_seeded = False

    @property
    def device_info(self) -> DeviceInfo:
        """Gemensam enhetsinformation för integrationens entiteter."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.api_key)},
            name="Battery Optimizer Light Plus",
            manufacturer="Awestin Consulting",
            model="Cloud Optimizer",
            configuration_url="https://battery-prod.awestinconsulting.se",
        )

    def setup_timer(self):
        """Startar schemaläggaren.

        Anropas efter lyckad första uppdatering för att undvika minnesläckor vid setup-fel.
        """
        async def _update_interval(now):
            tick_local = dt_util.as_local(now) if now is not None else dt_util.now()
            await self.async_request_refresh()
            prelim_cars = getattr(self, "ev_preliminary_cars", None)
            if prelim_cars:
                if (tick_local.hour > 13 or (tick_local.hour == 13 and tick_local.minute >= 15)) and (
                    tick_local.minute in (0, 15, 30, 45)
                ):
                    for c_key in list(prelim_cars):
                        _LOGGER.info(
                            "Uppdaterar preliminärt EV-schema för %s nu när morgondagens priser bör finnas...",
                            c_key,
                        )
                        await self.async_plan_ev_charging(c_key)

        self.unsub_timer = async_track_time_change(
            self.hass,
            _update_interval,
            minute=list(range(0, 60, 5)),
            second=30
        )

    def _format_local_exception(self, err: Exception) -> str:
        """Skapar ett kort beskrivande felmeddelande för lokala växelriktarfel."""
        battery_type = str(self.config.get("battery_type") or "Inverter").strip()
        label = battery_type.capitalize() if battery_type and battery_type != "unknown" else "Inverter"

        host = self.config.get("host")
        port = self.config.get("port")
        api_obj = getattr(self.battery_api, "_api", None)
        if not host and api_obj is not None:
            raw_host = getattr(api_obj, "_host", None)
            if isinstance(raw_host, str) and raw_host.strip():
                host = raw_host.strip()
        if port is None and api_obj is not None:
            raw_port = getattr(api_obj, "_port", None)
            if isinstance(raw_port, (int, str)) and str(raw_port).strip():
                port = raw_port

        err_type = type(err).__name__
        err_detail = " ".join(str(err).split())
        err_part = f"{err_type}: {err_detail}" if err_detail and err_detail != err_type else err_type

        if isinstance(host, str) and host.strip():
            target = f"{host.strip()}:{port}" if port is not None and str(port).strip() else host.strip()
            raw_msg = f"{label} unreachable at {target} ({err_part})"
        else:
            raw_msg = f"{label} unreachable locally ({err_part})"
        return _sanitize_inverter_error(raw_msg) or f"{label} unreachable locally"

    def _build_offline_payload(
        self, error_msg: str | None, *, preserve_frozen_tracker: bool = False
    ) -> dict:
        """Bygger ADR-053 offline-payload utan SoC/effektfält och uppdaterar lokal status."""
        sanitized = _sanitize_inverter_error(error_msg) or "Inverter unreachable locally"
        self.inverter_online = False
        self.inverter_error = sanitized
        self.current_load_w = None
        self._last_valid_soc = None
        if not preserve_frozen_tracker:
            self._last_telemetry_signature = None
            self._last_telemetry_change_ts = None

        _LOGGER.warning(
            "Växelriktare/sensor ej nåbar lokalt (%s) – skickar inverter_online=false till molnet.",
            sanitized,
        )
        return {
            "inverter_online": False,
            "inverter_error": sanitized,
            "ha_version": self.version,
        }

    def _has_fresh_consumption_sensor_update(self, now_utc: datetime) -> bool:
        """Returnerar True om en konfigurerad förbrukningssensor uppdaterats inom 15 min."""
        for key in ("virtual_load_sensor", "grid_sensor", "battery_power_sensor"):
            ent_id = self.config.get(key)
            if not ent_id:
                continue
            st = self.hass.states.get(ent_id)
            if not st or st.state in ("unknown", "unavailable"):
                continue
            ts = _as_utc_datetime(getattr(st, "last_reported", None)) or _as_utc_datetime(
                getattr(st, "last_updated", None)
            )
            if ts is not None and (now_utc - ts).total_seconds() <= TELEMETRY_STALE_TIMEOUT_SECONDS:
                return True
        return False

    async def _async_collect_telemetry(self):
        """Samlar och validerar lokal telemetri inför POST /signal (ADR-053).

        Returnerar (inverter_online, payload, raw_soc, hardware_min_soc, is_in_maintenance).
        Lokala fel kastas aldrig vidare – istället returneras en offline-payload så att
        POST /signal fortfarande skickas med inverter_online=false.
        """
        # 0. Kontrollera adapterns egna lokala hälsostatus (t.ex. Sonnen lokal API-polling)
        health_fn = getattr(self.battery_api, "get_inverter_health", None)
        if callable(health_fn):
            try:
                health_res = health_fn()
                if isinstance(health_res, tuple) and len(health_res) == 2 and isinstance(health_res[0], bool):
                    is_healthy, health_err = health_res
                    if not is_healthy:
                        return (
                            False,
                            self._build_offline_payload(health_err or "Inverter unreachable locally"),
                            None,
                            0.0,
                            False,
                        )
            except Exception as health_exc:
                return (
                    False,
                    self._build_offline_payload(self._format_local_exception(health_exc)),
                    None,
                    0.0,
                    False,
                )

        has_fresh_local_poll = getattr(self.battery_api, "has_fresh_local_poll", False) is True
        now_utc = _as_utc_datetime(dt_util.utcnow())

        soc_entity = self.config.get("soc_sensor")
        soc_state = self.hass.states.get(soc_entity) if soc_entity else None
        soc_last_reported = _as_utc_datetime(getattr(soc_state, "last_reported", None)) if soc_state else None
        soc_last_updated = _as_utc_datetime(getattr(soc_state, "last_updated", None)) if soc_state else None

        has_fresh_soc_report = False
        if not has_fresh_local_poll and soc_state is not None and soc_last_reported is not None and now_utc is not None:
            if (now_utc - soc_last_reported).total_seconds() > TELEMETRY_STALE_TIMEOUT_SECONDS:
                return (
                    False,
                    self._build_offline_payload(
                        f"SoC sensor {soc_entity} stale (>15 min since last report)"
                    ),
                    None,
                    0.0,
                    False,
                )
            has_fresh_soc_report = True

        # 1. Hämta SOC
        try:
            soc = await self.battery_api.get_current_soc()
        except Exception as err:
            return False, self._build_offline_payload(self._format_local_exception(err)), None, 0.0, False

        try:
            hardware_min_soc = float(self.config.get("min_soc", 0.0))
        except (ValueError, TypeError):
            hardware_min_soc = 0.0

        # Hämta reservkapacitet om batteriet stöder det (tex Sonnen EM_USOC)
        if hasattr(self.battery_api, "get_min_soc"):
            try:
                min_val = await self.battery_api.get_min_soc()
                if min_val is not None:
                    hardware_min_soc = min_val
            except Exception as err:
                return False, self._build_offline_payload(self._format_local_exception(err)), None, 0.0, False

        if (
            hardware_min_soc == 0.0
            and hasattr(self.battery_api, "coordinator")
            and getattr(self.battery_api.coordinator, "last_update_success", True) is not False
        ):
            coord_data = getattr(self.battery_api.coordinator, "data", None)
            if isinstance(coord_data, dict):
                em_usoc = coord_data.get("EM_USOC")
                if em_usoc is not None:
                    try:
                        hardware_min_soc = float(em_usoc)
                    except (ValueError, TypeError):
                        pass

        if soc is None:
            if soc_entity:
                raw_state = getattr(soc_state, "state", None) if soc_state is not None else None
                if raw_state in ("unavailable", "unknown"):
                    err_msg = f"SoC sensor {soc_entity} is {raw_state}"
                elif soc_state is None:
                    err_msg = f"SoC sensor {soc_entity} unavailable"
                else:
                    err_msg = f"SoC sensor {soc_entity} invalid value"
            elif self.config.get("battery_type") == BATTERY_TYPE_SONNEN and self.config.get("host"):
                port = self.config.get("port", 80)
                err_msg = f"Sonnen unreachable at {self.config['host']}:{port} (SoC unavailable)"
            else:
                err_msg = "Battery SoC unavailable"
            return False, self._build_offline_payload(err_msg), None, 0.0, False

        try:
            soc = float(soc)
        except (ValueError, TypeError):
            return False, self._build_offline_payload(f"Invalid SoC value: {soc}"), None, 0.0, False

        if not math.isfinite(soc) or soc < 0.0 or soc > 100.0:
            return False, self._build_offline_payload(f"SoC out of range: {soc}"), None, 0.0, False

        # Skala SoC så att molnet ser det tillgängliga fönstret (t.ex. 5-100%) som 0-100%.
        # Detta döljer hårdvarureserven helt för molnet.
        reported_soc = 0.0
        if hardware_min_soc < 100.0:
            reported_soc = max(0.0, min(100.0, (soc - hardware_min_soc) / (100.0 - hardware_min_soc) * 100.0))
        reported_soc = round(reported_soc, 1)

        # --- SENSOR GLITCH FILTER ---
        # Förhindrar orimliga spikar (t.ex. när Sonnen går ner i sleep mode på 0% och rapporterar 100%)
        if hasattr(self, "_last_valid_soc") and self._last_valid_soc is not None:
            if reported_soc - self._last_valid_soc > 30.0:
                _LOGGER.warning(
                    f"Ignorerar orimligt SoC-hopp från {self._last_valid_soc}% till {reported_soc}%. "
                    "Förmodligen ett sensor-glitch från batteriet."
                )
                reported_soc = self._last_valid_soc
        self._last_valid_soc = reported_soc

        is_in_maintenance = False
        if (
            hasattr(self, "peak_guard")
            and self.peak_guard
            and not getattr(self, "_is_passive_mode", False)
        ):
            is_in_maintenance = self.peak_guard.in_maintenance

        # --- EV CHARGING SENSOR ---
        is_ev_charging = False
        ev_power_kw_total = 0.0
        has_ev_power_sensor = False
        has_unmeasured_ev_charging = False

        from .const import CONF_EV_C1_IS_CHARGING, CONF_EV_C2_IS_CHARGING
        ev_sensors = list(
            dict.fromkeys(
                s
                for s in (
                    self.config.get("ev_charging_sensor"),
                    self.config.get(CONF_EV_C1_IS_CHARGING),
                    self.config.get(CONF_EV_C2_IS_CHARGING),
                )
                if s
            )
        )

        for entity_id in ev_sensors:
            ev_state = self.hass.states.get(entity_id)
            if ev_state and ev_state.state not in ["unknown", "unavailable"]:
                val = ev_state.state.lower()
                sensor_is_charging = False
                # Hantera Binary Sensor, specifik status eller numeriskt effektvärde (>0W)
                if val in ["on", "true", "charging", "boosting", "1", "på", "charge", "sant"]:
                    sensor_is_charging = True
                else:
                    try:
                        if float(val) > 0:
                            sensor_is_charging = True
                    except ValueError:
                        pass
                if sensor_is_charging:
                    is_ev_charging = True

                sensor_has_power = False
                try:
                    attrs = getattr(ev_state, "attributes", None)
                    unit = attrs.get("unit_of_measurement") if isinstance(attrs, dict) else None
                    if isinstance(unit, str) and unit.strip().lower() in ("w", "watt", "kw", "kilowatt"):
                        p_val = max(0.0, float(ev_state.state))
                        if unit.strip().lower() in ("w", "watt"):
                            p_val /= 1000.0
                        ev_power_kw_total += p_val
                        has_ev_power_sensor = True
                        sensor_has_power = True
                except (ValueError, TypeError):
                    pass

                if sensor_is_charging and not sensor_has_power:
                    has_unmeasured_ev_charging = True

        current_consumption_kw = 0.0
        current_load_w = None

        # --- PRIO 1: Beräkning av formeln (Högsta prio via intern batterilogik) ---
        # Huawei räknar t.ex. ut Grid + Inverter Active Power här för att inkludera solproduktion
        if hasattr(self.battery_api, "get_calculated_consumption"):
            try:
                current_load_w = await self.battery_api.get_calculated_consumption()
            except Exception as err:
                _LOGGER.debug("Kunde inte läsa get_calculated_consumption: %s", err)

        # Inbyggd genväg för Sonnen (Sonnen Husförbrukning / Consumption_W)
        if (
            current_load_w is None
            and hasattr(self.battery_api, "coordinator")
            and getattr(self.battery_api.coordinator, "last_update_success", True) is not False
        ):
            data = getattr(self.battery_api.coordinator, "data", None)
            if isinstance(data, dict) and "Consumption_W" in data:
                try:
                    current_load_w = float(data["Consumption_W"])
                except (ValueError, TypeError):
                    pass

        # --- PRIO 2: Användarens konfigurerade virtuella last-sensor ---
        if current_load_w is None:
            virtual_load_id = self.config.get("virtual_load_sensor")
            if virtual_load_id:
                state = self.hass.states.get(virtual_load_id)
                if state and state.state not in ["unknown", "unavailable"]:
                    try:
                        val = float(state.state)
                        unit = state.attributes.get("unit_of_measurement")
                        if unit and unit.lower() in ["kw", "kilowatt"]:
                            val *= 1000.0
                        current_load_w = val
                    except ValueError:
                        pass

        # --- PRIO 3: Beräkning via generiska HA-sensorer (Grid + Batteri) ---
        # Används om ingen annan metod finns. Observera att detta missar solproduktion.
        if current_load_w is None:
            grid_id = self.config.get("grid_sensor")
            bat_id = self.config.get("battery_power_sensor")

            if grid_id or bat_id:
                g_val = None
                b_val = None

                if grid_id:
                    grid_state = self.hass.states.get(grid_id)
                    if grid_state and grid_state.state not in ["unknown", "unavailable"]:
                        try:
                            g_val = float(grid_state.state)
                            unit = grid_state.attributes.get("unit_of_measurement")
                            if unit and unit.lower() in ["kw", "kilowatt"]:
                                g_val *= 1000.0
                            if self.config.get("grid_sensor_invert", False):
                                g_val = -g_val
                        except ValueError:
                            pass

                if bat_id:
                    bat_state = self.hass.states.get(bat_id)
                    if bat_state and bat_state.state not in ["unknown", "unavailable"]:
                        try:
                            b_val = float(bat_state.state)
                            unit = bat_state.attributes.get("unit_of_measurement")
                            if unit and unit.lower() in ["kw", "kilowatt"]:
                                b_val *= 1000.0
                            if self.config.get("battery_sensor_invert", False):
                                b_val = -b_val
                        except ValueError:
                            pass

                if g_val is not None or b_val is not None:
                    current_load_w = (g_val or 0.0) + (b_val or 0.0)

        # --- PRIO 4: Fallback till API-specifika sensorer (t.ex. Huawei EMMA/SDongle) ---
        if current_load_w is None and hasattr(self.battery_api, "get_house_consumption"):
            try:
                current_load_w = await self.battery_api.get_house_consumption()
            except Exception as err:
                _LOGGER.debug("Kunde inte läsa get_house_consumption: %s", err)

        if current_load_w is not None:
            # Ett hus kan inte ha negativ förbrukning. Negativa värden beror oftast på
            # mätfel eller fördröjningar mellan sensorernas uppdateringar.
            if current_load_w < 0:
                current_load_w = 0.0
            current_consumption_kw = round(current_load_w / 1000.0, 3)
        else:
            _LOGGER.debug(
                "Husförbrukning kunde inte beräknas (sensorer under uppstart?). "
                "Skickar 0.0 kW till molnet."
            )

        # --- DETEKTERING AV FRYST/INAKTUELL TELEMETRI (> 15 MIN, ADR-053) ---
        if now_utc is not None:
            telemetry_sig = (reported_soc, current_consumption_kw)
            if has_fresh_local_poll or has_fresh_soc_report:
                self._last_telemetry_signature = telemetry_sig
                self._last_telemetry_change_ts = now_utc
            else:
                if (
                    soc_state is not None
                    and soc_last_updated is not None
                    and (now_utc - soc_last_updated).total_seconds() > TELEMETRY_STALE_TIMEOUT_SECONDS
                    and not self._has_fresh_consumption_sensor_update(now_utc)
                ):
                    return (
                        False,
                        self._build_offline_payload(
                            f"SoC sensor {soc_entity} stale (>15 min without update)",
                            preserve_frozen_tracker=True,
                        ),
                        None,
                        0.0,
                        False,
                    )

                if current_load_w is not None:
                    if (
                        self._last_telemetry_signature == telemetry_sig
                        and self._last_telemetry_change_ts is not None
                    ):
                        if (now_utc - self._last_telemetry_change_ts).total_seconds() > TELEMETRY_STALE_TIMEOUT_SECONDS:
                            return (
                                False,
                                self._build_offline_payload(
                                    "Inverter telemetry frozen (unchanged for >15 min)",
                                    preserve_frozen_tracker=True,
                                ),
                                None,
                                0.0,
                                False,
                            )
                    else:
                        self._last_telemetry_signature = telemetry_sig
                        self._last_telemetry_change_ts = now_utc

        # --- SOLPRODUKTION ---
        current_solar_kw = None
        current_solar_w = None

        if hasattr(self.battery_api, "get_solar_power"):
            try:
                current_solar_w = await self.battery_api.get_solar_power()
            except Exception as err:
                _LOGGER.debug("Kunde inte läsa get_solar_power: %s", err)

        if current_solar_w is None:
            solar_id = self.config.get("solar_sensor")
            if solar_id:
                solar_state = self.hass.states.get(solar_id)
                if solar_state and solar_state.state not in ["unknown", "unavailable"]:
                    try:
                        val = float(solar_state.state)
                        unit = solar_state.attributes.get("unit_of_measurement")
                        if unit and unit.lower() in ["kw", "kilowatt"]:
                            val *= 1000.0
                        current_solar_w = val
                    except ValueError:
                        pass

        if current_solar_w is not None:
            if current_solar_w < 0:
                current_solar_w = 0.0
            current_solar_kw = round(current_solar_w / 1000.0, 3)

        self.current_load_w = current_load_w
        self.inverter_online = True
        self.inverter_error = None

        # --- OFFGRID STATUS ---
        is_offgrid = False

        # 1. Check if battery API implements is_offgrid natively
        if hasattr(self.battery_api, "is_offgrid"):
            if asyncio.iscoroutinefunction(self.battery_api.is_offgrid):
                is_offgrid = await self.battery_api.is_offgrid()
            else:
                is_offgrid = self.battery_api.is_offgrid()

        # --- VARMVATTEN TEMPERATUR ---
        water_heater_temp_id = self.config.get("water_heater_temp_sensor")
        water_heater_temp = None
        if water_heater_temp_id:
            vh_temp_state = self.hass.states.get(water_heater_temp_id)
            if vh_temp_state and vh_temp_state.state not in ["unknown", "unavailable"]:
                try:
                    water_heater_temp = round(float(vh_temp_state.state), 1)
                except (ValueError, TypeError):
                    pass

        # --- SONNEN CELLBALANSERING (hours_since_full_charge & hours_until_full_charge) ---
        # Hämtas endast för Sonnen i samband med /signal (var 5:e minut), aldrig i snabba loopen.
        # Fail-safe: skicka aldrig 0/0.0 som fallback vid fel eller saknat värde.
        hours_since_full_charge = None
        hours_until_full_charge = None
        if self.config.get("battery_type") == BATTERY_TYPE_SONNEN:
            raw_since = None
            raw_until = None
            timers_getter = getattr(self.battery_api, "get_full_charge_timers", None)
            since_getter = getattr(self.battery_api, "get_hours_since_full_charge", None)
            if callable(timers_getter) and asyncio.iscoroutinefunction(timers_getter):
                try:
                    timers = await timers_getter()
                    if isinstance(timers, dict):
                        raw_since = timers.get("hours_since_full_charge")
                        raw_until = timers.get("hours_until_full_charge")
                except Exception as err:
                    _LOGGER.debug("Kunde inte hämta full_charge_timers: %s", err)
            elif callable(since_getter) and asyncio.iscoroutinefunction(since_getter):
                try:
                    raw_since = await since_getter()
                except Exception as err:
                    _LOGGER.debug("Kunde inte hämta hours_since_full_charge: %s", err)

            if (
                raw_since is not None
                and not isinstance(raw_since, bool)
                and isinstance(raw_since, (int, float))
                and math.isfinite(raw_since)
                and raw_since >= 0.0
            ):
                hours_since_full_charge = round(float(raw_since), 2)

            if (
                raw_until is not None
                and not isinstance(raw_until, bool)
                and isinstance(raw_until, (int, float))
                and math.isfinite(raw_until)
                and raw_until >= 0.0
            ):
                rounded_until = round(float(raw_until), 2)
                if rounded_until < 10000.0:
                    hours_until_full_charge = rounded_until

        # 5. Payload (Endast det backend behöver)
        payload = {
            "inverter_online": True,
            "soc": reported_soc,
            "is_in_maintenance": is_in_maintenance,
            "is_ev_charging": is_ev_charging,
            "is_offgrid": is_offgrid,
            "ha_version": self.version,
            "current_consumption_kw": current_consumption_kw,
            "inverter_brand": self.config.get("battery_type", "unknown"),
        }

        sw_ver = getattr(self.battery_api, "software_version", None)
        if callable(sw_ver) or type(sw_ver).__name__ in ("MagicMock", "Mock", "AsyncMock"):
            sw_ver = None
        if sw_ver is not None and str(sw_ver).strip():
            payload["inverter_software_version"] = str(sw_ver).strip()

        supports_export_limit = getattr(self.battery_api, "supports_bess_export_limit", None)
        if isinstance(supports_export_limit, bool):
            payload["supports_bess_export_limit"] = supports_export_limit

        if has_ev_power_sensor and not has_unmeasured_ev_charging:
            payload["ev_power_kw"] = round(ev_power_kw_total, 3)

        if current_solar_kw is not None:
            payload["current_solar_kw"] = current_solar_kw

        if water_heater_temp is not None:
            payload["water_heater_temp"] = water_heater_temp

        if hours_since_full_charge is not None:
            payload["hours_since_full_charge"] = hours_since_full_charge

        if hours_until_full_charge is not None:
            payload["hours_until_full_charge"] = hours_until_full_charge

        return True, payload, soc, hardware_min_soc, is_in_maintenance

    async def _async_update_data(self):
        """Körs var 5:e minut."""
        session = async_get_clientsession(self.hass)
        inverter_online = True

        for attempt in range(3):
            try:
                (
                    inverter_online,
                    payload,
                    soc,
                    hardware_min_soc,
                    is_in_maintenance,
                ) = await self._async_collect_telemetry()

                headers = {"X-API-Key": self.api_key}
                lang = get_configured_language(self.config)
                _LOGGER.debug("Light-Request (lang=%s): %s", lang or "account", payload)
                post_kwargs = {
                    "json": payload,
                    "headers": headers,
                    "timeout": aiohttp.ClientTimeout(total=API_TIMEOUT_S),
                }
                if lang:
                    post_kwargs["params"] = {"lang": lang}

                async with session.post(self.api_url, **post_kwargs) as response:
                    if response.status == 401:
                        text = await response.text()
                        raise UpdateFailed(f"Authentication failed: {text}")

                    if response.status == 429:
                        text = await response.text()
                        if self.data:
                            _LOGGER.warning(
                                "Rate limit (429) mot molnet – behåller senaste kända data till nästa uppdatering."
                            )
                            return self.data
                        raise UpdateFailed(f"Server 429: {text}")

                    if response.status != 200:
                        text = await response.text()
                        raise UpdateFailed(f"Server {response.status}: {text}")

                    data = await response.json()

                    ev_smart_plans = data.get("ev_smart_plans")
                    if isinstance(ev_smart_plans, dict):
                        if not getattr(self, "_ev_schedules_seeded", False) and not getattr(self, "ev_schedules", None):
                            self.ev_schedules = {
                                k: [dict(step) if isinstance(step, dict) else step for step in v]
                                if isinstance(v, list)
                                else v
                                for k, v in ev_smart_plans.items()
                            }
                            self._ev_schedules_seeded = True
                        elif getattr(self, "ev_preliminary_cars", None):
                            from .const import CONF_EV_C1_NAME, CONF_EV_C2_NAME

                            car_name_map = {
                                "car1": self.config.get(CONF_EV_C1_NAME, "Bil 1"),
                                "car2": self.config.get(CONF_EV_C2_NAME, "Bil 2"),
                            }
                            updated_schedules = dict(getattr(self, "ev_schedules", None) or {})
                            promoted = False
                            for c_key in list(self.ev_preliminary_cars):
                                cname = car_name_map.get(c_key)
                                if not cname:
                                    continue
                                matched_key = _match_schedule_key(ev_smart_plans, cname)
                                steps = ev_smart_plans.get(matched_key) if matched_key is not None else None
                                if (
                                    isinstance(steps, list)
                                    and len(steps) > 0
                                    and all(
                                        isinstance(step, dict) and step.get("is_preliminary") is False
                                        for step in steps
                                    )
                                ):
                                    updated_schedules[cname] = [dict(step) for step in steps]
                                    self.ev_preliminary_cars.discard(c_key)
                                    promoted = True
                                    _LOGGER.info(
                                        "Uppdaterade preliminärt EV-schema för %s med skarpt schema från /signal.",
                                        cname,
                                    )
                            if promoted:
                                self.ev_schedules = updated_schedules

                    # --- Hämta graf-data ---
                    fallback_graph_data = self.data.get("graph_data", {}) if self.data else {}
                    try:
                        history_hours = int(self.config.get("graph_history_hours", 24))
                        base_api_url = getattr(self, "base_api_url", self.config.get("api_url", "").rstrip("/"))
                        graph_url = f"{base_api_url}/ha_graph_data?history_hours={history_hours}"
                        if lang:
                            graph_url = f"{graph_url}&lang={lang}"

                        async with session.get(
                            graph_url,
                            headers={"X-API-Key": self.api_key},
                            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT_S),
                        ) as graph_response:
                            if graph_response.status == 200:
                                graph_data = await graph_response.json()
                                # Normalisera current_solar_kw till solar_kw i historiken
                                if len(graph_data.get("history", [])) > GRAPH_EXECUTOR_THRESHOLD:
                                    await self.hass.async_add_executor_job(_normalize_graph_history, graph_data)
                                else:
                                    _normalize_graph_history(graph_data)
                                data["graph_data"] = graph_data
                            else:
                                _LOGGER.debug("Kunde inte hämta grafdata. Status: %s", graph_response.status)
                                data["graph_data"] = fallback_graph_data
                    except Exception as e:
                        _LOGGER.debug("Fel vid hämtning av grafdata: %s", e)
                        data["graph_data"] = fallback_graph_data

                    action = data.get("action", "IDLE")

                    client_mode = data.get("client_mode", "ACTIVE")
                    self._is_passive_mode = (client_mode == "PASSIVE")
                    if hasattr(self.battery_api, "set_passive_mode"):
                        self.battery_api.set_passive_mode(self._is_passive_mode)

                    try:
                        target_kw = float(data.get("target_power_kw", 0.0))
                        # Om backend skickar värdet i Watt istället för kW (t.ex. 1800)
                        if target_kw > 100:
                            target_kw = target_kw / 1000.0
                    except (ValueError, TypeError):
                        target_kw = 0.0

                    # --- NYTT: Spara molnets ursprungliga intention ---
                    data["cloud_action"] = action
                    data["cloud_target_power_kw"] = target_kw

                    # Låt batterihanteraren verkställa beslutet, om inte PeakGuard har tagit över lokalt
                    site_limits = data.get("site_limits") or data.get("sonnen_site_limits")
                    has_ev_export_limit = (
                        action == "IDLE"
                        and isinstance(site_limits, dict)
                        and site_limits.get("p_bess_inv_max_export_limit") is not None
                        and getattr(self.battery_api, "supports_bess_export_limit", False) is True
                    )
                    ev_hold_override = (
                        hasattr(self, "peak_guard")
                        and getattr(self.peak_guard, "ev_charging_paused", False) is True
                        and action not in ("HOLD", "CHARGE")
                        and not is_solar_exceeds_ev_status(data.get("peakguard_status"))
                        and not has_ev_export_limit
                    )
                    if self._is_passive_mode:
                        _LOGGER.debug("Passive mode active. Not applying actions to battery from cloud.")
                    elif not inverter_online or data.get("reason_code") == "inverter_offline":
                        _LOGGER.debug(
                            "Inverter offline (inverter_online=%s, reason_code=%s). "
                            "Not applying actions to battery.",
                            inverter_online,
                            data.get("reason_code"),
                        )
                    elif (
                        not is_in_maintenance
                        and not (hasattr(self, "peak_guard") and self.peak_guard.is_active)
                        and not (
                            hasattr(self, "peak_guard")
                            and getattr(self.peak_guard, "is_ev_manual_support_active", False)
                        )
                        and not ev_hold_override
                    ):
                        # Spärra manuell urladdning om vi har nått hårdvarureserven (t.ex. Sonnen Backup)
                        if action == "DISCHARGE" and soc is not None and soc <= hardware_min_soc:
                            _LOGGER.info(
                                f"Batteriets SoC ({soc}%) har nått hårdvarureserven "
                                f"({hardware_min_soc}%). Avbryter urladdning."
                            )
                            action = "IDLE"

                        if action != "HOLD" and hasattr(self, "peak_guard") and self.peak_guard:
                            self.peak_guard._hold_command_sent = False

                        try:
                            site_limits = data.get("site_limits") or data.get("sonnen_site_limits")
                            try:
                                if site_limits is not None:
                                    await self.battery_api.apply_action(
                                        action,
                                        target_kw,
                                        site_limits=site_limits,
                                        sonnen_site_limits=site_limits,
                                    )
                                else:
                                    await self.battery_api.apply_action(action, target_kw)
                            except TypeError:
                                await self.battery_api.apply_action(action, target_kw)
                        except Exception as local_err:
                            _LOGGER.error(
                                f"Lokalt fel vid styrning av batteriet (påverkar ej molnet): {local_err}",
                                exc_info=True,
                            )

                    # --- Hämta AI Sammanfattning (Endast vid uppstart och 04:15) ---
                    now = dt_util.now()
                    should_fetch_ai = False

                    display_lang = get_display_language(self.config)
                    default_ai_text = (
                        DEFAULT_AI_SUMMARY_EN if display_lang == LANGUAGE_EN else DEFAULT_AI_SUMMARY_SV
                    )
                    fallback_ai_text = self.data.get("ai_summary", default_ai_text) if self.data else default_ai_text

                    # 1. Hämta alltid vid första uppstart
                    if not self.data or "ai_summary" not in self.data:
                        should_fetch_ai = True
                    # 2. Hämta under dagen om vi inte redan fått en ny text idag (börjar kolla kl 06:00 lokal tid)
                    elif now.hour >= 5:
                        last_fetch = getattr(self, "_last_ai_fetch_day", None)
                        if last_fetch != now.date():
                            should_fetch_ai = True

                    if should_fetch_ai:
                        try:
                            base_api_url = getattr(self, "base_api_url", self.config.get("api_url", "").rstrip("/"))
                            ai_url = f"{base_api_url}/ha_ai_summary"
                            async with session.get(
                                ai_url,
                                headers={"x-api-key": self.api_key},
                                timeout=aiohttp.ClientTimeout(total=API_TIMEOUT_S)
                            ) as ai_resp:
                                if ai_resp.status == 200:
                                    ai_data = await ai_resp.json()
                                    fetched_summary = ai_data.get("ai_summary", default_ai_text)
                                    data["ai_summary"] = fetched_summary

                                    # Markera endast som hämtad för idag om texten faktiskt har
                                    # ändrats från vår tidigare cachade version (och inte är default).
                                    # Vi sätter dessutom bara flaggan om klockan passerat 06:00 för att inte
                                    # luras av nattliga omstarter (där vi råkar hämta gårdagens text efter midnatt).
                                    if (
                                        fetched_summary
                                        and fetched_summary not in (DEFAULT_AI_SUMMARY_SV, DEFAULT_AI_SUMMARY_EN)
                                        and fetched_summary != fallback_ai_text
                                    ):
                                        if now.hour >= 6:
                                            self._last_ai_fetch_day = now.date()
                                else:
                                    data["ai_summary"] = fallback_ai_text
                        except Exception as e:
                            _LOGGER.debug(f"Kunde inte hämta AI-sammanfattning: {e}")
                            data["ai_summary"] = fallback_ai_text
                    else:
                        data["ai_summary"] = fallback_ai_text

                    data["last_update_time"] = now.isoformat()
                    return data

            except Exception as err:
                if isinstance(err, UpdateFailed) and (
                    "Authentication failed" in str(err) or "Server 429:" in str(err)
                ):
                    raise

                # Get a more descriptive error message
                error_detail = str(err)
                if not error_detail:
                    # Fallback for exceptions with empty string representation
                    error_detail = repr(err) # Use repr for more technical detail if str is empty

                if attempt < 2:
                    _LOGGER.warning(
                        "Update attempt %d failed with %s: %s. Retrying in 5s...",
                        attempt + 1,
                        type(err).__name__,
                        error_detail,
                    )
                    await asyncio.sleep(5)
                else:
                    _LOGGER.exception("Light-Error after 3 attempts")
                    # Släpp batteriet till Auto-läge om vi tappar kontakten helt (om växelriktaren är nåbar lokalt)
                    try:
                        if getattr(self, "_is_passive_mode", False):
                            _LOGGER.debug("Passive mode active. Skipping fallback to IDLE on connection error.")
                        elif not inverter_online:
                            _LOGGER.debug("Inverter offline locally. Skipping fallback to IDLE on cloud error.")
                        else:
                            await self.battery_api.apply_action("IDLE")
                    except Exception as fallback_err:
                        _LOGGER.error(f"Failed to set battery to IDLE on connection error: {fallback_err}")
                    raise UpdateFailed(
                        f"Update error after 3 attempts: {type(err).__name__}: {error_detail}"
                    ) from err

    async def async_plan_ev_charging(self, car_id="all"):
        """Wrapper för att förhindra race conditions vid multipla laddkablar."""
        async with self._ev_lock:
            await self._async_plan_ev_charging_locked(car_id)

    async def _async_plan_ev_charging_locked(self, car_id="all"):
        """Anropar API för att få laddschema baserat på konfigurerade HA-helpers."""
        from .const import (
            CONF_EV_C1_NAME,
            CONF_EV_C1_TARGET_KWH,
            CONF_EV_C1_DEPART_TIME,
            CONF_EV_C1_MAX_KW,
            CONF_EV_C1_FIXED_POWER,
            CONF_EV_C2_NAME,
            CONF_EV_C2_TARGET_KWH,
            CONF_EV_C2_DEPART_TIME,
            CONF_EV_C2_MAX_KW,
            CONF_EV_C2_FIXED_POWER,
        )

        cars_payload = []

        def build_car_payload(cid, name_key, target_key, depart_key, max_kw_key, fixed_power_key):
            target = self.hass.states.get(self.config.get(target_key, ""))
            depart = self.hass.states.get(self.config.get(depart_key, ""))
            max_kw = self.hass.states.get(self.config.get(max_kw_key, ""))

            if target and depart and max_kw and target.state not in ("unknown", "unavailable"):
                try:
                    cname = self.config.get(name_key, f"Bil {cid}")
                    raw_dep = str(depart.state).strip()
                    if " " in raw_dep or "T" in raw_dep:
                        sep = "T" if "T" in raw_dep else " "
                        raw_dep = raw_dep.split(sep)[-1]
                    return {
                        "id": cname,
                        "target_kwh": float(target.state),
                        "departure_time": raw_dep[:5], # Cloud expects HH:MM
                        "max_charge_kw": float(max_kw.state),
                        "fixed_power": bool(self.config.get(fixed_power_key, False)),
                    }
                except ValueError:
                    pass
            return None

        requested_cars = []
        if car_id in ("car1", "all"):
            c1 = build_car_payload(
                "1",
                CONF_EV_C1_NAME,
                CONF_EV_C1_TARGET_KWH,
                CONF_EV_C1_DEPART_TIME,
                CONF_EV_C1_MAX_KW,
                CONF_EV_C1_FIXED_POWER,
            )
            if c1:
                cars_payload.append(c1)
                requested_cars.append(("car1", c1["id"], c1["target_kwh"]))

        if car_id in ("car2", "all"):
            c2 = build_car_payload(
                "2",
                CONF_EV_C2_NAME,
                CONF_EV_C2_TARGET_KWH,
                CONF_EV_C2_DEPART_TIME,
                CONF_EV_C2_MAX_KW,
                CONF_EV_C2_FIXED_POWER,
            )
            if c2:
                cars_payload.append(c2)
                requested_cars.append(("car2", c2["id"], c2["target_kwh"]))

        if not cars_payload:
            _LOGGER.warning(
                "Kunde inte bygga EV-payload, kontrollera att dina Helpers är korrekt "
                "ifyllda och konfigurerade."
            )
            return

        payload = {
            "cars": cars_payload
        }

        base_url = getattr(self, "base_api_url", self.config.get("api_url", "").rstrip("/"))
        url = f"{base_url}/api/ev/plan"
        _LOGGER.debug(f"Hämtar EV-laddplan från {url}: {payload}")

        def _format_ev_window(steps) -> str:
            if not isinstance(steps, list) or not steps:
                return "tomt"
            first = steps[0] if isinstance(steps[0], dict) else {}
            last = steps[-1] if isinstance(steps[-1], dict) else {}
            start_str = str(first.get("start") or "")
            end_str = str(last.get("end") or last.get("start") or "")
            start_hhmm = start_str[11:16] if len(start_str) >= 16 else start_str
            end_hhmm = end_str[11:16] if len(end_str) >= 16 else end_str
            if start_hhmm and end_hhmm:
                return f"{start_hhmm}–{end_hhmm}"
            return start_hhmm or end_hhmm or "okänt"

        headers = {"X-API-Key": self.api_key}
        session = async_get_clientsession(self.hass)
        try:
            async with session.post(url, json=payload, headers=headers, timeout=20) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    schedules = data.get("schedules")
                    if not isinstance(schedules, dict):
                        schedules = {}
                    is_prelim = bool(data.get("is_preliminary", False))
                    if not hasattr(self, "ev_preliminary_cars"):
                        self.ev_preliminary_cars = set()
                    old_schedules = dict(getattr(self, "ev_schedules", None) or {})
                    new_schedules = dict(old_schedules)
                    self._ev_schedules_seeded = True

                    matched_response_keys = set()
                    for c_key, cname, target_kwh in requested_cars:
                        was_prelim = c_key in self.ev_preliminary_cars
                        old_steps = old_schedules.get(cname) or []
                        matched_key = _match_schedule_key(schedules, cname)
                        if matched_key is not None:
                            matched_response_keys.add(matched_key)
                        car_steps = schedules.get(matched_key) if matched_key is not None else None

                        if isinstance(car_steps, list) and len(car_steps) > 0:
                            new_schedules[cname] = [
                                dict(step) if isinstance(step, dict) else step
                                for step in car_steps
                            ]
                            if is_prelim:
                                self.ev_preliminary_cars.add(c_key)
                            else:
                                self.ev_preliminary_cars.discard(c_key)
                            now_prelim = c_key in self.ev_preliminary_cars
                            _LOGGER.debug(
                                "EV replan %s: preliminary=%s->%s, steps %d->%d, window %s -> %s",
                                cname,
                                was_prelim,
                                now_prelim,
                                len(old_steps),
                                len(car_steps),
                                _format_ev_window(old_steps),
                                _format_ev_window(car_steps),
                            )
                        elif target_kwh <= 0:
                            new_schedules.pop(cname, None)
                            self.ev_preliminary_cars.discard(c_key)
                            _LOGGER.debug(
                                "EV replan %s: target_kwh=%.1f -> rensar schema (preliminary=%s->False)",
                                cname,
                                target_kwh,
                                was_prelim,
                            )
                        else:
                            if is_prelim or was_prelim:
                                self.ev_preliminary_cars.add(c_key)
                            _LOGGER.warning(
                                "EV-laddplan för %s saknades eller var tom i svaret "
                                "(is_preliminary=%s, target_kwh=%.1f). Behåller preliminär status=%s.",
                                cname,
                                is_prelim,
                                target_kwh,
                                c_key in self.ev_preliminary_cars,
                            )

                    requested_names = {cname.strip().lower() for _, cname, _ in requested_cars}
                    for other_name, other_steps in schedules.items():
                        if (
                            other_name not in matched_response_keys
                            and str(other_name).strip().lower() not in requested_names
                            and isinstance(other_steps, list)
                            and other_steps
                        ):
                            new_schedules[other_name] = [
                                dict(step) if isinstance(step, dict) else step
                                for step in other_steps
                            ]

                    self.ev_schedules = new_schedules
                    _LOGGER.info(f"Mottog ny EV-laddplan (preliminär={is_prelim}): {schedules}")
                    if hasattr(self, "async_set_updated_data"):
                        self.async_set_updated_data(self.data)
                    elif hasattr(self, "async_update_listeners"):
                        self.async_update_listeners()
                    # Uppdatera grafdatan utan att spamma POST /signal (som har 5/min rate limit)
                    await self._async_refresh_graph_data()
                else:
                    _LOGGER.error(f"Fel vid hämtning av EV-laddplan: {resp.status} {await resp.text()}")
        except Exception as e:
            _LOGGER.error(f"Kunde inte anropa EV-API: {e}")

    async def _async_refresh_graph_data(self):
        """Hämtar enbart ny grafdata (/ha_graph_data) utan att trigga ett fullt /signal-anrop."""
        if not self.data or not isinstance(self.data, dict):
            return
        try:
            session = async_get_clientsession(self.hass)
            history_hours = int(self.config.get("graph_history_hours", 24))
            base_api_url = getattr(self, "base_api_url", self.config.get("api_url", "").rstrip("/"))
            graph_url = f"{base_api_url}/ha_graph_data?history_hours={history_hours}"
            lang = get_configured_language(self.config)
            if lang:
                graph_url = f"{graph_url}&lang={lang}"
            async with session.get(
                graph_url, headers={"X-API-Key": self.api_key}, timeout=aiohttp.ClientTimeout(total=API_TIMEOUT_S)
            ) as graph_response:
                if graph_response.status == 200:
                    graph_data = await graph_response.json()
                    for entry in graph_data.get("history", []):
                        if "current_solar_kw" in entry:
                            entry["solar_kw"] = entry.pop("current_solar_kw")
                    self.data["graph_data"] = graph_data
                    self.data["last_update_time"] = dt_util.now().isoformat()
                    if hasattr(self, "async_set_updated_data"):
                        self.async_set_updated_data(self.data)
                    elif hasattr(self, "async_update_listeners"):
                        self.async_update_listeners()
        except Exception as e:
            _LOGGER.debug("Kunde inte uppdatera grafdata efter EV-ändring: %s", e)

    async def async_clear_ev_charging(self, car_id):
        """Wrapper för att förhindra race conditions."""
        async with self._ev_lock:
            await self._async_clear_ev_charging_locked(car_id)

    async def _async_clear_ev_charging_locked(self, car_id):
        """Avbryter EV-laddning och nollställer molnet samt den lokala sensorn."""
        from .const import CONF_EV_C1_NAME, CONF_EV_C2_NAME

        cname = None
        if car_id == "car1":
            cname = self.config.get(CONF_EV_C1_NAME, "Bil 1")
        elif car_id == "car2":
            cname = self.config.get(CONF_EV_C2_NAME, "Bil 2")

        if not cname:
            return

        # 1. Rensa sensorn lokalt
        self._ev_schedules_seeded = True
        was_prelim = False
        if hasattr(self, "ev_preliminary_cars"):
            was_prelim = car_id in self.ev_preliminary_cars
            self.ev_preliminary_cars.discard(car_id)
        had_schedule = hasattr(self, "ev_schedules") and cname in self.ev_schedules
        if had_schedule:
            self.ev_schedules = {k: v for k, v in self.ev_schedules.items() if k != cname}
        if had_schedule or was_prelim:
            if hasattr(self, "async_set_updated_data"):
                self.async_set_updated_data(self.data)
            elif hasattr(self, "async_update_listeners"):
                self.async_update_listeners()
            _LOGGER.info(f"Nollställde EV-schemat lokalt för {cname}")

        # 2. Skicka DELETE till backend
        base_url = getattr(self, "base_api_url", self.config.get("api_url", "").rstrip("/"))
        url = f"{base_url}/api/ev/plan/{cname}"
        headers = {"X-API-Key": self.api_key}
        session = async_get_clientsession(self.hass)

        try:
            async with session.delete(url, headers=headers, timeout=10) as resp:
                if resp.status == 200:
                    _LOGGER.info(f"Schemat för {cname} raderades i molnet.")
                    # Uppdatera grafdatan utan att spamma POST /signal (som har 5/min rate limit)
                    await self._async_refresh_graph_data()
                else:
                    _LOGGER.error(f"Kunde inte radera EV-schema i molnet: {resp.status} {await resp.text()}")
        except Exception as e:
            _LOGGER.error(f"Fel vid radering av EV-schema i molnet: {e}")
