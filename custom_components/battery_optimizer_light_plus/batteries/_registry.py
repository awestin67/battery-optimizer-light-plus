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
