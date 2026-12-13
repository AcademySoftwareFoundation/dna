---
name: fix-lint
description: Fix DNA backend Ruff findings and frontend ESLint findings with the project's autofix commands, then repair anything those commands leave behind. Use when the user asks to fix lint errors, Ruff errors, ESLint errors, static analysis failures, or when backend-ruff or frontend lint CI fails.
---

# Fix lint

Ruff checks the backend. ESLint checks the frontend packages `@dna/app` and `@dna/core`. Apply the autofix for the tree that changed, then fix leftover findings by hand. Leave `evals/` and `dna-browser-extension/` alone unless the user names them.

## Backend

From `backend/`:

```bash
make fix-python
make format-python
make lint-python
```

`make fix-python` runs `ruff check --fix src tests` with the Ruff version pinned in `backend/makefile`. `make format-python` reapplies Black and isort. `make lint-python` must exit 0.

Rules in `backend/pyproject.toml` are `F`, `E`, and `B`. `E501` is ignored because Black owns line length. Do not enable more rule families to chase a clean run, and do not drop rules. A `# noqa` comment is only for a false positive, and it needs a short reason.

If `make fix-python` exits non-zero, it still may have rewritten files. Run `make format-python`, then edit the remaining findings, then `make lint-python` again.

## Frontend

From `frontend/`:

```bash
npm run lint:fix
npm run lint
```

`lint:fix` runs `eslint . --fix` in `@dna/app` and `@dna/core`. `npm run lint` must exit 0. Warnings do not fail it. Do not change hook dependency arrays or split files only to clear `react-hooks/exhaustive-deps` or `react-refresh/only-export-components` warnings unless the user asks. An `eslint-disable` comment is only for a false positive, and it needs a short reason.

To limit the run:

```bash
npm run lint:fix --workspace=@dna/app
npm run lint:fix --workspace=@dna/core
```

## After code changes

Run the tests for whatever you edited. Follow the `run-tests` skill. Backend coverage stays at or above 90%.

Do not commit unless the user asks.
