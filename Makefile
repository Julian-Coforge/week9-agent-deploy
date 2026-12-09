# One entry point so Julian, Niraj and CI run the same commands.
# The CI quality job calls these targets, so local and CI cannot drift.

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
IMAGE  ?= week9-intake:local
# The image `make image-check` inspects; an exported UW_IMAGE wins.
UW_IMAGE ?= $(IMAGE)

.PHONY: help install setup fmt lint typecheck test test-slow audit check mutation tf-check image image-check clean

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

install: ## Create .venv and install the pinned dev tools (what CI runs)
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install --upgrade pip
	$(BIN)/pip install -e ".[dev]"

setup: install ## install, then enable the git hook and create .env
	git config core.hooksPath .githooks
	@test -f .env || { cp .env.example .env; echo "Created .env from .env.example; fill in your keys."; }

fmt: ## Format code in place
	$(BIN)/ruff format .
	$(BIN)/ruff check --fix .

lint: ## Format check and lint (no changes)
	$(BIN)/ruff format --check .
	$(BIN)/ruff check .

typecheck: ## mypy --strict, then pyright strict (the checker Pylance runs in the editor)
	$(BIN)/mypy --strict src tests scripts
	$(BIN)/pyright --pythonpath $(BIN)/python

test: ## Fast, free tests with the branch-coverage floor (no network, no paid calls)
	$(BIN)/pytest -rs --cov --cov-report=term-missing

test-slow: ## Tests against real Ollama / Bedrock / Docker (local only, never paid models)
	$(BIN)/pytest -m "slow and not eval" -rs

audit: ## Known-vulnerability scan of installed dependencies
	$(BIN)/pip-audit --skip-editable

check: lint typecheck test audit ## Everything the CI quality job runs

mutation: ## Break each guarded rule in mutations.toml and check the fast tests notice
	$(BIN)/python scripts/mutation_check.py

tf-check: ## terraform fmt and validate (needs terraform installed)
	terraform -chdir=infra/terraform fmt -check -recursive
	# -upgrade: on Terraform 1.17.3 a second plain init with a local module already installed
	# never returns (docs/INCIDENTS.md, 2026-12-09). Versions are pinned exactly, so nothing upgrades.
	terraform -chdir=infra/terraform init -backend=false -input=false -upgrade
	terraform -chdir=infra/terraform validate

image: ## Build the intake image
	docker buildx build --load -t $(IMAGE) .

image-check: ## Check a built image: no .env, non-root user, starts read-only (slow, needs Docker)
	UW_IMAGE=$(UW_IMAGE) $(BIN)/pytest -m slow -rs tests/integration/test_image.py

clean: ## Remove caches
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
