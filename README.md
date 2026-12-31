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
| Freo Z10 (plain) | **Experimental in beta.5** | Targets early stops in Vacuum or Mop on one variant. It does not fix missing maps, Vacuum then mop or Freo Mind. |
| Freo Z Ultra | **Experimental in beta.5** | [Manual cleaning only](#freo-z-ultra-in-beta5). Freo Mind cannot start a task. |
| Other models or regions | **Unknown** | [Share a model report](https://github.com/madsah211/ha-narwal-cloud-eu/issues/new?template=02-model.yml) with the features you tried. |

The [beta.5 changes](https://github.com/madsah211/ha-narwal-cloud-eu/releases/tag/v0.11.0-beta.5) address [community reports](https://github.com/madsah211/ha-narwal-cloud-eu/issues/1). We checked the new Z10 and Z Ultra commands offline, not on physical robots. Battery status alone does not confirm that cleaning works.

## Installation with HACS

Use the **[latest stable release](https://github.com/madsah211/ha-narwal-cloud-eu/releases/latest)** for everyday cleaning. This is a custom repository, not a default catalog entry.

[![Open the custom repository in My Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=madsah211&repository=ha-narwal-cloud-eu&category=integration)

1. Open the link above, or go to **HACS → Custom repositories** and add
   `https://github.com/madsah211/ha-narwal-cloud-eu` as an **Integration**. On newer systems, look for **Marketplace**.
2. **Close the Narwal app completely** on your phone. Download **Narwal Cloud EU** in HACS and restart Home Assistant. Keep the app closed.
3. Go to **Settings → Devices & services → Add integration**. Select **Narwal Cloud EU (unofficial)** and sign in with your Narwal account. Wait for the integration to finish loading.
4. **Reopen the Narwal app** and keep the robot's map on screen for **at least two minutes**, even if it appears sooner. Check that Home Assistant shows both the map and the rooms.

Already installed but missing the map or rooms? [Reload the integration in this order](#first-time-map-setup). You do not need to reinstall it or start cleaning.

Existing token-based entries can use **Reconfigure** to switch to automatic login. [Manual token setup](docs/token_setup.md) is also available.

<details>
<summary><strong>Testing a beta or returning to stable</strong></summary>

Read the [beta.5 release notes](https://github.com/madsah211/ha-narwal-cloud-eu/releases/tag/v0.11.0-beta.5) first. This is a supervised test, not a general upgrade.

Close the Narwal app completely. In HACS, open **Narwal Cloud EU → Redownload**, show beta versions, select **v0.11.0-beta.5** and restart Home Assistant. Once the integration has loaded, check the map and rooms before starting. If either is missing, follow [First-time map setup](#first-time-map-setup).

Stay with the robot and stop it if it behaves unexpectedly. If Home Assistant cannot confirm a start, **check the robot before trying again**.

To roll back, use **Redownload** again, select the [stable version](https://github.com/madsah211/ha-narwal-cloud-eu/releases/latest) and restart Home Assistant. Do not select a development branch.

</details>

## First-time map setup

Use these steps if the map or rooms are missing, the layout changed, or Home Assistant reports a missing room template. **Leaving the app open during a reload may not trigger a fresh map.**

1. **Close the Narwal app completely.** Do not just switch to another app.
2. In Home Assistant, go to **Settings → Devices & services → Narwal Cloud EU**. Open the integration entry's **⋮** menu and choose **Reload**. Wait for it to finish loading. If you just added the integration with the app closed, skip the reload.
3. **Only then reopen the Narwal app.** Select your robot and keep its map on screen for **at least two minutes**, even if the map appears sooner.
4. Check that Home Assistant shows **both the saved map and the expected rooms** before starting a task. You can then close the app.

This worked on a Freo. It is not a confirmed fix for a missing Z10 map. If the map or rooms are still missing, do not use **Start** to test room cleaning.

On the verified Freo, Home Assistant saves the map and room templates locally. You normally do not need to repeat these steps after a restart or update. If a required template is missing, the integration blocks room cleaning rather than starting a whole-home task.

## Freo Z Ultra in beta.5

Start with the robot idle and docked and a fresh map available. After upgrading, switching floors or changing rooms, reassign the robot's rooms to Home Assistant areas.

Choose **Vacuum**, **Mop**, **Vacuum and mop** or **Vacuum then mop** and **one or two passes**. Freo Mind is not supported. Use **Clean area** for selected rooms. **Start requests all rooms** on the saved map. See the [Z Ultra limitations](https://github.com/madsah211/ha-narwal-cloud-eu/blob/v0.11.0-beta.5/docs/protocol_freo_z_ultra.md).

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
- On the verified Freo, the stable version may show `idle` while the robot is docked. Beta.5 can use station contact to show `docked` when the robot is idle. This does not confirm charging or change the return-to-dock command.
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
