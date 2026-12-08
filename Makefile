# One entry point so Julian, Niraj and CI run the same commands.
# `make check` runs what the CI quality job runs, in the same order.

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
IMAGE  ?= week9-intake:local

.PHONY: help setup fmt lint typecheck test test-slow cov audit check tf-check image clean

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

setup: ## Create .venv, install dev tools, enable the git hook
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install --upgrade pip
	$(BIN)/pip install -e ".[dev]"
	git config core.hooksPath .githooks
	@test -f .env || { cp .env.example .env; echo "Created .env from .env.example; fill in your keys."; }

fmt: ## Format code in place
	$(BIN)/ruff format .
	$(BIN)/ruff check --fix .

lint: ## Format check and lint (no changes)
	$(BIN)/ruff format --check .
	$(BIN)/ruff check .

typecheck: ## mypy --strict
	$(BIN)/mypy --strict src tests

test: ## Fast, free tests (no network, no paid calls)
	$(BIN)/pytest -rs

test-slow: ## Tests against real Ollama / Bedrock / Docker (local only)
	$(BIN)/pytest -m slow -rs

cov: ## Fast tests with coverage report
	$(BIN)/pytest -rs --cov=underwriting --cov-report=term-missing

audit: ## Known-vulnerability scan of installed dependencies
	$(BIN)/pip-audit --skip-editable

check: lint typecheck test audit ## Everything the CI quality job runs

tf-check: ## terraform fmt and validate (needs terraform installed)
	terraform -chdir=infra/terraform fmt -check -recursive
	terraform -chdir=infra/terraform init -backend=false -input=false
	terraform -chdir=infra/terraform validate

image: ## Build the intake image (needs the Dockerfile from M5)
	docker buildx build --load -t $(IMAGE) .

clean: ## Remove caches
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
