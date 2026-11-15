PYTHON ?= .venv/bin/python
LINT_IMPORTS ?= .venv/bin/lint-imports
MYPY ?= .venv/bin/mypy

.PHONY: lint format test contracts contracts-update coverage typecheck shell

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
