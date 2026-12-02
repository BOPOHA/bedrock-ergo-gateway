UV ?= uv
VENV := .venv
VENV_BIN := $(VENV)/bin
VENV_PYTHON := $(VENV_BIN)/python

.PHONY: build lock run run-openai test lint format dist clean

build:
	$(UV) sync --extra dev

lock:
	$(UV) lock

run: build
	@if [ -f .env ]; then set -a; . ./.env; set +a; fi; exec $(VENV_BIN)/bedrock-ergo-claude $(ARGS)

run-openai: build
	@if [ -f .env ]; then set -a; . ./.env; set +a; fi; exec $(VENV_BIN)/bedrock-ergo-gateway $(ARGS)

test: build
	$(VENV_PYTHON) -m pytest

lint: build
	$(VENV_BIN)/ruff check .
	$(VENV_BIN)/ruff format --check .

format: build
	$(VENV_BIN)/ruff check --fix .
	$(VENV_BIN)/ruff format .

dist: build
	$(VENV_PYTHON) -m build
	$(VENV_PYTHON) -m twine check dist/*

clean:
	rm -rf $(VENV) __pycache__ tests/__pycache__ .pytest_cache .ruff_cache .coverage htmlcov dist build *.egg-info