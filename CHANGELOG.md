# Changelog

## 0.11.0-beta.5

- Add experimental Freo Z Ultra manual starts for selected rooms or all rooms,
  one or two passes. Check fresh map, restrictions, active floor, dock, idle
  status and water tanks for mopping. Require matching MQTT 5 replies.
  Freo Mind is not supported on Z Ultra. Verified offline only.

- Keep an idle robot docked when contact switches between `2` and `3`.
  Both codes were observed while docked on Freo YJCC012. Other firmware
  may differ. Missing or invalid contact falls back to normal work status.
  Contact alone does not establish charging. No extra reads or changes to
  cleaning controls or map capture from this display correction. A replayed
  station reading can still be stale. This was simulated, not seen on hardware.
- Separate room mode and task type for plain Z10 `tPQJmoIbEC` vacuum and mop.
- Drop the speculative second pass field for vacuum. No hardware verification.
- Wait through intervening status messages and validate both Z10 subscriptions.
- Prevent overlapping Z10 starts across modes, including during room refresh
  and broker lookup. Preserve the chosen mode. Reject invalid or partial room
  selections, duplicate IDs and stale selections after a map change. Recheck
  the map and room details right before sending a Z10 start.
- Bound MQTT writes and cleanup. Reject malformed Z10 response properties.
  Close the socket even on cancellation.
- Skip broken replies within the deadline. Only confirm a matching reply;
  if the firmware does not echo the ID, the outcome is unknown even if the robot
  moves. Check its status before trying again. No automatic retries.

## 0.11.0-beta.4

- Experimental option B for product `tPQJmoIbEC`, Vacuum mode (2) only: send
  both CleanParam pass-count fields 5 and 6 while retaining mode/task type 2.
- Modes 3–5, other product IDs, Freo Mind and return-to-dock are unchanged.
- Hardware behavior is not yet verified. Stop the test if the robot mops in
  Vacuum mode. Stable rollback: v0.10.1; previous experiment: beta.3.


## 0.11.0-beta.3

- Recognizes the reported Freo Z10 product ID `tPQJmoIbEC` and routes manual
  cleaning modes 2–5 through the existing model-isolated `clean/start_clean`
  command profile.
- Keeps Freo Mind (mode 1) unchanged and explicitly outside this beta test. Its
  exact Z10 payload is not yet verified and is not guessed.
- Preserves the live-tested YJCC012 command path and all recall behavior.

## 0.11.0-beta.2

- Adds privacy-safe debug logging for task routing: product/model ID, action,
  cleaning mode, cached map revision, selected MQTT topic, response behavior,
  and command completion.
- Never logs the device ID, broker address, access token, client UUID, map
  payload, or room-template payload.
- Keeps the beta.1 command behavior unchanged while diagnosing the reported
  Z10 model-ID mismatch and return-to-dock regression.

## 0.11.0-beta.1

- Adds a model-specific `clean/start_clean` command for Freo Z10 product ID
  `OlkUn3oUCu`, using the current map ID, room IDs, and explicit cleaning
  parameters for manual modes 2–5.
- Leaves the live-tested YJCC012 `clean/easy_clean/start` topic and payload
  unchanged.
- Waits for and validates the Z10 start result code instead of reporting success
  immediately after publishing the command.
- For the Z10 profile only, treats a map or room-layout change as a new
  cleaning-plan generation, retries an incomplete Freo Mind plan once, and
  never saves partial templates as valid.
- This beta still needs runtime verification on a physical Freo Z10. Freo Mind
  remains blocked safely if Narwal does not return templates for every new room.

## 0.10.1

- Completes Danish translations for dock buttons, cleaning selectors, selector
  options, and the five known consumable sensors.
- Stops waiting for MQTT acknowledgements that the verified YJCC012 firmware
  does not send for cleaning-start and return-to-dock commands. This removes a
  false `connection lost` error after an otherwise successful room task.
- Clarifies first-time setup: keep the official app open on its map for about
  two minutes so both the saved map and room templates can arrive.

## 0.10.0

- Replaced the inherited Korean project documentation and translation with an
  English-first README and an initial Danish Home Assistant translation.
- Rewrote compatibility, setup, privacy, provenance, and feature documentation
  to match the behavior actually verified on the EU YJCC012 integration.
- Documented that fan speed affects the next task, dock presence can be reported
  incorrectly by Narwal, and compatibility outside the tested Danish setup is
  not yet guaranteed.
- Kept the original MIT copyright and upstream attribution while identifying
  this repository as the maintained home of the EU edition.
- Adopted normal semantic versioning; `EU` remains part of the project name
  instead of being repeated in every future version number.

## 0.9.3-eu.10

- Stores official per-room cleaning templates together with the saved map so
  safe segment cleaning survives Home Assistant restarts.
- Invalidates cached templates whenever the map revision or room definition
  changes, then refreshes and stores a coherent map-and-plan snapshot.
- Refuses Freo Mind room cleaning when an official template is unavailable,
  instead of falling back to a command that may clean the whole map.

## 0.9.3-eu.9

- Stores the last valid saved map in Home Assistant's private local storage so
  rooms and the rendered base map survive restarts while older Freo firmware is
  asleep.
- Captures `map/display_map` alongside the existing MQTT base-status request
  while cleaning, without logging or exposing the raw payload.
- Merges live robot pose, frame timestamp, and Narwal's native trajectory into
  the cached saved map and renders the route on the normal map camera.

## 0.9.3-eu.8

- Sends the official app-style named broadcast-topic subscription for ten
  minutes instead of the incomplete numeric activation payload.
- Preserves the saved map's verified origin offsets and uses the validated
  `pixel = position - origin` coordinate transform.
- Restores the robot marker when the saved response contains an in-bounds pose.

## 0.9.3-eu.7

- Publishes a decoded saved map before requesting optional cleaning-plan data.
- A cleaning-plan timeout no longer discards map, room, renderer, or pose data.
- Uses the verified app-open wake sequence before sleeping-robot queries.

## 0.9.3-eu.6

- Reads the active map ID from saved-map field 1.
- Locates complete maps through validated nested protobuf envelopes.
- Rejects empty parser results instead of reporting a false successful map.

## 0.9.3-eu.5

- Treats `map/display_map` as live position, trajectory, and cleaning-overlay
  data rather than a complete saved map.
- Keeps map requests open until the actual saved-map response arrives.
- Retains privacy-safe topic and payload-length diagnostics without raw data.

## 0.9.3-eu.4

- Adds strict parsing for unframed complete-map protobuf messages published on
  `map/display_map`.
- Keeps only privacy-safe protobuf shape diagnostics.

## 0.9.3-eu.3

- Adds privacy-safe map diagnostics without exposing raw maps, account IDs,
  broker addresses, tokens, or device identifiers.

## 0.9.3-eu.2

- Accepts the YJCC012 live `map/display_map` publication as a fallback response
  when some EU firmware does not answer on `map/get_map/response`.

## 0.9.2

- Added explicit dark-theme icons and logos for Home Assistant 2026.8.

## 0.9.1

- Added local Narwal app icon and wordmark assets for Home Assistant 2026.3+.

## 0.9.0

- Reduced default state polling from 30 seconds to 1 second.
- Added a configurable 1–300 second polling interval.
- Isolated the slower map refresh from primary state polling.
- Documented that some idle YJCC012 sessions do not answer fresh map requests.

## 0.8.0

- Added Narwal account login and automatic token recovery.
- Changed segment cleaning to use the app's official per-room templates.
- Fixed timezone arithmetic that could make all entities unavailable.
