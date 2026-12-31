# Freo Z10 — 0.11.0-beta.5

This experimental prerelease builds on beta.4 with the checks and documentation
from the stable branch. The changes below were tested offline, not on a physical
Z10. The two existing Z10 profiles are `tPQJmoIbEC` and `OlkUn3oUCu`.

For product `tPQJmoIbEC` only, split the room CleanParam.mode from the outer
CleanTask.taskType. Uniform vacuum is (2,1) with sweepTime only; mop is
(3,2) with mopTime only. This removes beta.4's extra mopTime for vacuum.
Compared with beta.3, the only changed byte in each of these commands is the
outer task type. Preserve the observed running modes (4,4) and (5,5): the
latter still differs from uniform (5,3) in the reference clients. Continued
movement is not evidence that both phases completed. Other product IDs,
map acquisition, recall and Freo Mind are outside the task-type change.

## Reproduction

Run `.github/check.py` with Python 3.13 and `.github/requirements-checks.txt`.
`tests/test_z10_cleaning.py` includes offline fixed bytes for both modes.
For additional differential checks use `tools/compare_z10.py` with the
three pinned local git repositories in the order specified there:

- https://github.com/sjmotew/NarwalIntegration/tree/7d79db86f0e60fe9d54a927ade6828f4e05a0b13 — exact StartClean_Request body (uniform settings, no optional route).
- https://github.com/jverret1989/Narwal-Cloud/tree/3959376dea35620efef69d5a0a9486201ea32fc7 — compare map, ordered zones, task type, room mode, relevant fan/water and pass counts. Omits some settings; not byte-identical. Limited to shared one/two-pass inputs.
- https://github.com/nadavbau/narwal-integration/tree/01fda8680f6af9fa6fd90542051b5750a78e7d2c — schema decoder; shares lineage with the cloud implementation.

Sources: [plain Z10 report](https://github.com/madsah211/ha-narwal-cloud-eu/issues/1#issuecomment-5780199817), [Z10 Pro example](https://github.com/sjmotew/NarwalIntegration/issues/70#issuecomment-5308594580), [Z Ultra observations](https://github.com/jverret1989/Narwal-Cloud/issues/4#issuecomment-8125406794). The comparison checks request bodies, not firmware, broker delivery, actual cleaning or the reason for the stop.

## Start behavior

Manual cleaning modes 2–5 use `clean/start_clean`. The protobuf body carries:

- the current saved-map ID;
- the exact current room IDs;
- one `CleanParam` per room (mode, suction, mop humidity, and cycles);
- the profile-specific task type.

For both existing Z10 profiles, acknowledged `clean/start_clean` now checks
MQTT 5 SUBACK identifiers, properties and return codes before publishing.
The response subscription must succeed at the requested QoS 0. A denied
optional broadcast filter is not the same as a denied response filter.

The request still uses Narwal header field 5.2, not MQTT CorrelationData.
Only a fresh exact-topic response with the matching field 5.2 ID and
framed result code 1 confirms acceptance. Anonymous replies (including
errors), wrong IDs, retained replies and unexpected MQTT correlation data
cannot decide the command. Keep waiting for a matching response without
resetting the deadline. Firmware that does not echo the ID may therefore
start cleaning while Home Assistant reports an unknown outcome. Check the
robot before retrying. Echo behavior on physical plain Z10 is unconfirmed.

Allow intervening publications before either SUBACK. Each SUBACK wait and
the reply wait have separate 15-second deadlines. A failed subscription
means no start was sent; a lost reply after publishing means outcome unknown.
Reserve the same Z10 product/device across Freo Mind and manual starts in
this process, before room refresh or broker discovery. Keep the requested
mode through refresh. Do not queue or automatically retry.
The guard covers in-flight starts, not successive calls after completion.
Require unique positive room IDs within the unsigned 64-bit encoding range
(not a claim about the firmware's maximum). Reject the entire Z10 selection
if any segment is invalid or missing. Check the map revision and the full set
of room IDs, names, types and instance indices after loading templates and
again immediately before writing the start packet. This protects both whole-home
and selected-room starts in modes 1–5 if the local map changes while waiting
for broker discovery, connection or subscription acknowledgement. It cannot
detect a remote change not yet received by the integration.
MQTT writes use a 15-second timeout per drain, with 2 seconds each
for disconnect drain and waiting for close. These are not end-to-end limits.
Ignore invalid MQTT properties (including inbound aliases, not negotiated),
malformed Narwal headers or results inside a complete MQTT response frame
without extending the deadline. A valid matching denial remains conclusive.
If the MQTT framing itself is lost after sending, report outcome unknown.
Close the connection even if DISCONNECT is cancelled. Acceptance is not
physical completion.
Run `tests/test_z10_transport.py` for simulated broker tests.

Freo Mind (mode 1) is not fixed by this beta and is expected not to start on the
reported `tPQJmoIbEC` robot. Its exact Z10 payload is not verified, so this beta
does not guess one. Runtime testing is limited to manual modes 2–5, beginning
with one whole-home vacuum task in mode 2.

## Map changes

When the map ID or room definition changes on the Z10 profile, cached templates
are invalidated. The integration performs a fresh activated `clean/plan/get`,
retries once if the Freo Mind plan is incomplete, and stores the new plans only
when every current room is covered. The YJCC012 map and template flow remains
unchanged. An incomplete old Z10 generation may remain useful for map display,
but is never used to start room cleaning.

## Isolation and rollback

The YJCC012 profile still uses its existing `clean/easy_clean/start` bytes. No
fallback sends both protocols. Unknown product IDs do not opt into the Z10
profile.

This implementation is a prerelease until it has been exercised on a physical
Freo Z10. Rollback target: `v0.10.1`.