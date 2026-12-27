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

"""Gemensamma hjälpfunktioner för DeviceRegistry."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr


def get_related_device_ids(hass: HomeAssistant, device_id: str) -> set[str]:
    """Returnerar alla enhets-ID:n som delar config entry med device_id (inklusive device_id)."""
    registry = dr.async_get(hass)
    related = {device_id}
    device = registry.async_get(device_id)
    if not device:
        return related
    for entry_id in device.config_entries:
        related.update(dev.id for dev in registry.devices.values() if entry_id in dev.config_entries)
    return related
