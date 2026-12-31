<p align="center">
  <img src="custom_components/narwal_cloud/brand/icon.png" width="80" alt="">
</p>
<h1 align="center">Narwal Cloud EU</h1>
<p align="center">Control your Narwal robot, follow its route and clean individual rooms from Home Assistant.</p>
<p align="center">
  <a href="https://github.com/madsah211/ha-narwal-cloud-eu/releases/latest"><img alt="Stable release" src="https://img.shields.io/github/v/release/madsah211/ha-narwal-cloud-eu?label=stable&amp;color=087F73"></a>
  <a href="https://github.com/madsah211/ha-narwal-cloud-eu/actions/workflows/checks.yml"><img alt="Checks on main" src="https://github.com/madsah211/ha-narwal-cloud-eu/actions/workflows/checks.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-476582"></a>
</p>

**Unofficial community integration** · European Narwal Cloud · Home Assistant 2026.3+ · English & Danish

[Install](#installation-with-hacs) · [First map](#first-time-map-setup) · [Known limitations](#important-behavior-and-known-limitations) · [Report an issue](https://github.com/madsah211/ha-narwal-cloud-eu/issues/new/choose)

## Which robots work?

| Robot | Status | What to expect |
| :--- | :--- | :--- |
| Freo family `YJCC012` | **Verified** | Tested on the EU cloud with a Danish account (`DK`). Start with the stable release. |
| Freo Z10 (plain) | **Experimental** | Some manual modes ran on beta.3, others stopped within seconds. A beta.4 tester could not load the saved map. Freo Mind is not verified. |
| Freo Z Ultra | **Experimental in beta.5** | [Manual cleaning](docs/protocol_freo_z_ultra.md) only. No Freo Mind. Tested offline, not on a physical robot. |
| Other models or regions | **Unknown** | [Share a model report](https://github.com/madsah211/ha-narwal-cloud-eu/issues/new?template=02-model.yml) with the features you tried. |

The Z10 and Z Ultra entries reflect [community reports](https://github.com/madsah211/ha-narwal-cloud-eu/issues/1), not a promise of support. A working battery sensor does not mean cleaning commands will work.

## Installation with HACS

Use the **[latest stable release](https://github.com/madsah211/ha-narwal-cloud-eu/releases/latest)** for everyday cleaning. This is a custom repository, not a default catalog entry.

[![Open the custom repository in My Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=madsah211&repository=ha-narwal-cloud-eu&category=integration)

1. Open the link above, or go to **HACS → Custom repositories** and add
   `https://github.com/madsah211/ha-narwal-cloud-eu` as an **Integration**. On newer systems, look for **Marketplace**.
2. Close the Narwal app completely. Download **Narwal Cloud EU** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration**. Select **Narwal Cloud EU (unofficial)** and sign in with your Narwal account.
4. Once the integration has loaded, reopen the Narwal app and leave the map on screen for **at least two minutes**. Wait for both the map and rooms to appear in Home Assistant.

Existing token-based entries can use **Reconfigure** to switch to automatic login. [Manual token setup](docs/token_setup.md) is also available.

<details>
<summary><strong>Testing a beta or returning to stable</strong></summary>

Read the [release notes](https://github.com/madsah211/ha-narwal-cloud-eu/releases) first. Use a **Pre-release** only if it matches your robot. [Beta.5](docs/protocol_freo_z10.md) targets early stops in manual vacuum or mop mode on one plain Z10 variant. It also adds experimental manual cleaning for Freo Z Ultra. Neither model has been verified on hardware with this beta. Missing maps and Freo Mind are not fixed. If a start cannot be confirmed, check the robot before trying again.

In HACS, open **Narwal Cloud EU → Redownload**, show beta versions and select the exact tag. Restart Home Assistant. Stay with the robot during tests and stop it if it behaves unexpectedly.

To roll back, use **Redownload** again, select the [stable version](https://github.com/madsah211/ha-narwal-cloud-eu/releases/latest) and restart Home Assistant. Do not select a development branch.

</details>

## Freo Z Ultra (beta.5 only)

Choose a **manual cleaning mode** and **one or two passes** before starting.
Use Clean area for selected rooms, or Start for all rooms on the saved map.
Reassign Z Ultra rooms to Home Assistant areas after upgrading or changing
floors or rooms. Old room selections are rejected to avoid cleaning the wrong room.
The default Freo Mind option cannot start a new Z Ultra task. It is never
silently converted into a different mode. Check [limits](docs/protocol_freo_z_ultra.md).

## First-time map setup

If the map is missing, **fully close** the official Narwal app first. Load or reload
the integration in Home Assistant and wait until it has loaded. Only then **reopen**
the app. Leaving it open throughout may not work. Keep the map on screen for
**at least 2 minutes**, even if the map appears sooner. This gives Home Assistant time to
receive both the map and the room-cleaning templates. Then close the app again.

Home Assistant saves the map and room-cleaning templates locally. They survive
normal Home Assistant restarts, integration updates, and Home Assistant Core
updates, so you do not need to open the Narwal app each time.

Open the app again only if:

- you change the map or room layout in the Narwal app;
- the integration is removed and installed again;
- Home Assistant reports that a room template is missing.

Until a valid room template is available, room cleaning is safely blocked rather
than risking a whole-home cleaning task.

## Features on the verified model

- Narwal account login with automatic access/refresh-token renewal
- Manual app-token setup for existing installations
- Battery, movement, cleaning, fault, and turbo state
- Start, pause, resume, stop, and return to dock
- Cleaning modes: Freo Mind, vacuum, mop, vacuum-and-mop, and vacuum-then-mop
- Settings for suction, mop humidity, and cleaning cycles for the **next task**
- Saved map, rooms, robot position, live trajectory, and cleaning overlay
- Room/segment cleaning using Narwal's official per-room templates
- Persistent map and room-template cache across Home Assistant restarts
- Fail-closed room cleaning: no command is sent if a safe room template is missing
- Mop washing/drying controls and consumable remaining-time sensors
- Configurable state polling from 1 to 300 seconds (default: 1 second)
- English and Danish Home Assistant translations

## Important behavior and known limitations

- The vacuum card's fan-speed control selects suction for the **next cleaning
  task**. It does not currently change suction during an active task.
- Freo Mind uses Narwal's official automatic room plan; manual suction, humidity,
  and cycle choices are not applied to that mode.
- On the verified YJCC012 firmware, Narwal can report `in_station: false` while
  the robot is physically at the dock. Beta.5 also checks station contact
  while the robot is idle. Missing or stale readings can still give an incorrect
  display. Contact alone does not mean the battery is charging.
- A fresh cloud map request can time out while the app is closed. The last valid
  saved map remains available from the local cache.
- The detailed map-data camera exposes more raw map information than the normal
  rendered map camera. Keep it disabled unless you specifically need it.

## Feedback

[Search existing issues](https://github.com/madsah211/ha-narwal-cloud-eu/issues) first. If your model or symptom differs, open a separate report so results stay easy to compare.

[Report a bug](https://github.com/madsah211/ha-narwal-cloud-eu/issues/new?template=01-bug.yml) · [Share model results](https://github.com/madsah211/ha-narwal-cloud-eu/issues/new?template=02-model.yml) · [Suggest a feature](https://github.com/madsah211/ha-narwal-cloud-eu/issues/new?template=03-feature.yml)

## Privacy and security

This project is not affiliated with or endorsed by Narwal. Its private cloud API can change without notice.

Credentials are stored in Home Assistant's local config entry. They are not
written to this repository, diagnostics, or normal integration logs. Protect
your Home Assistant host and backups because they can contain local secrets.

Maps, room names, and robot positions describe a real home. Do not post raw MQTT
payloads, diagnostics containing identifiers, map geometry, broker addresses,
tokens, or unredacted logs in public issues.

## Documentation

- [`CHANGELOG.md`](CHANGELOG.md) — stable change history on `main`
- [All releases and beta notes](https://github.com/madsah211/ha-narwal-cloud-eu/releases) · [Release checklist](docs/releases.md)
- [`EU-BUILD.md`](EU-BUILD.md) — provenance, scope, and validation
- [`docs/discovered_features.md`](docs/discovered_features.md) — implemented and pending capabilities
- [`docs/protocol_yjcc012.md`](docs/protocol_yjcc012.md) — redacted protocol notes
- [`docs/token_setup.md`](docs/token_setup.md) — advanced manual-token setup

## Ownership, attribution, and license

This EU edition is maintained in this repository and may be described as the
**Narwal Cloud EU community integration**. It should not be presented as an
official Narwal product or as code written entirely from scratch.

The original implementation and protocol work remain credited to
[`mk0000001/ha-narwal-cloud`](https://github.com/mk0000001/ha-narwal-cloud), as
required by the MIT license. The EU-specific work and later maintenance are by
this repository's maintainers. See [`LICENSE`](LICENSE).
