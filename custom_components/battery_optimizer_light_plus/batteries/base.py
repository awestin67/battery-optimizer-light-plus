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

from abc import ABC, abstractmethod

class BatteryApi(ABC):
    """Gemensamt gränssnitt för alla batterityper i Optimizer Light."""

    @property
    def software_version(self) -> str | None:
        """Firmware-version för batteriet/invertern om tillgänglig."""
        return None

    @property
    def is_modern_ems(self) -> bool:
        """Indikerar om batteriet använder modernt EMS med site power limits."""
        return False

    @property
    def supports_bess_export_limit(self) -> bool:
        """Fail-closed (ADR-043): True först när site limits verifierats mot batteriet."""
        return False

    @property
    def provides_virtual_load_sensor(self) -> bool:
        """True om adaptern själv skapar en virtuell last-sensor (ersätter den generiska)."""
        return False

    def get_extra_entities(self, platform: str, main_coordinator) -> list:
        """Batterispecifika HA-entiteter för en plattform ('sensor', 'switch', ...).

        Överlagras av adaptrar som exponerar egna entiteter (t.ex. Sonnen),
        så att plattformsfilerna i integrationens rot hålls batteri-agnostiska.
        """
        return []

    def set_passive_mode(self, passive: bool) -> None:
        """Notifierar batteriadaptern när integrationen växlar mellan ACTIVE och PASSIVE mode."""
        return None

    def get_inverter_health(self) -> tuple[bool, str | None]:
        """Returnerar (is_online, error_message) för lokal växelriktarkommunikation (ADR-053).

        Adaptrar med direkt lokal kommunikation (t.ex. Sonnen) kan överlagra denna
        metod för att rapportera anslutningsfel eller inaktuell/cachad telemetri.
        """
        return True, None

    @abstractmethod
    async def get_current_soc(self) -> float | None:
        """Hämtar aktuell SoC (State of Charge)."""
        pass

    async def get_house_consumption(self) -> float | None:
        """Returnerar husets rena förbrukning i Watt om det stöds direkt av API:et."""
        return None

    async def get_solar_power(self) -> float | None:
        """Hämtar solproduktion i Watt om det stöds av batteriadaptern."""
        return None

    async def get_hours_since_full_charge(self) -> float | None:
        """Hämtar antal timmar sedan senaste fulladdning/cellbalansering om det stöds."""
        return None

    async def get_full_charge_timers(self) -> dict[str, float | None]:
        """Hämtar BMS-räknare för fulladdning (hours_since_full_charge, hours_until_full_charge)."""
        return {
            "hours_since_full_charge": None,
            "hours_until_full_charge": None,
        }

    @abstractmethod
    async def apply_action(
        self, action: str, target_kw: float = 0.0, site_limits: dict | None = None, **kwargs
    ):
        """
        Verkställer ett beslut från molnet eller lokalt.
        action: 'CHARGE', 'DISCHARGE', 'HOLD', 'IDLE'
        target_kw: Måleffekt i kW (t.ex. 5.0 för 5000W).
        site_limits: Valfria hårdvarubegränsningar (SunSpec/IEC Site Limits för BESS & GCP).
        """
        pass

    async def is_offgrid(self) -> bool:
        """Standardmetod för att kolla offgrid-status via den konfigurerade sensorn."""
        hass = getattr(self, "_hass", getattr(self, "hass", None))
        offgrid_sensor = getattr(self, "_offgrid_sensor", None)
        if hass and offgrid_sensor:
            state = hass.states.get(offgrid_sensor)
            if state and state.state not in ["unknown", "unavailable"]:
                val = state.state.lower()
                if val in ["on", "true", "1", "yes", "offgrid", "backup", "sant", "på"]:
                    return True
        return False

    # --- Bekvämlighetsmetoder för PeakGuard och Tjänster ---
    # Du behöver inte skriva över dessa i dina batteriklasser,
    # de dirigerar automatiskt vidare till apply_action!
    async def force_charge(self, power_w: int):
        await self.apply_action("CHARGE", power_w / 1000.0)

    async def force_discharge(self, power_w: int):
        await self.apply_action("DISCHARGE", power_w / 1000.0)

    async def hold(self):
        await self.apply_action("HOLD", 0.0)

    async def set_auto_mode(self):
        await self.apply_action("IDLE", 0.0)


def get_battery_extra_entities(coordinator, platform: str) -> list:
    """Hämtar batterispecifika entiteter för en plattform från coordinatorns batteriadapter."""
    battery_api = getattr(coordinator, "battery_api", None)
    getter = getattr(battery_api, "get_extra_entities", None)
    if not callable(getter):
        return []
    result = getter(platform, coordinator)
    return list(result) if isinstance(result, (list, tuple)) else []
