<!-- SPDX-License-Identifier: CC-BY-4.0 -->
<!-- Copyright Contributors to the DNA Project. -->

# DNA Committers and Project Owners

This file lists the people responsible for Dailies Notes Assistant (DNA): the Technical Steering Committee (TSC), the committers who can merge into `main`, and emeritus members. Roles and how they change are defined in [GOVERNANCE.md](GOVERNANCE.md).

## Project owners: Technical Steering Committee

The TSC has final authority over project decisions. Voting members:

| Name | GitHub | Organization | Role |
| --- | --- | --- | --- |
| James Spadafora | [@jspada200](https://github.com/jspada200) | Sony Pictures Imageworks | Chair |
| Cameron Target | [@camerontarget14](https://github.com/camerontarget14) | Phosphene | Co-Chair |
| Olga Avramenko | [@oavramenko](https://github.com/oavramenko) | Sony Pictures Imageworks | TAC Representative |
| Tommy Burnette | [@tommy-burnette](https://github.com/tommy-burnette) | Industrial Light & Magic | TSC Member |
| Cottalango Leon | [@loorthu](https://github.com/loorthu) | Sony Pictures Imageworks | TSC Member |
| Dmitry Grankin | [@DmitriyG228](https://github.com/DmitriyG228) | Vexa | TSC Member |
| Tommy Snyder | [@TommySny](https://github.com/TommySny) | Autodesk | TSC Member |
| Sam Richards | [@richardssam](https://github.com/richardssam) | Disney Imagineering | TSC Member |

## Committers

Committers have write access to this repository. They review pull requests, accept approved changes and merge them into `main`. Any change needs approval from a TSC member before a committer merges it (see [CONTRIBUTING.md](CONTRIBUTING.md)).

| Name | GitHub | Organization | Areas |
| --- | --- | --- | --- |
| James Spadafora | [@jspada200](https://github.com/jspada200) | Sony Pictures Imageworks | Backend, authentication, deployment, RV integration |
| Cameron Target | [@camerontarget14](https://github.com/camerontarget14) | Phosphene | Frontend, documentation (`dna-docs`), browser extension, releases |
| Tommy Burnette | [@tommy-burnette](https://github.com/tommy-burnette) | Industrial Light & Magic | Repository administration, governance |
| Cottalango Leon | [@loorthu](https://github.com/loorthu) | Sony Pictures Imageworks | experimental work and downstream testing |

<!-- TODO(TSC): confirm this list against the repo's actual write-access settings before merging. Add or remove rows to match. -->

## Code ownership

| Area | Path | Primary reviewers |
| --- | --- | --- |
| Backend (FastAPI, providers, transcription) | `backend/` | @jspada200 |
| Frontend | `frontend/` | @camerontarget14, @jspada200 |
| Browser extension | `dna-browser-extension/` | @camerontarget14, @jspada200 |
| Documentation site | `dna-docs/` | @camerontarget14 |
| Evals and experiments | `evals/`, `experimental/` | @camerontarget14, @jspada200 |
| Governance and ASWF files | `ASWF/`, `*.md` at root | TSC |

## Emeritus

People who held a TSC or committer role and have stepped back. Thank you for your work on DNA.

| Name | GitHub | Former role | Years active |
| --- | --- | --- | --- |
| _None yet_ | | | |

## Becoming a committer

Contributors with a sustained record of reviewed, merged contributions can be nominated by any TSC member. The TSC decides by the process in [GOVERNANCE.md](GOVERNANCE.md). Committers who become inactive may have write access revoked at the TSC's discretion and are then listed under Emeritus.
