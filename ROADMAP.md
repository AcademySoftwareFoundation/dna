<!-- SPDX-License-Identifier: CC-BY-4.0 -->
<!-- Copyright Contributors to the DNA Project. -->

# DNA Roadmap

This roadmap shows where Dailies Notes Assistant (DNA) is headed. It follows the release cadence in [RELEASE.md](RELEASE.md): a v1.0.0 release in December 2026, then a feature release every two months. The TSC reviews it at least once per release cycle. Dates are targets, not commitments.

Want to help with something here? Comment on the linked issue or bring it up at one of our weekly DNA meetings.

## Project direction

DNA's goal is a platform that brings together manual note-taking, version context and transcription for VFX dailies. The roadmap is organized around three pillars:

1. **A standard note format:** notes that are structured, linked to versions and portable between tools.
2. **A workflow model:** DNA fits into how dailies already run, with the review tools, meeting platforms and production trackers studios use.
3. **A foundation for AI:** transcription and summarization that help coordinators without replacing their judgement, plus data that can improve them over time.

## Recently delivered

| Feature | Reference |
| --- | --- |
| RV integration: DNA follows the version currently in review | [#215](https://github.com/AcademySoftwareFoundation/dna/issues/215) |
| Zoom meeting support | [#219](https://github.com/AcademySoftwareFoundation/dna/issues/219) |
| Two-tier glossary for transcription (global plus per project) | [#172](https://github.com/AcademySoftwareFoundation/dna/pull/172) |
| Hiero integration and tutorial documentation | [#293](https://github.com/AcademySoftwareFoundation/dna/pull/293) |

## v1.0.0: December 2026 / January 2027

The first major release. The focus is a secure, deployable tool that studios can run in production.

- **Authentication on by default.** Require auth instead of accepting any client as any user, and use per-user ShotGrid credentials so ShotGrid enforces each user's project permissions. [#282](https://github.com/AcademySoftwareFoundation/dna/issues/282), [#55](https://github.com/AcademySoftwareFoundation/dna/issues/55), [#164](https://github.com/AcademySoftwareFoundation/dna/pull/164)
- **Live transcription improvements**, including fixing blocking calls in async backend code. [#281](https://github.com/AcademySoftwareFoundation/dna/issues/281)
- **Deployment documentation** for running DNA on a Docker VM. [#194](https://github.com/AcademySoftwareFoundation/dna/issues/194)
- **Official browser extension support** in the Chrome, Firefox and Safari stores. [#229](https://github.com/AcademySoftwareFoundation/dna/issues/229)
- **Video tour and tutorials** in the documentation site.
- **ASWF Incubation:** meet the Incubation requirements, including the OpenSSF Best Practices Passing badge.

## Next: v1.1.0 (February 2027) and v1.2.0 (April 2027)

More production trackers and a better experience for coordinators running several sessions.

- **ftrack provider.** [#200](https://github.com/AcademySoftwareFoundation/dna/issues/200), [#207](https://github.com/AcademySoftwareFoundation/dna/pull/207)
- **AYON (Ynput) provider.** [#216](https://github.com/AcademySoftwareFoundation/dna/issues/216)
- **Kitsu production tracking provider.** [#266](https://github.com/AcademySoftwareFoundation/dna/pull/266)

## Later: exploration

Larger efforts still being investigated. They move into a release once there is a design and an owner.

- **Capturing fine-tuning data** from coordinators' edits to AI-generated notes. [#72](https://github.com/AcademySoftwareFoundation/dna/issues/72)
- **Fine-tuning an LLM** for higher-quality notes, compared against prompt engineering. [#64](https://github.com/AcademySoftwareFoundation/dna/issues/64)
- **A published standard note format** that other review and tracking tools can read and write.
- **ASWF Graduation:** more adopters, more committers from more organizations, and the OpenSSF Gold badge.
