"""Tests for the reset_calls service."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from .conftest import make_entry, setup_entry
from .test_sensor import (
    INCOMING_SENSOR,
    LAST_CALL_SENSOR,
    OUTGOING_SENSOR,
    _dial,
    _ring,
)
from custom_components.asterisk_call_monitor.const import DOMAIN, SERVICE_RESET_CALLS


async def test_reset_ends_a_call_that_is_stuck_ringing(
    hass: HomeAssistant, mock_ami
) -> None:
    """A call that never got its Hangup becomes ended and keeps its number."""
    entry = make_entry()
    await setup_entry(hass, entry)
    await _ring(hass, entry.runtime_data, "0201234567")
    assert hass.states.get(INCOMING_SENSOR).state == "ringing"

    await hass.services.async_call(DOMAIN, SERVICE_RESET_CALLS, blocking=True)
    await hass.async_block_till_done()

    state = hass.states.get(INCOMING_SENSOR)
    assert state.state == "ended"
    assert state.attributes["phonenumber"] == "0201234567"
    assert hass.states.get(LAST_CALL_SENSOR).state == "ended"


async def test_reset_ends_both_directions(hass: HomeAssistant, mock_ami) -> None:
    """An incoming and an outgoing call that are both stuck are both ended."""
    entry = make_entry()
    await setup_entry(hass, entry)
    await _ring(hass, entry.runtime_data, "0201234567")
    await _dial(hass, entry.runtime_data, "0031612345678")

    await hass.services.async_call(DOMAIN, SERVICE_RESET_CALLS, blocking=True)
    await hass.async_block_till_done()

    assert hass.states.get(INCOMING_SENSOR).state == "ended"
    assert hass.states.get(OUTGOING_SENSOR).state == "ended"


async def test_reset_leaves_a_finished_call_alone(
    hass: HomeAssistant, mock_ami
) -> None:
    """A call that already has a final status keeps it."""
    entry = make_entry()
    await setup_entry(hass, entry)
    await _ring(hass, entry.runtime_data, "0201234567")
    entry.runtime_data.tracker.handle_hangup(
        {"Channel": "PJSIP/trunk-1", "Cause": "17", "Cause-txt": "User busy"}
    )
    await hass.services.async_call(DOMAIN, SERVICE_RESET_CALLS, blocking=True)
    await hass.async_block_till_done()

    assert entry.runtime_data.tracker.incoming.status == "busy"


async def test_reset_is_harmless_when_idle(hass: HomeAssistant, mock_ami) -> None:
    """With no call at all the sensors stay idle."""
    entry = make_entry()
    await setup_entry(hass, entry)

    await hass.services.async_call(DOMAIN, SERVICE_RESET_CALLS, blocking=True)
    await hass.async_block_till_done()

    assert hass.states.get(INCOMING_SENSOR).state == "idle"
    assert hass.states.get(OUTGOING_SENSOR).state == "idle"


async def test_a_late_hangup_of_the_stuck_channel_does_not_touch_the_next_call(
    hass: HomeAssistant, mock_ami
) -> None:
    """After a reset the old channel is forgotten."""
    entry = make_entry()
    await setup_entry(hass, entry)
    await _ring(hass, entry.runtime_data, "0201234567")
    await hass.services.async_call(DOMAIN, SERVICE_RESET_CALLS, blocking=True)

    tracker = entry.runtime_data.tracker
    assert tracker.handle_hangup({"Channel": "PJSIP/trunk-1", "Cause": "16"}) == (
        False,
        False,
    )
