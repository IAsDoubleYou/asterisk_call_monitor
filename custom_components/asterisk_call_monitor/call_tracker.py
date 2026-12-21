"""Pure call-state classification logic for Asterisk AMI events.

Kept free of Home Assistant and pyst2 imports on purpose, so the event
classification - the part most worth getting right - can be unit tested
without a real AMI connection or the Home Assistant test harness. Ported from
a proven production script (phone-monitor.py) that tracked every channel
independently; simplified to one slot per call direction, since this
household never has more than one call of each kind active at a time.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
import time

from .const import (
    CAUSE_NO_ANSWER,
    CAUSE_USER_BUSY,
    STATUS_ANSWERED,
    STATUS_BUSY,
    STATUS_DIALING,
    STATUS_ENDED,
    STATUS_IDLE,
    STATUS_NO_ANSWER,
    STATUS_REJECTED,
    STATUS_RINGING,
)


@dataclass(frozen=True)
class CallState:
    """The current state of one direction's call slot."""

    status: str = STATUS_IDLE
    phonenumber: str | None = None
    channel: str | None = None
    started_at: float | None = None
    updated_at: float | None = None
    cause: str | None = None
    cause_text: str | None = None

    @property
    def is_active(self) -> bool:
        """Return whether a call is currently tracked in this slot."""
        return self.status != STATUS_IDLE


_IDLE = CallState()

# A call in one of these statuses has not reached a final outcome yet, so
# going quiet for too long in one of them - not merely being old - is what
# marks it as stuck (a missed Hangup event), not just "finished a while ago".
_IN_PROGRESS_STATUSES = (STATUS_RINGING, STATUS_DIALING, STATUS_ANSWERED)


def _clean_destination(raw: str) -> str:
    """Strip a Dial-style channel string down to the bare number.

    A Dialstring/AppData value looks like "SIP/trunk/0031612345678,60,g" or
    "PJSIP/0031612345678@trunk"; only the number itself is kept.
    """
    destination = raw
    if "/" in destination:
        destination = destination.split("/")[-1]
    if "@" in destination:
        destination = destination.split("@")[0]
    if "," in destination:
        destination = destination.split(",")[0]
    return destination


class CallTracker:
    """Classify AMI events into at most one active incoming and outgoing call."""

    def __init__(
        self,
        excluded_extensions: list[str],
        min_external_digits: int,
        now: Callable[[], float] = time.time,
    ) -> None:
        """Store the settings that tell an internal extension from a real caller."""
        self._excluded_extensions = set(excluded_extensions)
        self._min_external_digits = min_external_digits
        self._now = now
        self.incoming: CallState = _IDLE
        self.outgoing: CallState = _IDLE
        # Channels seen in a Newexten fallback (bare-digit extension) match,
        # waiting to see whether a following Dial event supplies a cleaner
        # destination before they are confirmed as an outgoing call.
        self._pending_outgoing: dict[str, str] = {}

    def handle_newchannel(self, event: dict) -> bool:
        """Treat a ringing channel from a real caller as a new incoming call."""
        if event.get("ChannelStateDesc") != "Ring":
            return False

        caller_id = event.get("CallerIDNum", "")
        if caller_id in self._excluded_extensions:
            return False

        now = self._now()
        self.incoming = CallState(
            status=STATUS_RINGING,
            phonenumber=caller_id or None,
            channel=event.get("Channel", ""),
            started_at=now,
            updated_at=now,
        )
        return True

    def handle_newexten(self, event: dict) -> bool:
        """Look for the start of an outgoing call in a dialplan step.

        A Dial application with a destination registers the call right away.
        A bare-digit extension only registers a pending match: the caller
        should give a following Dial event a short window to supply a
        cleaner destination via confirm_pending_outgoing.

        Only trusted for a channel that belongs to one of the household's
        own extensions (see _channel_extension): an incoming call's own
        dialplan traversal produces Newexten steps too, e.g. one whose
        Extension is the DID that was dialed - a long digit string that
        would otherwise satisfy the bare-digit fallback below just as well
        as a real outgoing call would, and get registered as one.
        """
        channel = event.get("Channel", "")
        if self._channel_extension(channel) not in self._excluded_extensions:
            return False

        application = event.get("Application", "")
        app_data = event.get("AppData", "")

        if application == "Dial" and app_data and "/" in app_data:
            return self._start_outgoing(channel, _clean_destination(app_data))

        extension = event.get("Extension", "")
        if extension.isdigit() and len(extension) >= self._min_external_digits:
            self._pending_outgoing[channel] = extension

        return False

    def confirm_pending_outgoing(self, channel: str) -> bool:
        """Register a Newexten fallback match no Dial event has since covered."""
        extension = self._pending_outgoing.pop(channel, None)
        if extension is None or self.outgoing.channel == channel:
            return False
        return self._start_outgoing(channel, extension)

    def handle_dial(self, event: dict) -> bool:
        """Register the outgoing call a Dial event usually names most cleanly.

        Same channel-ownership check as handle_newexten, and for the same
        reason: a Dial event is not unique to a call this household placed.
        """
        channel = event.get("Channel", "")
        if self._channel_extension(channel) not in self._excluded_extensions:
            return False

        destination = (
            event.get("Dialstring")
            or event.get("DestCallerIDNum")
            or event.get("Destination")
            or self._pending_outgoing.get(channel)
        )
        if not destination:
            return False

        return self._start_outgoing(channel, _clean_destination(destination))

    @staticmethod
    def _channel_extension(channel: str) -> str:
        """Return the extension/peer portion of a channel string.

        "PJSIP/100-000000a4" -> "100". An anonymous or trunk channel (e.g.
        "PJSIP/anonymous-000000a6", "PJSIP/trunk-000000a5") never matches a
        real extension, which is exactly the point: only a channel that is
        actually one of the household's own extensions can be trusted as
        the source of an outgoing call.
        """
        after_slash = channel.rsplit("/", maxsplit=1)[-1] if "/" in channel else channel
        return after_slash.split("-")[0]

    def _start_outgoing(self, channel: str, destination: str) -> bool:
        """Start (or refine) the tracked outgoing call, unless one is already active.

        A Dial/Newexten event unrelated to the channel already being tracked
        is treated as noise rather than a second call: this household never
        places two outgoing calls at once, but FreePBX's own dialplan can
        still emit an extra Dial event for an unrelated channel (a macro or
        Local-channel hop it uses internally), which would otherwise clobber
        the real destination with something like the dialing extension
        itself. A hangup-final status (ended/rejected/busy/no_answer) does
        not count as "already active" here, so a new call can start right
        after the previous one finished, without waiting for prune_stale.

        A destination that is itself one of the household's own extensions
        is rejected outright: it is never a real outgoing call, but a false
        positive most commonly seen when an *incoming* call's own dialplan
        rings a handset via a Dial() application step (e.g. "PJSIP/100,20"),
        which matches the exact same "Application: Dial" pattern this uses
        to detect a real outbound call.
        """
        if destination in self._excluded_extensions:
            return False

        in_progress = self.outgoing.status in (STATUS_DIALING, STATUS_ANSWERED)
        if in_progress and not self._channel_related(self.outgoing.channel, channel):
            return False

        self._pending_outgoing.pop(channel, None)
        now = self._now()
        self.outgoing = CallState(
            status=STATUS_DIALING,
            phonenumber=destination,
            channel=channel,
            started_at=now,
            updated_at=now,
        )
        return True

    def handle_answered(self, event: dict) -> tuple[bool, bool]:
        """Mark the matching call answered on a BridgeEnter/DialAnswer event."""
        channel = event.get("Channel", "")
        unique_id = event.get("Uniqueid", "")
        dest_channel = event.get("DestChannel", "")

        incoming_changed = False
        outgoing_changed = False

        if self.incoming.is_active and self._matches(
            self.incoming.channel, channel, unique_id
        ):
            self.incoming = replace(
                self.incoming, status=STATUS_ANSWERED, updated_at=self._now()
            )
            incoming_changed = True

        if self.outgoing.is_active and self._matches(
            self.outgoing.channel, channel, unique_id, dest_channel
        ):
            self.outgoing = replace(
                self.outgoing, status=STATUS_ANSWERED, updated_at=self._now()
            )
            outgoing_changed = True

        return incoming_changed, outgoing_changed

    def handle_hangup(self, event: dict) -> tuple[bool, bool]:
        """Close out the matching call with a final status on a Hangup event."""
        channel = event.get("Channel", "")
        cause = event.get("Cause", "")
        cause_text = event.get("Cause-txt", "")
        status = self._hangup_status(cause)

        incoming_changed = self._close_if_matching(
            "incoming", channel, status, cause, cause_text
        )
        outgoing_changed = self._close_if_matching(
            "outgoing", channel, status, cause, cause_text
        )
        self._pending_outgoing.pop(channel, None)
        return incoming_changed, outgoing_changed

    def _close_if_matching(
        self, direction: str, channel: str, status: str, cause: str, cause_text: str
    ) -> bool:
        current: CallState = getattr(self, direction)
        if not current.is_active or not self._channel_related(current.channel, channel):
            return False

        # A call that never got past ringing/dialing is rejected rather than
        # "ended": that status is reserved for one that was answered first.
        was_ringing = current.status in (STATUS_RINGING, STATUS_DIALING)
        final_status = (
            STATUS_REJECTED if status == STATUS_ENDED and was_ringing else status
        )

        setattr(
            self,
            direction,
            replace(
                current,
                status=final_status,
                cause=cause,
                cause_text=cause_text,
                updated_at=self._now(),
            ),
        )
        return True

    @staticmethod
    def _hangup_status(cause: str) -> str:
        if cause == CAUSE_USER_BUSY:
            return STATUS_BUSY
        if cause == CAUSE_NO_ANSWER:
            return STATUS_NO_ANSWER
        return STATUS_ENDED

    @staticmethod
    def _matches(tracked_channel: str | None, *candidates: str) -> bool:
        if not tracked_channel:
            return False
        return any(
            candidate
            and (
                candidate == tracked_channel
                or candidate in tracked_channel
                or tracked_channel in candidate
            )
            for candidate in candidates
        )

    @staticmethod
    def _channel_related(tracked_channel: str | None, channel: str) -> bool:
        if not tracked_channel or not channel:
            return False
        return (
            tracked_channel == channel
            or channel.startswith(tracked_channel)
            or tracked_channel.startswith(channel)
        )

    def prune_stale(self, max_age: float) -> tuple[bool, bool]:
        """Clear a call slot that is stuck ringing/dialing/answered for too long.

        Only a call that never reached a final status is pruned here - the
        household's own equipment can miss a Hangup event, and this is what
        recovers from that. A call that already ended (ended, rejected, busy
        or no_answer) is left showing indefinitely as the last known call
        for that direction, exactly like the retained MQTT topic the
        production script this integration replaced kept doing: it is not
        "stuck", there is just nothing newer yet.
        """
        now = self._now()
        incoming_changed = False
        outgoing_changed = False

        if (
            self.incoming.status in _IN_PROGRESS_STATUSES
            and self.incoming.updated_at is not None
            and now - self.incoming.updated_at > max_age
        ):
            self.incoming = _IDLE
            incoming_changed = True

        if (
            self.outgoing.status in _IN_PROGRESS_STATUSES
            and self.outgoing.updated_at is not None
            and now - self.outgoing.updated_at > max_age
        ):
            self.outgoing = _IDLE
            outgoing_changed = True

        return incoming_changed, outgoing_changed

    def end_active_calls(self) -> tuple[bool, bool]:
        """End every call still ringing/dialing/answered, as if it had hung up.

        The way out when a Hangup event was missed and a call shows as in
        progress although it is long over. The call keeps its number and
        becomes "ended", so it still shows as the last call; its channel is
        forgotten, so a late event of the dead channel cannot touch the next
        call.
        """
        now = self._now()
        incoming_changed = False
        outgoing_changed = False

        if self.incoming.status in _IN_PROGRESS_STATUSES:
            self.incoming = replace(
                self.incoming, status=STATUS_ENDED, channel=None, updated_at=now
            )
            incoming_changed = True

        if self.outgoing.status in _IN_PROGRESS_STATUSES:
            self.outgoing = replace(
                self.outgoing, status=STATUS_ENDED, channel=None, updated_at=now
            )
            outgoing_changed = True

        self._pending_outgoing.clear()
        return incoming_changed, outgoing_changed

    def restore(self, direction: str, call_state: CallState) -> None:
        """Restore a call slot from its state before a Home Assistant restart.

        Only takes effect while the slot is still idle, so a real AMI event
        that already arrived during startup is never overwritten by stale
        data. The channel id is dropped: it identified a channel in a
        previous Asterisk session and could coincidentally collide with a
        real one now, causing a false match in _matches/_channel_related.
        """
        if getattr(self, direction).is_active:
            return
        setattr(self, direction, replace(call_state, channel=None))
