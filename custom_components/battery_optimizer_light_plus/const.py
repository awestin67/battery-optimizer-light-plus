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

# const.py
DOMAIN = "battery_optimizer_light_plus"

# Batterityper
CONF_BATTERY_TYPE = "battery_type"
BATTERY_TYPE_SONNEN = "sonnen"
BATTERY_TYPE_HUAWEI = "huawei"
BATTERY_TYPE_GENERIC = "generic"
BATTERY_TYPE_HOMEVOLT = "homevolt"
BATTERY_TYPE_SOLIS_MODBUS = "solis_modbus"
BATTERY_TYPE_SIGENERGY = "sigenergy"
BATTERY_TYPE_SOLINTEG = "solinteg"
BATTERY_TYPE_KOSTAL = "kostal"

# Kostal Plenticore Modbus-inställningar
DEFAULT_KOSTAL_PORT = 1502
DEFAULT_KOSTAL_SLAVE_ID = 71

# Konfiguration
CONF_API_KEY = "api_key"
CONF_API_URL = "api_url"

# Sonnen-specifik konfiguration
CONF_HOST = "host"
CONF_API_TOKEN = "api_token"
CONF_PORT = "port"
DEFAULT_PORT = 80

# Huawei-specifik konfiguration
CONF_BATTERY_DEVICE_ID = "battery_device_id"
CONF_DEVICE_STATUS_ENTITY = "device_status_entity"
CONF_MAX_DISCHARGE_ENTITY = "max_discharge_entity"

# Sensorer
CONF_SOC_SENSOR = "soc_sensor"
CONF_GRID_SENSOR = "grid_sensor"    # Mätare för husets totala förbrukning (Watt)
CONF_GRID_SENSOR_INVERT = "grid_sensor_invert" # Om mätaren visar positivt vid export
CONF_BATTERY_POWER_SENSOR = "battery_power_sensor" # Batteriets nuvarande effekt (Watt)
CONF_BATTERY_SENSOR_INVERT = "battery_sensor_invert" # Om batteriet visar positivt vid laddning
CONF_BATTERY_STATUS_SENSOR = "battery_status_sensor" # Sensor för driftstatus (t.ex. Operating Mode)
CONF_BATTERY_STATUS_KEYWORDS = "battery_status_keywords" # Nyckelord för underhållsläge
CONF_VIRTUAL_LOAD_SENSOR = "virtual_load_sensor" # Virtuell last (Husets netto utan batteri)
CONF_EV_CHARGING_SENSOR = "ev_charging_sensor" # Sensor för elbilsladdning
CONF_SOLAR_SENSOR = "solar_sensor" # Sensor för solproduktion (Valfritt)
CONF_EXTERNAL_CONTROL_SENSOR = "external_control_sensor" # Sensor för CheckWatt/FCR (Pausar systemet)
CONF_MIN_SOC = "min_soc" # Backup-reserv för Generic-batterier
CONF_GRAPH_HISTORY_HOURS = "graph_history_hours"
CONF_LANGUAGE = "language"
LANGUAGE_ACCOUNT = "account"
LANGUAGE_SV = "sv"
LANGUAGE_EN = "en"
CONF_WATER_HEATER_SWITCH = "water_heater_switch" # Switch för VVB/Plusvärme (Valfritt)
CONF_WATER_HEATER_TEMP_SENSOR = "water_heater_temp_sensor" # Sensor för VVB-temperatur (Valfritt)



# EV Smart Charging - Car 1
CONF_EV_C1_NAME = "ev_c1_name"
CONF_EV_C1_TARGET_KWH = "ev_c1_target_kwh"
CONF_EV_C1_DEPART_TIME = "ev_c1_depart_time"
CONF_EV_C1_MAX_KW = "ev_c1_max_kw"
CONF_EV_C1_FIXED_POWER = "ev_c1_fixed_power"
CONF_EV_C1_CABLE_CONNECTED = "ev_c1_cable_connected"
CONF_EV_C1_IS_CHARGING = "ev_c1_is_charging"

# EV Smart Charging - Car 2
CONF_EV_C2_NAME = "ev_c2_name"
CONF_EV_C2_TARGET_KWH = "ev_c2_target_kwh"
CONF_EV_C2_DEPART_TIME = "ev_c2_depart_time"
CONF_EV_C2_MAX_KW = "ev_c2_max_kw"
CONF_EV_C2_FIXED_POWER = "ev_c2_fixed_power"
CONF_EV_C2_CABLE_CONNECTED = "ev_c2_cable_connected"
CONF_EV_C2_IS_CHARGING = "ev_c2_is_charging"

DEFAULT_API_URL = "https://api.awestinconsulting.se"
LEGACY_API_URL = "https://battery-light-production.up.railway.app"
DEFAULT_BATTERY_STATUS_KEYWORDS = (
    "battery_care, puls_orange, calibration, firmware_update, "
    "solid_red, warning_internet, checkwatt, fcr"
)

DEFAULT_AI_SUMMARY_SV = "Ingen AI-sammanfattning tillgänglig ännu."
DEFAULT_AI_SUMMARY_EN = "No AI summary available yet."


def get_configured_language(config) -> str | None:
    """Returnerar valt API-språk ('sv' eller 'en'), eller None för kontospråk ('account')."""
    if not isinstance(config, dict):
        return None
    val = config.get(CONF_LANGUAGE)
    if isinstance(val, str):
        norm = val.strip().lower()
        if norm in (LANGUAGE_SV, LANGUAGE_EN):
            return norm
    return None


def get_display_language(config) -> str:
    """Returnerar visningsspråk ('en' om explicit valt, annars 'sv' för bakåtkompatibilitet)."""
    return LANGUAGE_EN if get_configured_language(config) == LANGUAGE_EN else LANGUAGE_SV


def is_solar_exceeds_ev_status(status) -> bool:
    """Returnerar True om peakguard_status anger paus pga att solproduktion > elbilsladdning."""
    norm = str(status or "").strip().lower()
    if not norm.startswith("paus"):
        return False
    return "sol > elbil" in norm or "solar > ev" in norm


def is_ev_pause_status(status) -> bool:
    """Returnerar True om peakguard_status anger EV-relaterad paus (svenska eller engelska)."""
    norm = str(status or "").strip().lower()
    if not norm.startswith("paus"):
        return False
    return (
        "elbilsladdning" in norm
        or "ev charging" in norm
        or "sol > elbil" in norm
        or "solar > ev" in norm
        or "huslaststöd" in norm
        or "house load support" in norm
        or "house support" in norm
    )


def is_ext_pause_status(status) -> bool:
    """Returnerar True om peakguard_status anger extern styrningspaus (svenska eller engelska)."""
    norm = str(status or "").strip().lower()
    if not norm.startswith("paus"):
        return False
    return "extern styrning" in norm or "external control" in norm


PEAK_GUARD_STATE_OPTIONS = ["off", "armed", "intervening", "recent"]
TRIGGER_KIND_TARIFF = "tariff"
TRIGGER_KIND_MAIN_FUSE = "main_fuse"


def resolve_peak_trigger_kind(coordinator_data) -> str:
    """Avgör om aktiv PeakGuard-gräns styrs av huvudsäkring ('main_fuse') eller tariff ('tariff')."""
    if not isinstance(coordinator_data, dict):
        return TRIGGER_KIND_TARIFF

    pg_status = str(coordinator_data.get("peakguard_status") or "").strip().lower()
    if "säkr" in pg_status or "fuse" in pg_status:
        return TRIGGER_KIND_MAIN_FUSE

    return TRIGGER_KIND_TARIFF
