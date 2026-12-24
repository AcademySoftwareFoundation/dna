DOCKER_COMPOSE := $(shell command -v docker-compose 2>/dev/null || echo "docker compose")

# Mounted for tests that import scripts/export_openapi.py and read docs/openapi.json.
TEST_MOUNTS := -v "$(abspath scripts):/app/scripts:ro" -v "$(abspath docs):/app/docs:ro"

# Vexa stack — server-side bot transcription (pulls Vexa images).
COMPOSE_LOCAL_VEXA := -f docker-compose.yml -f docker-compose.vexa.yml -f docker-compose.debug.yml -f docker-compose.local.yml -f docker-compose.local.vexa.yml

# Extension stack — browser extension + WhisperLive (no Vexa images or dashboard).
COMPOSE_LOCAL_EXTENSION := -f docker-compose.yml -f docker-compose.local.yml -f docker-compose.whisperlive.yml

# Default local stack.
COMPOSE_LOCAL := $(COMPOSE_LOCAL_EXTENSION)

# In-room transcription — adds the bundled WhisperLiveKit server to either
# stack. Off unless WHISPERLIVEKIT=1 is passed (make start-local WHISPERLIVEKIT=1)
# or a *-whisperlivekit target is used. The api service also needs
# DNA_ENABLE_IN_ROOM_TRANSCRIPTION=true in docker-compose.local.yml.
ifeq ($(WHISPERLIVEKIT),1)
COMPOSE_WHISPERLIVEKIT := -f docker-compose.whisperlivekit.yml
COMPOSE_LOCAL_VEXA += $(COMPOSE_WHISPERLIVEKIT)
COMPOSE_LOCAL_EXTENSION += $(COMPOSE_WHISPERLIVEKIT)
endif

# If start-local fails with: blob sha256:... input/output error — Docker's local
# image store is damaged. Run: make docker-fix-api-image, restart Docker Desktop,
# then make start-local-vexa. If it still fails: Docker → Troubleshoot → Clean/Purge
# data, or check disk space.

.PHONY: start-local-vexa start-local-vexa-detached stop-local-vexa logs-local-vexa restart-local-vexa build-vexa \
	start-local-extension start-local-extension-detached stop-local-extension logs-local-extension restart-local-extension build-extension \
	start-local stop-local logs-local restart-local build docker-fix-api-image shell test test-cov test-cov-html venv-lint format-python lint-python fix-python seed-mock-db inject-transcript

# ── Vexa stack ────────────────────────────────────────────────────────────────

start-local-vexa:
	$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_VEXA) up --build

start-local-vexa-detached:
	$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_VEXA) up --build -d --force-recreate --remove-orphans

stop-local-vexa:
	$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_VEXA) down

logs-local-vexa:
	$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_VEXA) logs -f

restart-local-vexa:
	$(MAKE) stop-local-vexa
	$(MAKE) start-local-vexa

build-vexa:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.vexa.yml -f docker-compose.local.yml -f docker-compose.local.vexa.yml $(COMPOSE_WHISPERLIVEKIT) build --no-cache

# ── Extension stack (no Vexa) ─────────────────────────────────────────────────

start-local-extension:
	$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_EXTENSION) up --build

start-local-extension-detached:
	$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_EXTENSION) up --build -d --force-recreate --remove-orphans

stop-local-extension:
	$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_EXTENSION) down

logs-local-extension:
	$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_EXTENSION) logs -f

restart-local-extension:
	$(MAKE) stop-local-extension
	$(MAKE) start-local-extension

build-extension:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml -f docker-compose.whisperlive.yml $(COMPOSE_WHISPERLIVEKIT) build --no-cache

# ── Default local stack aliases (no local Vexa) ───────────────────────────────

start-local: start-local-extension

stop-local: stop-local-extension

logs-local: logs-local-extension

restart-local: restart-local-extension

build: build-extension

# ── With WhisperLiveKit (in-room transcription) ───────────────────────────────
# The same targets as above with WHISPERLIVEKIT=1, e.g. start-local-whisperlivekit
# or start-local-vexa-whisperlivekit.

%-local-whisperlivekit:
	$(MAKE) $*-local WHISPERLIVEKIT=1

%-local-vexa-whisperlivekit:
	$(MAKE) $*-local-vexa WHISPERLIVEKIT=1

# ── Shared / utility targets ──────────────────────────────────────────────────

docker-fix-api-image:
	-$(DOCKER_COMPOSE) $(COMPOSE_LOCAL_VEXA) down
	-docker rmi backend-api 2>/dev/null || true
	@echo "Removed backend-api if present. Restart Docker Desktop, then: make start-local-vexa"

shell:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml run --rm api bash

test:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml run --rm \
		$(TEST_MOUNTS) \
		api python -m pytest

test-cov:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml run --rm \
		$(TEST_MOUNTS) \
		api python -m pytest

test-cov-html:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml run --rm \
		$(TEST_MOUNTS) \
		api python -m pytest
	@echo "Coverage report available at htmlcov/index.html"

# Regenerate docs/openapi.json from the FastAPI app. Run after changing any
# route, request/response model, or the API metadata in src/main.py.
openapi:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml run --rm --no-deps \
		-v "$(abspath scripts):/app/scripts:ro" \
		-v "$(abspath docs):/app/docs" \
		api python /app/scripts/export_openapi.py

# Fail if docs/openapi.json is stale (same check the test suite runs).
openapi-check:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml run --rm --no-deps \
		-v "$(abspath scripts):/app/scripts:ro" \
		-v "$(abspath docs):/app/docs:ro" \
		api python /app/scripts/export_openapi.py --check

# Pinned to the version installed in .github/workflows/backend-ruff.yml.
RUFF_VERSION := 0.17.6

venv-lint:
	@if [ ! -d ".venv-lint" ]; then \
		echo "Creating virtual environment for linting..."; \
		python3 -m venv .venv-lint; \
		.venv-lint/bin/pip install --upgrade pip; \
		.venv-lint/bin/pip install black isort "ruff==$(RUFF_VERSION)"; \
	else \
		echo "Virtual environment already exists."; \
	fi

format-python: venv-lint
	.venv-lint/bin/black src/ tests/
	.venv-lint/bin/isort src/ tests/

lint-python: venv-lint
	@if ! .venv-lint/bin/ruff --version 2>/dev/null | grep -qx "ruff $(RUFF_VERSION)"; then \
		.venv-lint/bin/pip install "ruff==$(RUFF_VERSION)"; \
	fi
	.venv-lint/bin/ruff check src tests

fix-python: venv-lint
	@if ! .venv-lint/bin/ruff --version 2>/dev/null | grep -qx "ruff $(RUFF_VERSION)"; then \
		.venv-lint/bin/pip install "ruff==$(RUFF_VERSION)"; \
	fi
	.venv-lint/bin/ruff check --fix src tests

seed-mock-db:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml run --rm api python -m dna.prodtrack_providers.mock_data.seed_db --project-id 124 --url https://aswf.shotgrid.autodesk.com --script-name DNA_local_testing --api-key '$(SHOTGRID_API_KEY)'

inject-transcript:
	$(DOCKER_COMPOSE) -f docker-compose.yml -f docker-compose.local.yml run --rm \
		-v "$(abspath $(FILE)):/tmp/inject_input.json:ro" \
		-v "$(abspath ../scripts/inject_transcript.py):/tmp/inject_transcript.py:ro" \
		api python /tmp/inject_transcript.py /tmp/inject_input.json $(if $(DRYRUN),--dry-run,)
