"""Button platform for the fleetq integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FleetqDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

# Job statuses considered "active" for a printer (i.e. controllable).
_ACTIVE_JOB_STATES = {"printing", "assigned", "paused"}

# (action, label, icon) definitions for the three control buttons.
_ACTIONS: tuple[tuple[str, str, str], ...] = (
    ("pause", "Pause", "mdi:pause"),
    ("resume", "Resume", "mdi:play"),
    ("stop", "Stop", "mdi:stop"),
)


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
    """Set up fleetq control buttons from a config entry."""
    coordinator: FleetqDataUpdateCoordinator = entry.runtime_data

    entities: list[ButtonEntity] = []
    for printer in coordinator.data.get("printers", []):
        for action, label, icon in _ACTIONS:
            entities.append(
                FleetqPrinterButton(
                    coordinator,
                    entry.entry_id,
                    printer["id"],
                    printer.get("name", printer["id"]),
                    action,
                    label,
                    icon,
                    connect=False,
                )
            )
    for printer in coordinator.data.get("connect_printers", []):
        for action, label, icon in _ACTIONS:
            entities.append(
                FleetqPrinterButton(
                    coordinator,
                    entry.entry_id,
                    printer["id"],
                    printer.get("name", printer["id"]),
                    action,
                    label,
                    icon,
                    connect=True,
                )
            )

    async_add_entities(entities)


class FleetqPrinterButton(
    CoordinatorEntity[FleetqDataUpdateCoordinator], ButtonEntity
):
    """A pause/resume/stop button acting on a printer's active job."""

    def __init__(
        self,
        coordinator: FleetqDataUpdateCoordinator,
        entry_id: str,
        printer_id: Any,
        printer_name: Any,
        action: str,
        label: str,
        icon: str,
        connect: bool,
    ) -> None:
        """Initialize the control button."""
        super().__init__(coordinator)
        self._printer_id = printer_id
        self._action = action
        self._connect = connect
        self._attr_icon = icon
        kind = "connect" if connect else "printer"
        self._attr_unique_id = f"fleetq_{kind}_{printer_id}_{action}"
        self._attr_name = f"fleetq {kind} {printer_name} {label}"
        self._attr_device_info = _device_info(entry_id)

    def _find_active_job_id(self) -> Any | None:
        """Find the id of this printer's active (controllable) job."""
        id_field = (
            "assigned_connect_printer_id"
            if self._connect
            else "assigned_printer_id"
        )
        for job in self.coordinator.data.get("jobs", []):
            if (
                job.get(id_field) == self._printer_id
                and job.get("status") in _ACTIVE_JOB_STATES
            ):
                return job.get("id")
        return None

    async def async_press(self) -> None:
        """Handle the button press."""
        job_id = self._find_active_job_id()
        if job_id is None:
            _LOGGER.warning(
                "No active job for printer %s; ignoring %s",
                self._printer_id,
                self._action,
            )
            return
        await self.coordinator.async_job_action(job_id, self._action)
