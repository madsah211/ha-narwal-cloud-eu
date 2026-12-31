# Freo Z Ultra — experimental in 0.11.0-beta.5

Only the exact cloud product `hEA7OEshlx` opts in. This is a manual alternative,
not a fix for the [Freo Mind report](https://github.com/madsah211/ha-narwal-cloud-eu/issues/1#issuecomment-7308354162).
No physical Z Ultra was used to verify this integration.

Select a manual mode and one or two passes. Clean area sends the explicit room
selection; Start requests all rooms on the current map. All rooms use the same
settings. No partial selection, automatic mode substitution, third pass, mixed
room settings or automatic retry. A paused task still uses the existing resume
path. No changes to Z10 map loading or other models' command formats.

Z Ultra segment IDs include a fingerprint of the map ID and the sorted room
IDs, names, types and instance indexes. Reassign Home Assistant areas after
upgrading or changing floors or rooms. Old numeric IDs are rejected. Geometry
changes with identical metadata are not detected by this fingerprint.

| Mode | Room mode / task type | Pass fields |
| --- | --- | --- |
| Vacuum | 2 / 1 | 5 |
| Mop | 3 / 2 | 6 |
| Vacuum and mop | 4 / 4 | 7 |
| Vacuum then mop | 5 / 3 | 5, 6 |

Each start requests a fresh saved map and current base status in the same
session before publishing `clean/start_clean`. Map ID and room metadata must
match the selection. Whole-room restrictions block the request if selected;
local map changes are checked before the final write. Unknown restriction types
block the entire request. Zone geometry is left to the robot; enforcement is
unverified. Idle, dock contact, no reported errors, matching active floor and
normal water tanks for mopping are inferred from the reference protocol,
not confirmed on physical Z Ultra hardware. If a check
fails, no start is sent. Changes not yet reported cannot be detected.

The account header is separate from the MQTT 5 Response Topic and Correlation
Data. Only a matching, non-retained reply with a single success result counts
as acceptance, not proof of movement. If confirmation is lost after sending,
check the robot before any manual retry.

[Reference](https://github.com/jverret1989/Narwal-Cloud/tree/2fd287619385ca34aff5550a2c64d8ff42f1aacb):
`advanced_protocol.py`, `live.py`, `live_protocol.py`, `cleaning_profile.py`.
`tests/test_z_ultra.py` compares 144 complete command bodies via a fixed digest
and exercises the Home Assistant entry points over simulated MQTT streams.
