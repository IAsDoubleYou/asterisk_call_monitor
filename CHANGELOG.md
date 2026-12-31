# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Requirement: `phonenumbers` 9.0.46 (was 9.0.42), for up to date phone number metadata.

## [0.7.0] - 2026-12-21

### Added

- **`asterisk_call_monitor.reset_calls` service**, to end a call that still shows as ringing, dialing or answered because its hangup was missed. The calls become `ended` and keep their numbers; calls that already finished are left alone. Without it, a stuck call clears itself after an hour.

## [0.6.0] - 2026-10-29

### Added

- **Uniform phone number attributes.** Every call sensor now also has `phonenumber_national` (digits only, for example `0123456789`) and `phonenumber_international` (E.164, for example `+31123456789`), calculated from `phonenumber`. FreePBX returns an incoming caller as it received it (usually national) but an outgoing destination as the dialplan sends it to the trunk (usually international, `0031123456789`), which depends on the dialplan; looking a number up therefore only worked for one of the two directions. `phonenumber` itself is unchanged.
- **Country of the phone system** option (Configure), used to read the numbers. It falls back to the country set in Home Assistant. Without a country only an already international number gets its international form; a national number cannot be read, so both attributes stay empty. A number from another country than the phone system's has no national form, and anything that is not a plausible phone number (an internal extension, a short code, `anonymous`) leaves both attributes empty.
- **Reconfigure** for the connection: the host, port, username and password of an existing entry can now be changed from the integration entry's menu, for example after the Asterisk server moved to a new address. The new settings are tested before they are saved, an empty password keeps the current one, and the entry is reloaded with its sensors and their history intact. A generated title follows the new host, a title you chose stays, and an entry cannot be moved onto a server another entry already uses.
- Requirement: `phonenumbers` (parsing and formatting), installed by Home Assistant.

## [0.5.0] - 2026-10-05

### Changed

- **Minimum Home Assistant version is now 2026.3.0**, declared in `hacs.json` (none was declared before). Home Assistant moved to Python 3.14 with that release; the code base now targets Python 3.14 and CI runs on it. HACS refuses to download this version on an older Home Assistant, which stays on the previous release.

## [0.4.6] - 2026-09-30

### Changed

- **A finished call no longer disappears from its sensor an hour after it ended.** The hour-old-call cleanup (`prune_stale`) was meant to recover from a missed `Hangup` event, but applied to every call regardless of status - clearing a normally completed call's number back to `idle` an hour after it ended, including across a restart if that much time had passed since. The retained MQTT topic the production script this integration replaced kept showing the last caller indefinitely; this now matches that. Only a call still ringing/dialing/answered (never reached a final status) is cleared after an hour - a genuinely stuck one.

## [0.4.5] - 2026-09-30

### Added

- Debug-level logging of the restore step every sensor runs on startup, reporting what state (if any) it found recorded before the restart and whether it restored from it. Needed to investigate a report of the restore added in 0.3.0 not bringing back the last call after a restart - none of the existing logging covered this step, since it only covers live AMI events.

## [0.4.4] - 2026-09-29

### Fixed

- An incoming call could still register a bogus outgoing call, now with the dialed DID as the "destination" (showing as unknown once looked up) rather than the household's own extension - v0.4.3 only closed the case where that destination happened to equal a household extension. Root cause, confirmed against real AMI traces: an incoming call's own dialplan traversal produces `Newexten` steps that look just like the ones used to detect a real outgoing call (one whose `Extension` is the dialed DID, a long digit string; one that rings a handset via `Dial()`), just on a channel that is not one of the household's own extensions (an anonymous or trunk channel). Both `Newexten` and `Dial` based outgoing-call detection now only trust a channel that actually belongs to one of the configured **Internal extensions**.

## [0.4.3] - 2026-09-29

### Fixed

- An incoming call could pollute the outgoing sensor with the household's own extension as the "destination" (e.g. `phonenumber: 100`, showing as unknown once looked up), because delivering an incoming call to a handset uses a `Dial()` dialplan step (e.g. `AppData: "PJSIP/100,20,tI"`) matching the exact same pattern used to detect a real outbound call starting. A destination that is itself one of the configured **Internal extensions** is no longer accepted as an outgoing call.

## [0.4.2] - 2026-09-29

### Added

- Debug-level logging of every raw AMI event this integration handles (`Newchannel`, `Newexten`, `Dial`, `Hangup`, `BridgeEnter`/`DialAnswer`, plus a confirmed pending-outgoing match). Enable it under **Settings → System → Logs** or with `logger: logs: custom_components.asterisk_call_monitor: debug`, to see exactly what Asterisk sent while investigating a misclassified call.

## [0.4.1] - 2026-09-28

### Fixed

- An outgoing call's number could be replaced by the dialing extension itself (e.g. showing `sip:100` instead of the actual number called), because the household's own equipment can produce a second, unrelated `Dial`/`Newexten` event during the same call (FreePBX's dialplan routinely uses an internal macro or Local-channel hop for outbound routes) - a real regression from simplifying the original script's per-channel tracking down to one outgoing call slot, which lost the isolation that gave it for free. A Dial/Newexten event for a channel unrelated to the outgoing call already being tracked is now ignored while that call is still ringing or answered, instead of overwriting it; a genuinely new call is still tracked immediately once the previous one has ended.

## [0.4.0] - 2026-09-28

### Changed

- **Breaking:** `started_at` and `updated_at` are now timezone-aware datetimes instead of raw epoch numbers, so they are actually readable wherever Home Assistant displays an attribute and can be used directly with template filters such as `as_local`, without converting them first. A template that used to do arithmetic on these as numbers needs to use `as_local`/`as_timestamp` instead; see the README for an example.

## [0.3.0] - 2026-09-28

### Added

- The incoming, outgoing and last-call sensors now restore their last known call across a Home Assistant restart, instead of resetting to idle with every attribute `null` until the next real event. Restoring never overrides a call already in progress: it only fills an otherwise idle slot.
- A new `updated_at` attribute reports when a call's status last changed (ringing → answered → ended, for example), separate from `started_at` (when the call began).

### Fixed

- A call that had been going on for over an hour (e.g. a long answered call) could be incorrectly cleared back to idle by the hour-old-call cleanup, because that cleanup measured time since the call *started* rather than since it last *changed*. It now uses the same `updated_at` moment the new attribute reports, so a call that is still actively changing is never pruned, and one that has really gone quiet for an hour is cleared regardless of how long it ran before that.

## [0.2.0] - 2026-09-28

### Changed

- **Breaking:** the call-status sensors' state values changed from Dutch words (`bellen`, `kiezen`, `beantwoord`, `afgewezen`, `bezet`, `niet_beantwoord`, `beeindigd`) to stable English ones (`ringing`, `dialing`, `answered`, `rejected`, `busy`, `no_answer`, `ended`). The sensors are now enum sensors (`device_class: enum`) with a `translation_key`, so the UI shows a label translated into the user's language (English or Dutch) while automations compare against the untranslated English value regardless of language. Any automation comparing a sensor's state to one of the old Dutch words needs updating.

## [0.1.1] - 2026-09-27

### Fixed

- A bad AMI login now correctly shows a reauth form to re-enter credentials, instead of crashing with `data_entry_flow.UnknownStep`. Home Assistant automatically starts a reauth flow on `ConfigEntryAuthFailed`, which the config flow did not yet implement; only surfaced once authentication actually failed, so the initial release's tests never hit it.

## [0.1.0] - 2026-09-27

First release. A full rewrite of a local-only, unpublished predecessor, built to replace a proven external script (a systemd-managed Python service parsing raw AMI events and publishing to MQTT) with a native Home Assistant integration.

### Added

- Config flow with a real AMI connection test (host, port, username, password), plus an options flow for which extensions are internal handsets and the minimum digit count for a fallback-detected outgoing number.
- Three push-driven sensors: incoming call, outgoing call, and last call (whichever direction changed most recently, with a `direction` attribute).
- Call classification ported from the proven production script: `Newchannel`/`Newexten`/`Dial` for detecting a new call and its number, `BridgeEnter`/`DialAnswer` for answered calls, and `Hangup` cause-code handling that tells a rejected call, a busy signal, an unanswered call and a normal hangup apart.
- Automatic reconnect on a dropped AMI connection, and pruning of a call that got stuck due to a missed event.
- Test suite (pytest + pytest-homeassistant-custom-component) covering the call-classification logic in isolation, the AMI connection setup, the config/options flow, and the sensors.
