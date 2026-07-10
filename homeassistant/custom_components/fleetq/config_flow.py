"""Config flow for the fleetq integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_URL, DEFAULT_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL, default=DEFAULT_URL): str,
    }
)


class FleetqConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for fleetq."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            url = user_input[CONF_URL].rstrip("/")
            try:
                await self._async_validate(url)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001 - surface any unexpected error cleanly
                _LOGGER.exception("Unexpected error validating fleetq server")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(url)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=url, data={CONF_URL: url}
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def _async_validate(self, url: str) -> None:
        """Validate that the fleetq server is reachable and healthy."""
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{url}/api/health",
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise CannotConnect from err

        if not isinstance(data, dict) or data.get("status") != "ok":
            raise CannotConnect


class CannotConnect(Exception):
    """Error to indicate we cannot connect to the fleetq server."""
