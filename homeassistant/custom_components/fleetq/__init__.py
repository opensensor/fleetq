"""The fleetq integration."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_URL,
    DOMAIN,
    PLATFORMS,
    SERVICE_APPROVE_CONNECT_PRINTER,
    SERVICE_CANCEL_JOB,
    SERVICE_ENQUEUE,
    SERVICE_JOB_ACTION,
)
from .coordinator import FleetqDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

type FleetqConfigEntry = ConfigEntry[FleetqDataUpdateCoordinator]

ENQUEUE_SCHEMA = vol.Schema(
    {
        vol.Required("path"): cv.string,
        vol.Optional("target_printer_id"): vol.Coerce(int),
        vol.Optional("required_nozzle"): vol.Coerce(float),
        vol.Optional("required_material"): cv.string,
    }
)

JOB_ACTION_SCHEMA = vol.Schema(
    {
        vol.Required("job_id"): vol.Coerce(int),
        vol.Required("action"): vol.In(["pause", "resume", "stop"]),
    }
)

CANCEL_JOB_SCHEMA = vol.Schema(
    {
        vol.Required("job_id"): vol.Coerce(int),
    }
)

APPROVE_CONNECT_PRINTER_SCHEMA = vol.Schema(
    {
        vol.Required("printer_id"): vol.Coerce(int),
        vol.Required("name"): cv.string,
        vol.Optional("nozzle_diameter", default=0.4): vol.Coerce(float),
        vol.Optional("material", default="PLA"): cv.string,
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: FleetqConfigEntry) -> bool:
    """Set up fleetq from a config entry."""
    coordinator = FleetqDataUpdateCoordinator(hass, entry.data[CONF_URL])
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    _async_register_services(hass)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: FleetqConfigEntry) -> bool:
    """Unload a fleetq config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN, None)
            _async_unregister_services(hass)

    return unload_ok


def _get_coordinator(hass: HomeAssistant) -> FleetqDataUpdateCoordinator:
    """Return any loaded coordinator (all share one fleetq server per entry)."""
    entries = hass.data.get(DOMAIN, {})
    if not entries:
        raise HomeAssistantError("fleetq is not configured")
    # Services operate against the single configured fleetq server.
    return next(iter(entries.values()))


def _async_register_services(hass: HomeAssistant) -> None:
    """Register fleetq services (once, guarded against multiple entries)."""
    if hass.services.has_service(DOMAIN, SERVICE_ENQUEUE):
        return

    async def async_enqueue(call: ServiceCall) -> None:
        """Handle the enqueue service call."""
        coordinator = _get_coordinator(hass)
        path = call.data["path"]

        def _read() -> bytes:
            with open(path, "rb") as file:
                return file.read()

        try:
            file_bytes = await hass.async_add_executor_job(_read)
        except OSError as err:
            raise HomeAssistantError(f"Cannot read file {path}: {err}") from err

        filename = path.rsplit("/", 1)[-1]
        try:
            await coordinator.async_enqueue(
                file_bytes,
                filename,
                target_printer_id=call.data.get("target_printer_id"),
                required_nozzle=call.data.get("required_nozzle"),
                required_material=call.data.get("required_material"),
            )
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(f"Failed to enqueue job: {err}") from err

    async def async_job_action(call: ServiceCall) -> None:
        """Handle the job_action service call."""
        coordinator = _get_coordinator(hass)
        try:
            await coordinator.async_job_action(
                call.data["job_id"], call.data["action"]
            )
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(f"Failed to run job action: {err}") from err

    async def async_cancel_job(call: ServiceCall) -> None:
        """Handle the cancel_job service call."""
        coordinator = _get_coordinator(hass)
        try:
            await coordinator.async_cancel_job(call.data["job_id"])
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(f"Failed to cancel job: {err}") from err

    async def async_approve_connect_printer(call: ServiceCall) -> None:
        """Handle the approve_connect_printer service call."""
        coordinator = _get_coordinator(hass)
        try:
            await coordinator.async_approve_connect_printer(
                call.data["printer_id"],
                call.data["name"],
                nozzle_diameter=call.data["nozzle_diameter"],
                material=call.data["material"],
            )
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(
                f"Failed to approve connect printer: {err}"
            ) from err

    hass.services.async_register(
        DOMAIN, SERVICE_ENQUEUE, async_enqueue, schema=ENQUEUE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_JOB_ACTION, async_job_action, schema=JOB_ACTION_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CANCEL_JOB, async_cancel_job, schema=CANCEL_JOB_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_APPROVE_CONNECT_PRINTER,
        async_approve_connect_printer,
        schema=APPROVE_CONNECT_PRINTER_SCHEMA,
    )


def _async_unregister_services(hass: HomeAssistant) -> None:
    """Remove fleetq services when the last entry is unloaded."""
    for service in (
        SERVICE_ENQUEUE,
        SERVICE_JOB_ACTION,
        SERVICE_CANCEL_JOB,
        SERVICE_APPROVE_CONNECT_PRINTER,
    ):
        hass.services.async_remove(DOMAIN, service)
