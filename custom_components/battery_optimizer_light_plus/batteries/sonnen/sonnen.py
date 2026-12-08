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


"""Sonnen Battery abstraction."""
import logging
import asyncio
import math
import time
from datetime import timedelta
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .api import SonnenAPI

from ..base import BatteryApi
from homeassistant.core import HomeAssistant

try:
    from awesomeversion import AwesomeVersion
except ImportError:
    class AwesomeVersion:  # type: ignore[no-redef]
        """Fallback-implementation om awesomeversion saknas."""

        def __init__(self, version: str):
            self.version = str(version).strip()

        def __ge__(self, other):
            if isinstance(other, AwesomeVersion):
                other_ver = other.version
            else:
                other_ver = str(other).strip()

            def _parse_tuple(v: str):
                parts = []
                for p in v.split("."):
                    num = ""
                    for ch in p:
                        if ch.isdigit():
                            num += ch
                        else:
                            break
                    parts.append(int(num) if num else 0)
                return tuple(parts)

            return _parse_tuple(self.version) >= _parse_tuple(other_ver)

_LOGGER = logging.getLogger(__name__)

POLL_INTERVAL_ACTIVE = timedelta(seconds=10)
POLL_INTERVAL_PASSIVE = timedelta(seconds=30)
SONNEN_STALE_TIMEOUT_SECONDS = 900.0  # 15 minuter (ADR-053)
SONNEN_ERROR_MAX_LEN = 200


def _format_sonnen_error(api, err: Exception) -> str:
    """Formaterar ett kort enkelradigt felmeddelande (max 200 tecken) för Sonnen-fel."""
    host = getattr(api, "_host", None)
    port = getattr(api, "_port", None)
    if isinstance(host, str) and host.strip():
        target = f"{host.strip()}:{port}" if isinstance(port, (int, str)) and str(port).strip() else host.strip()
    else:
        target = "local API"

    err_type = type(err).__name__
    err_detail = " ".join(str(err).split())
    if err_detail and err_detail != err_type:
        msg = f"Sonnen unreachable at {target} ({err_type}: {err_detail})"
    else:
        msg = f"Sonnen unreachable at {target} ({err_type})"

    if len(msg) > SONNEN_ERROR_MAX_LEN:
        return msg[: SONNEN_ERROR_MAX_LEN - 3] + "..."
    return msg


class SonnenBattery(BatteryApi):
    """Klass för att interagera med ett Sonnen-batteri."""

    def __init__(self, hass: HomeAssistant, api: SonnenAPI, soc_entity: str | None = None):
        """Initierar SonnenBattery."""
        self._hass = hass
        self._api = api
        self._soc_entity = soc_entity
        self._software_version: str | None = None
        self._is_modern_ems: bool = False
        self._site_limits_probed: bool = False
        self._last_site_limits: dict | None = None
        self._last_success_ts: float | None = None
        self._last_error: str | None = None
        self.coordinator = DataUpdateCoordinator(
            hass,
            _LOGGER,
            name="Sonnen Local API",
            update_method=self._async_update_data,
            update_interval=POLL_INTERVAL_ACTIVE,
        )

    @property
    def software_version(self) -> str | None:
        """Firmware-version för Sonnen."""
        return self._software_version

    @property
    def is_modern_ems(self) -> bool:
        """Indikerar om batteriet stödjer moderna EMS Site Limits (>= 1.35.14)."""
        return bool(self._is_modern_ems and getattr(self._api, "site_limits_supported", True))

    @property
    def supports_bess_export_limit(self) -> bool:
        """Fail-closed (ADR-043): True först när modern EMS + site limits verifierats via lyckad PUT-probe."""
        return bool(
            self.is_modern_ems
            and getattr(self._api, "site_limits_verified", False)
        )

    @property
    def provides_virtual_load_sensor(self) -> bool:
        """Sonnen beräknar virtuell last själv (SonnenVirtualLoadSensor)."""
        return True

    def get_extra_entities(self, platform: str, main_coordinator) -> list:
        """Sonnen-specifika HA-entiteter per plattform."""
        if platform == "sensor":
            from .sensor import build_sensor_entities
            return build_sensor_entities(main_coordinator, self.coordinator)
        if platform == "switch":
            from .switch import build_switch_entities
            return build_switch_entities(main_coordinator, self.coordinator)
        return []

    def set_passive_mode(self, passive: bool) -> None:
        """Glesar ut lokal Sonnen-polling i PASSIVE mode (30s) vs ACTIVE mode (10s)."""
        target_interval = POLL_INTERVAL_PASSIVE if passive else POLL_INTERVAL_ACTIVE
        if getattr(self.coordinator, "update_interval", None) != target_interval:
            self.coordinator.update_interval = target_interval
            _LOGGER.info(
                "Sonnen lokal polling-intervall satt till %ds (%s mode)",
                int(target_interval.total_seconds()),
                "PASSIVE" if passive else "ACTIVE",
            )

    def _process_software_version(self, sw: str | None) -> bool:
        """Tolkar mjukvaruversion och sätter is_modern_ems."""
        if not sw:
            return False
        self._software_version = str(sw).strip()
        try:
            self._is_modern_ems = AwesomeVersion(self._software_version) >= AwesomeVersion("1.35.14")
            _LOGGER.info(
                "Sonnen firmware version detected: %s (Modern EMS: %s)",
                self._software_version,
                self._is_modern_ems,
            )
            return True
        except Exception as err:
            _LOGGER.warning("Kunde inte parsa Sonnen version '%s': %s", sw, err)
            return False

    async def async_init_version(self):
        """Detekterar Sonnen firmware och aktiverar EMS om >= 1.35.14."""
        self._site_limits_probed = False
        if hasattr(self._api, "site_limits_supported"):
            self._api.site_limits_supported = True
        if hasattr(self._api, "site_limits_verified"):
            self._api.site_limits_verified = False
        if hasattr(self._api, "_site_limits_em2_logged"):
            self._api._site_limits_em2_logged = False
        sw = await self._api.async_get_software_version()
        if sw:
            self._process_software_version(sw)
        else:
            _LOGGER.warning(
                "Sonnen firmware-version kunde inte läsas av från batteriets API vid start. "
                "Provar igen vid nästa statusläsning."
            )

    def _is_data_fresh(self) -> bool:
        """Returnerar False om senaste lokala Sonnen-poll misslyckades eller data är > 15 min gammal."""
        if getattr(self, "_last_error", None):
            return False
        coord = getattr(self, "coordinator", None)
        if coord is not None and getattr(coord, "last_update_success", True) is False:
            return False
        last_ts = getattr(self, "_last_success_ts", None)
        if isinstance(last_ts, (int, float)) and (time.monotonic() - last_ts) > SONNEN_STALE_TIMEOUT_SECONDS:
            return False
        return True

    @property
    def has_fresh_local_poll(self) -> bool:
        """True om Sonnen lokalt API har svarat lyckat inom stale-gränsen."""
        last_ts = getattr(self, "_last_success_ts", None)
        return (
            self._is_data_fresh()
            and isinstance(last_ts, (int, float))
            and (time.monotonic() - last_ts) <= SONNEN_STALE_TIMEOUT_SECONDS
        )

    def get_inverter_health(self) -> tuple[bool, str | None]:
        """Rapporterar lokal anslutningshälsa för Sonnen (ADR-053)."""
        last_error = getattr(self, "_last_error", None)
        if isinstance(last_error, str) and last_error:
            return False, last_error

        coord = getattr(self, "coordinator", None)
        if coord is not None and getattr(coord, "last_update_success", True) is False:
            last_exc = getattr(coord, "last_exception", None)
            if isinstance(last_exc, Exception):
                return False, _format_sonnen_error(getattr(self, "_api", None), last_exc)
            api = getattr(self, "_api", None)
            host = getattr(api, "_host", None)
            port = getattr(api, "_port", None)
            if isinstance(host, str) and host.strip():
                has_port = isinstance(port, (int, str)) and str(port).strip()
                target = f"{host.strip()}:{port}" if has_port else host.strip()
            else:
                target = "local API"
            return False, f"Sonnen unreachable at {target}"

        last_ts = getattr(self, "_last_success_ts", None)
        if isinstance(last_ts, (int, float)):
            age_s = time.monotonic() - last_ts
            if age_s > SONNEN_STALE_TIMEOUT_SECONDS:
                mins = int(age_s // 60)
                return False, f"Sonnen local telemetry stale ({mins} min since last update)"

        return True, None

    async def _async_update_data(self):
        """Hämtar data från Sonnen lokalt."""
        try:
            raw_status = await self._api.async_get_status()
            status_data = dict(raw_status) if isinstance(raw_status, dict) else {}
            self._last_success_ts = time.monotonic()
            self._last_error = None
            if self._software_version is None and "DE_Software" in status_data:
                self._process_software_version(status_data["DE_Software"])
            if self._software_version is None:
                await self.async_init_version()

            if self.supports_bess_export_limit:
                try:
                    site_limits = await self._api.async_get_site_limits()
                    if site_limits:
                        status_data["site_limits"] = site_limits
                except Exception as limits_err:
                    _LOGGER.debug("Kunde inte hämta aktiva site limits från Sonnen: %s", limits_err)
            return status_data
        except Exception as e:
            self._last_error = _format_sonnen_error(self._api, e)
            raise UpdateFailed(f"Kunde inte hämta Sonnen data: {e}") from e

    async def get_current_soc(self) -> float | None:
        """Hämtar aktuell laddningsgrad (SoC) i procent."""
        if not self._is_data_fresh():
            return None

        data = self.coordinator.data
        if data and "USOC" in data:
            return float(data["USOC"])

        if self._soc_entity:
            soc_state = self._hass.states.get(self._soc_entity)
            if soc_state and soc_state.state not in ("unknown", "unavailable", None):
                try:
                    return float(soc_state.state)
                except ValueError:
                    pass
        return None

    async def async_set_charge(self, power: int):
        """Sätter batteriet i laddningsläge med angiven effekt i watt."""
        _LOGGER.debug("Sätter laddning till %s W", power)
        return await self._api.async_charge(power)

    async def async_set_discharge(self, power: int):
        """Sätter batteriet i urladdningsläge med angiven effekt i watt."""
        _LOGGER.debug("Sätter urladdning till %s W", power)
        return await self._api.async_discharge(power)

    async def async_set_idle(self):
        """Sätter batteriet i viloläge (varken laddar eller laddar ur)."""
        _LOGGER.debug("Sätter batteriet i viloläge")
        # För att sätta i viloläge, skickar vi laddnings- och urladdningskommandon med 0 W
        charge_ok = await self.async_set_charge(0)
        discharge_ok = await self.async_set_discharge(0)
        return charge_ok and discharge_ok

    async def apply_action(
        self,
        action: str,
        target_kw: float = 0.0,
        site_limits: dict | None = None,
        sonnen_site_limits: dict | None = None,
        **kwargs,
    ):
        """Verkställer ett beslut från molnet eller lokalt.

        Metoden har tre faser:
          Fas 1 – Förbered site limits beroende på action (HOLD/IDLE).
          Fas 2 – Modern EMS-styrning: Skicka gränserna via PUT /api/v2/site/limits
                   medan batteriet förblir i Mode 2 (Self-Consumption).
          Fas 3 – Fallback / Legacy: Växla till Mode 1 (Manual) och använd setpoints.
                   Används alltid för CHARGE/DISCHARGE och som fallback om Site Limits misslyckas.

        HOLD-logik:  Fryser batteriet på 0 W (export=0 + import=0) så att all solel
                     prioriteras för nätexport vid höga spotpriser.
        IDLE-logik:  Rensar export- och importspärrarna så batteriet kan ladda från
                     solel och ladda ur till huset normalt.
        """
        limit_keys = {
            "p_gcp_max_import_limit",
            "p_gcp_max_export_limit",
            "p_bess_inv_max_export_limit",
            "p_bess_inv_max_import_limit",
            "i_bess_storage_max_charge_limit",
            "i_bess_storage_max_discharge_limit",
        }

        # ─── Fas 1: Förbered site limits ────────────────────────────────────
        # Tre möjliga ingångar:
        #   A) Molnet skickar färska limits (site_limits eller sonnen_site_limits).
        #   B) Inget skickades men vi har cachade limits → återanvänd dem.
        #   C) Varken A eller B men modern EMS + HOLD → skapa minimal frys-payload.

        incoming_limits = site_limits if site_limits is not None else sonnen_site_limits

        if incoming_limits is not None:
            # Fall A: Molnet skickade nya limits – arbeta på en kopia så anroparens objekt ej muteras
            active_limits = dict(incoming_limits)
            if action == "HOLD":
                # Alltid 0 W BESS import vid HOLD (tvingar solel ut på nätet)
                active_limits["p_bess_inv_max_import_limit"] = 0
                if (
                    incoming_limits.get("p_bess_inv_max_export_limit") is None
                    and "p_bess_inv_max_export_limit" in incoming_limits
                ):
                    # Smart Sol-Export: exportspärr släpps fri så batteriet kan stötta huset vid behov
                    active_limits.pop("p_bess_inv_max_export_limit", None)
                else:
                    # Ren HOLD: fryser även urladdning på 0 W
                    active_limits["p_bess_inv_max_export_limit"] = 0
                self._last_site_limits = dict(active_limits)
            elif action == "IDLE":
                export_limit = incoming_limits.get("p_bess_inv_max_export_limit")
                if export_limit is not None:
                    # Skyddad Solladdning (0 W) eller dynamisk urladdningsgräns (t.ex. 1700 W vid EV-laddning)
                    active_limits["p_bess_inv_max_export_limit"] = export_limit
                else:
                    # Släpper batteriets urladdning fritt till huset
                    active_limits.pop("p_bess_inv_max_export_limit", None)

                import_limit = incoming_limits.get("p_bess_inv_max_import_limit")
                if import_limit is not None:
                    active_limits["p_bess_inv_max_import_limit"] = import_limit
                else:
                    # Släpper batteriets laddning fri från sol
                    active_limits.pop("p_bess_inv_max_import_limit", None)
                self._last_site_limits = dict(active_limits)
            else:
                self._last_site_limits = dict(active_limits)
        elif self._last_site_limits is not None and action in ("HOLD", "IDLE"):
            # Fall B: Inga nya limits från molnet, men vi har cachade (t.ex. PeakGuard eller lokal automation)
            active_limits = dict(self._last_site_limits)
            if action == "HOLD":
                active_limits["p_bess_inv_max_export_limit"] = 0
                active_limits["p_bess_inv_max_import_limit"] = 0
                self._last_site_limits["p_bess_inv_max_export_limit"] = 0
                self._last_site_limits["p_bess_inv_max_import_limit"] = 0
            elif action == "IDLE":
                cached_export = active_limits.get("p_bess_inv_max_export_limit")
                if isinstance(cached_export, (int, float)) and cached_export > 0:
                    # Dynamisk urladdningsgräns från molnets IDLE (t.ex. 1700 W under EV-laddning, ADR-043)
                    # ska behållas vid lokala IDLE-anrop från PeakGuard.
                    pass
                else:
                    active_limits.pop("p_bess_inv_max_export_limit", None)
                    self._last_site_limits.pop("p_bess_inv_max_export_limit", None)
                active_limits.pop("p_bess_inv_max_import_limit", None)
                self._last_site_limits.pop("p_bess_inv_max_import_limit", None)
        elif self.is_modern_ems and action == "HOLD":
            # Fall C: Inga limits alls – skapa en minimal payload som enbart fryser batteriet
            active_limits = {
                "p_bess_inv_max_export_limit": 0,
                "p_bess_inv_max_import_limit": 0,
            }
            self._last_site_limits = dict(active_limits)
        else:
            active_limits = None

        has_active_limits = (
            any(active_limits.get(k) is not None for k in limit_keys)
            if active_limits is not None
            else False
        )

        # ─── Fas 2: Modern EMS-styrning (Mode 2 + Site Limits) ───────────────
        # Batteriet förblir i Self-Consumption (Mode 2) och gränserna sätts via
        # PUT /api/v2/site/limits. Sonnens interna reglering sköter resten lokalt.
        if self.is_modern_ems and action in ("HOLD", "IDLE"):
            if not has_active_limits and action == "IDLE":
                # Inga gränser kvar (t.ex. exportspärr borttagen och ingen GCP-gräns).
                # Säkerställ att batteriet är i Mode 2 utan att skicka tom payload till PutSiteLimits.
                _LOGGER.debug("IDLE utan aktiva site limits. Säkerställer Mode 2 (Self-consumption).")
                self._last_site_limits = None
                mode_ok = await self._api.async_set_operating_mode(2)
                if not self._site_limits_probed:
                    self._site_limits_probed = True
                    await self._api.async_set_site_limits(
                        {
                            "p_gcp_max_import_limit": 50000,
                            "p_bess_inv_max_export_limit": 50000,
                            "duration": "PT1S",
                        }
                    )
                    if not self.is_modern_ems:
                        if isinstance(self.coordinator.data, dict):
                            self.coordinator.data.pop("site_limits", None)
                        self.coordinator.async_update_listeners()
                    elif not getattr(self._api, "site_limits_verified", False):
                        # Tillfälligt fel (timeout/5xx): BMS varken bekräftad eller avvisad -> proba igen nästa IDLE
                        self._site_limits_probed = False
                return mode_ok

            if active_limits is not None and has_active_limits:
                _LOGGER.debug("Verkställer beslut via Sonnen Site Limits (%s): %s", action, active_limits)

                # Säkerställ att batteriet ligger i Self-consumption (Mode 2)
                current_mode = None
                if self.coordinator.data:
                    current_mode = str(
                        self.coordinator.data.get("EM_OperatingMode")
                        or self.coordinator.data.get("OperatingMode")
                        or ""
                    ).strip()
                if not current_mode and getattr(self._api, "_last_operating_mode", None):
                    current_mode = str(self._api._last_operating_mode).strip()

                if current_mode != "2":
                    _LOGGER.info(
                        "Sonnen är i driftläge %s, växlar till Mode 2 (Self-consumption) före Site Limits...",
                        current_mode or "okänt",
                    )
                    await self._api.async_set_operating_mode(2)
                    await asyncio.sleep(2.0)

                # Säkerställ att duration alltid är PT600S (10 min watchdog)
                limits_payload = dict(active_limits)
                if limits_payload.get("duration") in ("PT90S", "PT10M", None):
                    limits_payload["duration"] = "PT600S"

                # Skicka gränserna direkt till PUT /api/v2/site/limits
                self._site_limits_probed = True
                success = await self._api.async_set_site_limits(limits_payload)
                if success:
                    return True
                if not self.is_modern_ems:
                    _LOGGER.info(
                        "Site limits avaktiverades för Sonnen (%s), växlar direkt till standardstyrning.",
                        action,
                    )
                    if isinstance(self.coordinator.data, dict):
                        self.coordinator.data.pop("site_limits", None)
                    self.coordinator.async_update_listeners()
                else:
                    _LOGGER.warning("Misslyckades att sätta Site Limits för Sonnen (%s), provar fallback...", action)

        # ─── Fas 3: Legacy-styrning (Mode 1 + Setpoints) ────────────────────
        # Används alltid för CHARGE/DISCHARGE och som fallback om Site Limits misslyckades.
        # Batteriet växlas till Manual Mode (1) och styrs med explicita effektkommandon.
        power_w = int(target_kw * 1000)

        if action == "CHARGE":
            await self._api.async_set_operating_mode(1)
            await asyncio.sleep(0.5)
            return await self.async_set_charge(power_w)
        elif action == "DISCHARGE":
            await self._api.async_set_operating_mode(1)
            await asyncio.sleep(0.5)
            return await self.async_set_discharge(power_w)
        elif action == "HOLD":
            # Legacy HOLD: Mode 1 + laddning 0 W + urladdning 0 W = batteriet står still
            await self._api.async_set_operating_mode(1)
            await asyncio.sleep(0.5)
            return await self.async_set_idle()
        elif action == "IDLE":
            # Legacy IDLE: Växla tillbaka till Mode 2 (Self-Consumption)
            return await self._api.async_set_operating_mode(2)
    async def get_virtual_load(self) -> float | None:
        if not self._is_data_fresh():
            return None
        data = self.coordinator.data
        if data and "Consumption_W" in data and "Production_W" in data:
            try:
                return float(data["Consumption_W"]) - float(data["Production_W"])
            except (ValueError, TypeError):
                pass
        return None

    async def get_solar_power(self) -> float | None:
        """Hämtar solproduktion i Watt."""
        if not self._is_data_fresh():
            return None
        data = self.coordinator.data
        if data and "Production_W" in data:
            try:
                return float(data["Production_W"])
            except (ValueError, TypeError):
                pass
        return None

    @staticmethod
    def _seconds_to_hours(raw_seconds, *, max_hours: float | None = None) -> float | None:
        """Omvandlar sekunder till timmar (avrundat till 2 decimaler) med strikt fail-safe."""
        if raw_seconds is None or isinstance(raw_seconds, bool):
            return None
        try:
            seconds_f = float(raw_seconds)
        except (ValueError, TypeError):
            return None
        if not math.isfinite(seconds_f) or seconds_f < 0.0:
            return None
        hours = round(seconds_f / 3600.0, 2)
        if not math.isfinite(hours) or hours < 0.0:
            return None
        if max_hours is not None and hours >= max_hours:
            return None
        return hours

    async def get_full_charge_timers(self) -> dict[str, float | None]:
        """Hämtar både hours_since_full_charge och hours_until_full_charge via ett /api/v2/latestdata-anrop."""
        try:
            if asyncio.iscoroutinefunction(getattr(self._api, "async_get_full_charge_timers", None)):
                seconds_since, seconds_until = await self._api.async_get_full_charge_timers()
            elif asyncio.iscoroutinefunction(
                getattr(self._api, "async_get_seconds_since_full_charge", None)
            ):
                seconds_since = await self._api.async_get_seconds_since_full_charge()
                seconds_until = None
            else:
                return {"hours_since_full_charge": None, "hours_until_full_charge": None}

            return {
                "hours_since_full_charge": self._seconds_to_hours(seconds_since),
                "hours_until_full_charge": self._seconds_to_hours(
                    seconds_until, max_hours=10000.0
                ),
            }
        except Exception as err:
            _LOGGER.debug("Kunde inte hämta full_charge_timers från Sonnen: %s", err)
            return {"hours_since_full_charge": None, "hours_until_full_charge": None}

    async def get_hours_since_full_charge(self) -> float | None:
        """Hämtar timmar sedan senaste fulladdning via /api/v2/latestdata (endast vid /signal)."""
        try:
            seconds = await self._api.async_get_seconds_since_full_charge()
            return self._seconds_to_hours(seconds)
        except Exception as err:
            _LOGGER.debug("Kunde inte hämta hours_since_full_charge från Sonnen: %s", err)
            return None

    async def get_battery_power(self) -> float | None:
        if not self._is_data_fresh():
            return None
        data = self.coordinator.data
        if data and "Pac_total_W" in data:
            try:
                return float(data["Pac_total_W"])
            except (ValueError, TypeError):
                pass
        return None

    async def get_grid_power(self) -> float | None:
        if not self._is_data_fresh():
            return None
        data = self.coordinator.data
        if data and "GridFeedIn_W" in data:
            # Sonnen: Positiv = Export. PeakGuard förväntar sig Negativ = Export.
            try:
                return -float(data["GridFeedIn_W"])
            except (ValueError, TypeError):
                pass
        return None

    async def get_status_text(self) -> str | None:
        if not self._is_data_fresh():
            return None
        data = self.coordinator.data
        if data and "SystemStatus" in data:
            return str(data["SystemStatus"])
        return None

    async def is_offgrid(self) -> bool:
        """Kollar offgrid-status för Sonnen."""
        if self._is_data_fresh():
            data = self.coordinator.data
            if data and "SystemStatus" in data:
                system_status = data.get("SystemStatus")
                if system_status and str(system_status).strip().lower() != "ongrid":
                    return True

        # Fallback to generic offgrid sensor logic
        return await super().is_offgrid()
