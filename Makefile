PYTHON ?= .venv/bin/python
LINT_IMPORTS ?= .venv/bin/lint-imports
MYPY ?= .venv/bin/mypy
# Relative paths (contain '/') become quoted absolute paths so they survive `cd`;
# bare names (python3, mypy) stay as-is for PATH lookup.
resolve_bin = $(if $(findstring /,$(1)),"$(abspath $(1))",$(1))

.PHONY: lint format test contracts contracts-update coverage typecheck shell \
	studio-lint studio-test studio-build studio-openapi studio-contracts studio-check

lint:
	cd backend && $(PYTHON) -m ruff check . ../scripts
	cd backend && $(PYTHON) -m ruff format --check . ../scripts
	cd backend && $(LINT_IMPORTS) --no-cache

format:
	cd backend && $(PYTHON) -m ruff format . ../scripts

test:
	cd backend && $(PYTHON) -m pytest -q -p no:cacheprovider

typecheck:
	cd backend && $(MYPY) --no-incremental

shell:
	git ls-files '*.sh' | xargs -n1 bash -n

contracts:
	cd backend && $(PYTHON) ../scripts/regenerate-mcp-contracts.py --check
	cd backend && $(PYTHON) ../scripts/check-product-projection.py

contracts-update:
	cd backend && $(PYTHON) ../scripts/regenerate-mcp-contracts.py

coverage:
	cd backend && $(PYTHON) -m pytest -q -p no:cacheprovider --cov=app --cov-report=term --cov-report=xml:coverage.xml --cov-report=json:coverage.json

studio-lint:
	cd prototypes/build-studio/backend && $(call resolve_bin,$(PYTHON)) -m ruff check app tests
	cd prototypes/build-studio/backend && $(call resolve_bin,$(LINT_IMPORTS)) --no-cache
	cd prototypes/build-studio/backend && $(call resolve_bin,$(MYPY)) --no-incremental app

studio-test:
	cd prototypes/build-studio/backend && $(call resolve_bin,$(PYTHON)) -m pytest -q -p no:cacheprovider
	cd prototypes/build-studio && npm test

studio-build:
	cd prototypes/build-studio && npm run build

studio-openapi:
	@cd prototypes/build-studio/backend && $(call resolve_bin,$(PYTHON)) -m app.api.export_openapi

studio-contracts:
	cd prototypes/build-studio/backend && PYTHON=$(call resolve_bin,$(PYTHON)) node ../scripts/ops/check-api-contracts.mjs

studio-check: studio-lint studio-build studio-test studio-contracts
