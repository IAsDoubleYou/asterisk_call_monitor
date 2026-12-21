"""The Asterisk Call Monitor integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .ami import AmiConnection, AsteriskAuthError, AsteriskConnectionError
from .call_tracker import CallTracker
from .const import (
    CONF_COUNTRY,
    CONF_EXCLUDED_EXTENSIONS,
    CONF_MIN_EXTERNAL_DIGITS,
    DEFAULT_EXCLUDED_EXTENSIONS,
    DEFAULT_MIN_EXTERNAL_DIGITS,
    DOMAIN,
    SERVICE_RESET_CALLS,
)
from .phone import warm_up

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [Platform.SENSOR]

type AsteriskCallMonitorConfigEntry = ConfigEntry[AmiConnection]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the services of the integration."""

    async def _async_reset_calls(call: ServiceCall) -> None:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            entry.runtime_data.reset_calls()

    hass.services.async_register(DOMAIN, SERVICE_RESET_CALLS, _async_reset_calls)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: AsteriskCallMonitorConfigEntry
) -> bool:
    """Set up Asterisk Call Monitor from a config entry."""
    options = entry.options
    tracker = CallTracker(
        excluded_extensions=options.get(
            CONF_EXCLUDED_EXTENSIONS, DEFAULT_EXCLUDED_EXTENSIONS
        ),
        min_external_digits=options.get(
            CONF_MIN_EXTERNAL_DIGITS, DEFAULT_MIN_EXTERNAL_DIGITS
        ),
    )
    connection = AmiConnection(hass, dict(entry.data), tracker)

    # Reading the metadata of a country is blocking I/O the first time it is
    # needed, which would otherwise happen on the event loop at the first call.
    await hass.async_add_executor_job(
        warm_up, options.get(CONF_COUNTRY) or hass.config.country
    )

    try:
        await connection.async_connect()
    except AsteriskAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except AsteriskConnectionError as err:
        raise ConfigEntryNotReady(str(err)) from err

    entry.runtime_data = connection
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: AsteriskCallMonitorConfigEntry
) -> bool:
    """Unload a config entry and close its AMI connection."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_close()
    return unloaded


async def _async_reload_entry(
    hass: HomeAssistant, entry: AsteriskCallMonitorConfigEntry
) -> None:
    """Reload the entry after its options changed."""
    await hass.config_entries.async_reload(entry.entry_id)
