# One entry point so Julian, Niraj and CI run the same commands.
# The CI quality job calls these targets, so local and CI cannot drift.

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
IMAGE  ?= week9-intake:local
# The image `make image-check` inspects; an exported UW_IMAGE wins.
UW_IMAGE ?= $(IMAGE)

# Simulated air-gap (WEE-11, PLAN.md §2b). Stage online, then everything else runs offline.
AIRGAP_NET    ?= uw-airgap
# Pinned by digest like the Dockerfile's base; tagged locally so `docker save` has a plain name.
OLLAMA_IMAGE  ?= ollama/ollama:0.40.21@sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd
OLLAMA_STAGED ?= uw-ollama:staged
OLLAMA_VOLUME ?= uw-ollama-models
# The models the Ollama Mac app already pulled (M3). Only llama3.2:3b is copied (its manifest
# and the blobs it lists), so nothing is downloaded twice and other local models stay out.
OLLAMA_MODELS_DIR ?= $(HOME)/.ollama/models
OLLAMA_MANIFEST   ?= manifests/registry.ollama.ai/library/llama3.2/3b
ARTEFACTS     ?= onprem/artefacts
PLATFORM      ?= $(shell docker version --format '{{.Server.Os}}/{{.Server.Arch}}' 2>/dev/null)
# Runs inside the Ollama image: copy the manifest, then every sha256 blob it names.
STAGE_MODEL_SCRIPT := set -eu; m=$(OLLAMA_MANIFEST); dst=/root/.ollama/models; \
  mkdir -p "$$dst/$$(dirname $$m)" "$$dst/blobs"; cp "/staged/$$m" "$$dst/$$m"; \
  for d in $$(grep -o "sha256:[0-9a-f]*" "/staged/$$m" | sort -u); do \
    cp "/staged/blobs/$$(echo $$d | tr : -)" "$$dst/blobs/"; done
AIRGAP_RUN    := docker run --rm --read-only --tmpfs /tmp --network $(AIRGAP_NET) \
                 --env OLLAMA_HOST=http://ollama:11434 --env UW_LLM_BACKEND=ollama

.PHONY: help install setup fmt lint typecheck test test-slow audit check mutation tf-check image image-check \
        airgap-stage airgap-up airgap-run airgap-check airgap-down clean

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

airgap-stage: image ## (online) Save both images to onprem/artefacts and copy llama3.2:3b into a volume
	@test -f $(OLLAMA_MODELS_DIR)/$(OLLAMA_MANIFEST) || { \
	  echo "llama3.2:3b not found in $(OLLAMA_MODELS_DIR); run: ollama pull llama3.2:3b" >&2; exit 1; }
	mkdir -p $(ARTEFACTS)
	docker pull --platform $(PLATFORM) $(OLLAMA_IMAGE)
	docker tag $(OLLAMA_IMAGE) $(OLLAMA_STAGED)
	docker save --platform $(PLATFORM) --output $(ARTEFACTS)/intake.tar $(IMAGE)
	docker save --platform $(PLATFORM) --output $(ARTEFACTS)/ollama.tar $(OLLAMA_STAGED)
	docker volume create $(OLLAMA_VOLUME)
	docker run --rm --network none --entrypoint sh \
	  --volume $(OLLAMA_MODELS_DIR):/staged:ro --volume $(OLLAMA_VOLUME):/root/.ollama/models \
	  $(OLLAMA_STAGED) -c '$(STAGE_MODEL_SCRIPT)'
	docker run --rm --network none --entrypoint du \
	  --volume $(OLLAMA_VOLUME):/root/.ollama/models $(OLLAMA_STAGED) -sh /root/.ollama/models

airgap-up: ## (offline) Load the images from tarballs, create the internal network, start Ollama on it
	-docker image rm $(IMAGE) $(OLLAMA_STAGED)
	docker load --input $(ARTEFACTS)/intake.tar
	docker load --input $(ARTEFACTS)/ollama.tar
	docker network create --internal $(AIRGAP_NET)
	docker run --detach --name uw-ollama --network $(AIRGAP_NET) --network-alias ollama \
	  --volume $(OLLAMA_VOLUME):/root/.ollama/models $(OLLAMA_STAGED)
	@for attempt in 1 2 3 4 5 6 7 8 9 10; do \
	  docker exec uw-ollama ollama list >/dev/null 2>&1 && break; sleep 1; done
	docker exec uw-ollama ollama list
	docker network inspect --format 'Name: {{.Name}}  Internal: {{.Internal}}' $(AIRGAP_NET)

airgap-run: ## Run the air-gap probe, then intake on the frozen test input, inside uw-airgap
	$(AIRGAP_RUN) $(IMAGE) probe-airgap
	$(AIRGAP_RUN) $(IMAGE) run docs/test_input.json --step intake --request-timeout 300

airgap-check: ## Slow tests against the running air-gap (after airgap-up)
	UW_AIRGAP_IMAGE=$(IMAGE) $(BIN)/pytest -m slow -rs tests/integration/test_airgap.py

airgap-down: ## Stop Ollama and remove the network (keeps the model volume and tarballs)
	-docker rm --force uw-ollama
	-docker network rm $(AIRGAP_NET)

clean: ## Remove caches
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
