# Publishing Narwal Cloud EU

This project ships through **GitHub Releases** and a custom HACS repository.
The checks run automatically; publishing is always manual. No robot, account or
Home Assistant credentials are needed in GitHub Actions.

| Channel | Example tag | GitHub settings | Audience |
| --- | --- | --- | --- |
| Stable | `v0.10.1` | Latest, not Pre-release | Everyday use |
| Beta | `v0.11.0-beta.5` | Pre-release, never Latest | Volunteers with the specified model |

Use a patch increment for fixes and a minor increment for new features. Number
betas from `.1` for the targeted version. Never replace a published tag or ZIP.
Keep previous versions available for rollback.

## Before publishing

- Start from current `main`. For ongoing experiments, bring the reviewed beta changes forward without losing the checks on `main`. Keep unverified behavior off the stable path.
- Align the manifest version (no leading `v`), build filename, package test, changelog and model notes. Use `narwal-cloud-eu-<version>.zip`.
- Run the [local checks](../EU-BUILD.md#release-verification). Review the diff independently, inspect the ZIP contents and image metadata, and check for secrets, local paths, private maps and logs. Rebuild and recheck after any changes.
- Record what was actually tested on hardware. Check the verified robot separately before promoting model-specific changes. Do not equate an MQTT publish with physical success.
- Push the exact reviewed commit and its `v<version>` tag. Wait for successful checks on that tag before publishing. Use the channel settings above and attach the tested ZIP, not the GitHub source archive.
- Confirm the published tag, commit, channel and asset. Compare the downloaded ZIP's SHA-256 with the reviewed artifact. Confirm that **Latest** still points to stable after a beta.
- Check the [public README](../README.md) separately from the tagged README. Keep installation steps, [map setup](../README.md#first-time-map-setup), model limitations and beta links current on the default branch without merging experimental code. Link to the published tag for beta-only files.

## Release notes template

Use the title **Narwal Cloud EU v<version> — <user-facing change>**. Keep the notes short and replace all prompts:

```markdown
**Stable / Experimental beta** · Intended model and region

### What changed
- What the user will notice and which models are affected.

### Compatibility and limits
- Hardware tested, automated checks, known issues and unverified behavior.

### Install and verify
- HACS → Narwal Cloud EU → Redownload → select the exact tag → restart Home Assistant.
- For a beta, enable beta versions and describe one supervised test, the expected
  behavior, when to stop and what to report without private data.

### Rollback
- Redownload the previous known-good stable tag (give the exact version) and restart Home Assistant.
- Mention any cache or configuration migration before users update.
```
