.PHONY: setup migrate seed run test

PYTHON ?= python3
VENV ?= .venv
VENV_BIN = $(VENV)/bin
ifeq ($(OS),Windows_NT)
	VENV_BIN = $(VENV)/Scripts
endif

setup:    ## create a virtual environment and install dependencies
	$(PYTHON) -m venv $(VENV)
	$(VENV_BIN)/pip install --upgrade pip
	$(VENV_BIN)/pip install -r requirements.txt

migrate:  ## create every table your service needs, on an empty database
	$(VENV_BIN)/alembic upgrade head

seed:     ## load the raw rows (Term 1)
	$(VENV_BIN)/python seed/load_seed.py

run:      ## start the API on http://localhost:8000
	$(VENV_BIN)/uvicorn app.main:app --host 0.0.0.0 --port 8000

test:     ## run unit, security, integration, and public tests
	$(VENV_BIN)/pytest tests/unit tests/security tests/integration -v
	@if [ -n "$(DATABASE_URL)" ] && [ -n "$(BASE_URL)" ]; then \
		$(VENV_BIN)/pytest tests/public -v; \
	else \
		echo "Skipping tests/public (set BASE_URL and DATABASE_URL against a running service to include them)"; \
	fi
