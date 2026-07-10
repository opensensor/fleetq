"""Sensor platform for the fleetq integration."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FleetqDataUpdateCoordinator

# States that count as "not online" for the printers-online aggregate.
_OFFLINE_STATES = {"offline", "unknown"}


def _device_info(entry_id: str) -> DeviceInfo:
    """Return the shared device for all fleetq entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry_id)},
        name="fleetq",
        manufacturer="fleetq",
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up fleetq sensors from a config entry."""
    coordinator: FleetqDataUpdateCoordinator = entry.runtime_data

    entities: list[SensorEntity] = [
        FleetqAggregateSensor(
            coordinator,
            entry.entry_id,
            key="pending_jobs",
            name="fleetq pending jobs",
            icon="mdi:tray-full",
            value_fn=lambda data: sum(
                1 for job in data["jobs"] if job.get("status") == "pending"
            ),
        ),
        FleetqAggregateSensor(
            coordinator,
            entry.entry_id,
            key="active_prints",
            name="fleetq active prints",
            icon="mdi:printer-3d-nozzle",
            value_fn=lambda data: sum(
                1 for job in data["jobs"] if job.get("status") == "printing"
            ),
        ),
        FleetqAggregateSensor(
            coordinator,
            entry.entry_id,
            key="printers_online",
            name="fleetq printers online",
            icon="mdi:printer-3d",
            value_fn=_count_printers_online,
        ),
    ]

    # Per-printer sensors are created from the initial snapshot. Newly-added
    # printers require a reload of the integration to appear.
    for printer in coordinator.data.get("printers", []):
        entities.append(
            FleetqPrinterSensor(coordinator, entry.entry_id, printer["id"])
        )
    for printer in coordinator.data.get("connect_printers", []):
        entities.append(
            FleetqConnectPrinterSensor(coordinator, entry.entry_id, printer["id"])
        )

    async_add_entities(entities)


def _count_printers_online(data: dict[str, Any]) -> int:
    """Count pull and connect printers that are not offline/unknown."""
    count = 0
    for printer in data.get("printers", []):
        if printer.get("last_state") not in _OFFLINE_STATES:
            count += 1
    for printer in data.get("connect_printers", []):
        if printer.get("last_state") not in _OFFLINE_STATES:
            count += 1
    return count


class FleetqAggregateSensor(
    CoordinatorEntity[FleetqDataUpdateCoordinator], SensorEntity
):
    """A numeric aggregate sensor computed from coordinator data."""

    _attr_has_entity_name = False
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: FleetqDataUpdateCoordinator,
        entry_id: str,
        key: str,
        name: str,
        icon: str,
        value_fn: Callable[[dict[str, Any]], int],
    ) -> None:
        """Initialize the aggregate sensor."""
        super().__init__(coordinator)
        self._value_fn = value_fn
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"fleetq_{key}"
        self._attr_device_info = _device_info(entry_id)

    @property
    def native_value(self) -> int:
        """Return the computed aggregate value."""
        return self._value_fn(self.coordinator.data)


class FleetqPrinterSensor(
    CoordinatorEntity[FleetqDataUpdateCoordinator], SensorEntity
):
    """State sensor for a single pull-mode (PrusaLink) printer."""

    _attr_icon = "mdi:printer-3d"

    def __init__(
        self,
        coordinator: FleetqDataUpdateCoordinator,
        entry_id: str,
        printer_id: Any,
    ) -> None:
        """Initialize the printer sensor."""
        super().__init__(coordinator)
        self._printer_id = printer_id
        self._attr_unique_id = f"fleetq_printer_{printer_id}"
        self._attr_device_info = _device_info(entry_id)
        printer = self._printer or {}
        self._attr_name = f"fleetq printer {printer.get('name', printer_id)}"

    @property
    def _printer(self) -> dict[str, Any] | None:
        """Return the current data for this printer."""
        for printer in self.coordinator.data.get("printers", []):
            if printer.get("id") == self._printer_id:
                return printer
        return None

    @property
    def native_value(self) -> str | None:
        """Return the printer's last known state."""
        printer = self._printer
        return printer.get("last_state") if printer else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional printer attributes."""
        printer = self._printer or {}
        return {
            "name": printer.get("name"),
            "nozzle_diameter": printer.get("nozzle_diameter"),
            "material": printer.get("material"),
            "last_seen": printer.get("last_seen"),
            "last_error": printer.get("last_error"),
        }


class FleetqConnectPrinterSensor(
    CoordinatorEntity[FleetqDataUpdateCoordinator], SensorEntity
):
    """State sensor for a single push-mode (connect) printer."""

    _attr_icon = "mdi:printer-3d"

    def __init__(
        self,
        coordinator: FleetqDataUpdateCoordinator,
        entry_id: str,
        printer_id: Any,
    ) -> None:
        """Initialize the connect printer sensor."""
        super().__init__(coordinator)
        self._printer_id = printer_id
        self._attr_unique_id = f"fleetq_connect_{printer_id}"
        self._attr_device_info = _device_info(entry_id)
        printer = self._printer or {}
        self._attr_name = f"fleetq connect {printer.get('name', printer_id)}"

    @property
    def _printer(self) -> dict[str, Any] | None:
        """Return the current data for this connect printer."""
        for printer in self.coordinator.data.get("connect_printers", []):
            if printer.get("id") == self._printer_id:
                return printer
        return None

    @property
    def native_value(self) -> str | None:
        """Return the connect printer's last known state."""
        printer = self._printer
        return printer.get("last_state") if printer else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional connect printer attributes."""
        printer = self._printer or {}
        return {
            "name": printer.get("name"),
            "nozzle_diameter": printer.get("nozzle_diameter"),
            "material": printer.get("material"),
            "last_seen": printer.get("last_seen"),
            "last_error": printer.get("last_error"),
            "active_job_id": printer.get("active_job_id"),
        }
