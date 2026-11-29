<!-- SPDX-License-Identifier: CC-BY-4.0 -->
<!-- Copyright Contributors to the DNA Project. -->

# DNA Release Process

This file describes how Dailies Notes Assistant (DNA) is versioned and released: the cadence, the criteria a release must meet, and the steps to publish one.

## Cadence

- **First major release:** v1.0.0, December 2026.
- **Feature releases:** every two months after v1.0.0, in February, April, June, August, October and December. Each one is a minor version (v1.1.0, v1.2.0, and so on).
- **Patch releases:** whenever needed between feature releases, for bug fixes and security fixes.
- **Out-of-cycle releases:** a significant new feature (for example a new production tracking provider) can ship in its own minor release when the TSC agrees, instead of waiting for the next scheduled one.

The TSC can move or skip a scheduled release. Any change is announced in the DNA Slack channel and on the TSC meeting agenda.

## Versioning

DNA follows [Semantic Versioning 2.0.0](https://semver.org/):

- **MAJOR** (`v2.0.0`): changes that break existing deployments, configuration, the note format or the public API.
- **MINOR** (`v1.1.0`): new features that stay backwards compatible.
- **PATCH** (`v1.0.1`): backwards-compatible bug and security fixes.

Every release gets a unique git tag in the form `vMAJOR.MINOR.PATCH` on `main`. The backend, frontend and browser extension share a single version number. Pre-releases use suffixes such as `v1.1.0-rc.1`.

## Release criteria

A release ships only when all of the following hold:

- [ ] All GitHub Actions checks pass on the release commit (formatting, backend tests, frontend tests, static analysis).
- [ ] Backend test coverage is at or above 90%, as CONTRIBUTING.md requires.
- [ ] No open issues labelled `bug` are tagged for this release's milestone, unless the TSC defers them explicitly.
- [ ] Every fix for a publicly known vulnerability is merged, and any medium-or-higher vulnerability public for over 60 days is patched.
- [ ] Documentation in `dna-docs/` covers new features and configuration changes.
- [ ] Release notes are written (see below).
- [ ] A TSC member other than the release manager has approved the release.

## Release notes

Each release is published as a [GitHub Release](https://github.com/AcademySoftwareFoundation/dna/releases) with human-readable notes, not a raw commit log. Notes include:

1. **Highlights:** the main features in a few sentences.
2. **New features**, **improvements** and **bug fixes**, each with links to the relevant pull requests.
3. **Security fixes:** every publicly known vulnerability fixed in this release, with its CVE identifier where one exists.
4. **Breaking changes and upgrade steps**, including new or changed environment variables.
5. **Contributors:** everyone who contributed to the release.

## Steps to publish a release

The release manager is a committer chosen by the TSC for each release.

1. Create or update the GitHub milestone for the release (for example `v1.1.0`) and move in-scope issues into it about two weeks before the target date.
2. Freeze features one week before the target date. Only bug fixes, docs and release tasks merge after that.
3. Confirm every item under Release criteria.
4. Update version numbers in the backend, frontend and browser extension.
5. Draft the release notes and get TSC approval.
6. Tag the release commit on `main` (`git tag -s vX.Y.Z`) and push the tag.
7. Publish the GitHub Release with the notes.
8. Publish updated browser extension builds to the supported stores.
9. Announce the release in the DNA Slack channel and the ASWF channels, and close the milestone.

## Support policy

Only the latest minor release gets bug fixes. Security fixes go to the latest minor release and, at the TSC's discretion, the one before it. Report vulnerabilities as described in [SECURITY.md](SECURITY.md), not in public issues.
