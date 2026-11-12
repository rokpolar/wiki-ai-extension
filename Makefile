PYTHON ?= .venv/bin/python
LINT_IMPORTS ?= .venv/bin/lint-imports
MYPY ?= .venv/bin/mypy

.PHONY: lint format test contracts contracts-update coverage typecheck

lint:
	cd backend && $(PYTHON) -m ruff check . ../scripts/regenerate-mcp-contracts.py
	cd backend && $(PYTHON) -m ruff format --check . ../scripts/regenerate-mcp-contracts.py
	cd backend && $(LINT_IMPORTS) --no-cache

format:
	cd backend && $(PYTHON) -m ruff format . ../scripts/regenerate-mcp-contracts.py

test:
	cd backend && $(PYTHON) -m pytest -q -p no:cacheprovider

typecheck:
	cd backend && $(MYPY) --no-incremental

contracts:
	cd backend && $(PYTHON) ../scripts/regenerate-mcp-contracts.py --check
	cd backend && $(PYTHON) ../scripts/check-product-projection.py

contracts-update:
	cd backend && $(PYTHON) ../scripts/regenerate-mcp-contracts.py

coverage:
	cd backend && $(PYTHON) -m pytest -q -p no:cacheprovider --cov=app --cov-report=term --cov-report=xml:coverage.xml --cov-report=json:coverage.json
