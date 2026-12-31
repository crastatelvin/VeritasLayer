# VeritasLayer v2 developer entry points.
# Works with plain `uv`, `npm` and local PostgreSQL 18 — no Docker, no broker, no API keys.

SHELL := /bin/bash
PY := .venv/bin/python
UV := uv
PGHOST ?= 127.0.0.1
PGPORT ?= 55432
PGUSER ?= $(shell whoami)
DB ?= veritas_dev
TEST_DB ?= veritas_test
PYTEST_ARGS ?=
export VERITAS_ENV ?= development
export VERITAS_DATABASE_URL ?= postgresql://$(PGUSER)@$(PGHOST):$(PGPORT)/$(DB)
export VERITAS_TEST_DATABASE_URL ?= postgresql://$(PGUSER)@$(PGHOST):$(PGPORT)/$(TEST_DB)

.DEFAULT_GOAL := help

.PHONY: help bootstrap sync web-install web-check db db-stop db-status db-test migrate db-roles openapi tamper eval \
        dev dev-api dev-worker dev-web seed test coverage lint fmt typecheck check e2e bench load smoke reset \
        demo-tamper screenshots

help: ## list targets
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

bootstrap: sync web-install ## install Python workspace and web dependencies

sync: ## install/sync the Python workspace
	$(UV) sync --all-packages

web-install: ## install web dependencies (once apps/web exists)
	@if [ -f apps/web/package.json ]; then cd apps/web && npm install; else echo "apps/web not created yet (M0.5)"; fi

web-check: ## typecheck and build web (once apps/web exists)
	@if [ -f apps/web/package.json ]; then cd apps/web && npm run typecheck && npm test && npm run build; else echo "apps/web not created yet (M0.5)"; fi

db: ## initialize (if needed) and start local PostgreSQL on 127.0.0.1:55432
	@if [ -x scripts/pg.sh ]; then ./scripts/pg.sh start; else echo "scripts/pg.sh not created yet (M0.2)"; fi

db-stop: ## stop local PostgreSQL
	@if [ -x scripts/pg.sh ]; then ./scripts/pg.sh stop; else echo "scripts/pg.sh not created yet (M0.2)"; fi

db-status: ## show local PostgreSQL status
	@if [ -x scripts/pg.sh ]; then ./scripts/pg.sh status; else echo "scripts/pg.sh not created yet (M0.2)"; fi

db-test: ## reset the test database (once M0.2 exists)
	@if [ -x scripts/pg.sh ]; then ./scripts/pg.sh reset-test; else echo "scripts/pg.sh not created yet (M0.2)"; fi

migrate: ## apply database migrations
	@if [ -f db/migrate.py ]; then $(PY) db/migrate.py; else echo "db/migrate.py not created yet (M0.2)"; fi

openapi: ## regenerate the committed OpenAPI snapshot (docs/openapi.json)
	$(UV) run python scripts/openapi.py

tamper: ## simulate bundle tampering and check the verifier detects all of it
	$(UV) run python scripts/tamper_sim.py

demo-tamper: ## run the one-command tamper-evidence demo
	$(UV) run python scripts/demo_tamper.py

screenshots: ## regenerate docs/screenshots from the seeded demo workspace
	./scripts/screenshots/capture.sh

eval: ## run the explanation eval harness (template baseline + mock provider)
	$(UV) run python scripts/eval_explanations.py --provider mock

db-roles: ## create runtime/migration roles and least-privilege grants (M1.1)
	@if [ -f scripts/db_roles.sql ]; then \
		psql -h $(PGHOST) -p $(PGPORT) -U $(PGUSER) -d $(DB) -v ON_ERROR_STOP=1 -q -f scripts/db_roles.sql; \
	else echo "scripts/db_roles.sql not created yet (M1.1)"; fi

dev: ## run API and web dev servers together (Ctrl-C stops both)
	./scripts/dev.sh

dev-api: ## run API with reload
	$(UV) run uvicorn veritas_api.main:app --reload --host 127.0.0.1 --port 8000

dev-worker: ## run the background worker (jobs, checkpoints)
	$(UV) run vl-worker

dev-web: ## run web dev server (once M0.5 exists)
	@if [ -f apps/web/package.json ]; then cd apps/web && npm run dev; else echo "apps/web not created yet (M0.5)"; fi

seed: ## seed demo data (once M2.9 exists)
	@if [ -f scripts/seed.py ]; then $(PY) scripts/seed.py; else echo "scripts/seed.py not created yet (M2.9)"; fi

test: ## run pytest
	$(PY) -m pytest $(PYTEST_ARGS)

coverage: ## run pytest with coverage report
	$(PY) -m pytest --cov --cov-report=term-missing $(PYTEST_ARGS)

lint: ## ruff lint + format check
	$(UV) run ruff check .
	$(UV) run ruff format --check .

fmt: ## auto-fix lint and format
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

typecheck: ## mypy strict on v2 packages
	$(UV) run mypy apps/api/veritas_api packages/verifier/veritas_verify packages/sdk-python/veritaslayer

check: lint typecheck coverage web-check ## full local gate

e2e: ## Playwright E2E (once apps/web/e2e exists)
	@if [ -f apps/web/package.json ] && [ -d apps/web/e2e ]; then cd apps/web && npx playwright test; else echo "E2E not created yet (M1.13)"; fi

bench: ## benchmark (once scripts/bench.py exists)
	@if [ -f scripts/bench.py ]; then $(PY) scripts/bench.py; else echo "scripts/bench.py not created yet (M4.8)"; fi

load: ## load test (once scripts/loadtest.py exists)
	@if [ -f scripts/loadtest.py ]; then $(PY) scripts/loadtest.py; else echo "scripts/loadtest.py not created yet (M4.8)"; fi

smoke: ## smoke test (once scripts/smoke.py exists)
	@if [ -f scripts/smoke.py ]; then $(PY) scripts/smoke.py; else echo "scripts/smoke.py not created yet (M2.9)"; fi

reset: ## reset local dev database and data dirs (asks for nothing; local only)
	@if [ -x scripts/pg.sh ]; then ./scripts/pg.sh reset-dev; fi
	rm -rf .data .veritas
