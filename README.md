# week9-agent-deploy

Week 9 lab: deploy the intake agent from the Week 8 multi-agent underwriting pipeline to AWS (ECR + ECS/Fargate, OpenAI API and Bedrock variants, both on GPT-6.2 Sol) and to a simulated air-gapped on-prem environment (Ollama), then document and compare both. See [docs/PLAN.md](docs/PLAN.md).

## Setup (same on both machines)

Needs Python 3.12+ and Docker Desktop. Terraform 1.17.3 exactly is only needed for the AWS half.

```bash
make setup                 # .venv, pinned dev tools, git hook, .env from .env.example
source .venv/bin/activate
make check                 # what CI runs: format check, lint, mypy --strict, pyright strict, fast tests with coverage, pip-audit
```

`make help` lists every target. The git hook blocks commits on `main`, runs ruff, and refuses staged secret, key, Terraform state and oversized files.

## Running the intake agent

```bash
uw run docs/test_input.json --step intake
```

`.env` picks the backend and model. `cli.build_llm` is the only place the backend is chosen.

| Variable | Default | Meaning |
|---|---|---|
| `UW_LLM_BACKEND` | `openai` | `openai` (the OpenAI Responses API, key in `OPENAI_API_KEY`) or `ollama` (a local Ollama server, no key); `bedrock` arrives in M6. Any other value fails with a `ValueError`. |
| `UNDERWRITING_MODEL` | `gpt-6.2-sol` | Model ID passed to the backend. It must have a price in `observability/pricing.py`. |
| `UNDERWRITING_EFFORT` | `low` | Reasoning effort: `minimal`, `low`, `medium`, `high`, `xhigh` or `max`. GPT-6.2 Sol rejects `none`. |
| `OLLAMA_HOST` | `http://localhost:11434` | `ollama` backend only. Where the Ollama server listens. `ollama:11434` without a scheme also works. |
| `UW_OLLAMA_MODEL` | `llama3.2:3b` | `ollama` backend only. The Ollama model; `UNDERWRITING_MODEL` is not used by this backend. |

To run on Ollama instead (on-prem, $0 per run; see [onprem/README.md](onprem/README.md)):

```bash
ollama pull llama3.2:3b    # once, on a connected machine
UW_LLM_BACKEND=ollama uw run docs/test_input.json --step intake
```

Each run prints the profile, then the model, token counts and cost for every call. Stdout is the log stream on Fargate, so the printed profile and every log line pass through the PII redaction filter (PLAN.md §5): names, dates of birth, national IDs, emails, postcodes and the submitted text show as `[REDACTED]`.

## Running the intake image

```bash
make image                 # build week9-intake:local from the Dockerfile
make image-check           # check it: no .env inside, non-root user, starts read-only
docker run --rm --read-only --env-file .env week9-intake:local run docs/test_input.json
```

The entrypoint is `uw`, so everything after the image name is a `uw` argument. The image holds
no secrets: `--env-file .env` passes the keys at run time, and the run calls the real model.
`IMAGE=<tag>` builds or checks another tag. The base is `python:3.12-slim` pinned by its
multi-arch digest, so the same Dockerfile builds arm64 on a Mac and amd64 in CI.

## Layout

```
src/underwriting/   vendored Week 8 intake slice (M0) + new Ollama/Bedrock adapters
tests/unit/         fast tests, fakes only, run in CI
tests/integration/  real Ollama / Bedrock / Docker, marked slow, local only
tests/eval/         paid real-model checks, marked eval, never run by make test-slow or CI
infra/terraform/    AWS IAM, VPC, endpoints, ECR, ECS (Niraj)
onprem/             air-gap network, staging and probe scripts (Julian)
eval/               expected profiles and results
data/applications/  the three frozen Week 8 sample apps, hashes in data/README.md (M0)
docs/               plan, architecture diagram, deployment doc, incidents
.claude/skills/     shared Claude Code skills
```

## Tests

Test-first, Arrange-Act-Assert, one behaviour and few asserts per test: one is the ideal, four the limit (PLAN.md §8).

| Command | Runs |
|---|---|
| `make test` | fast tests (default `-m "not slow and not eval"`) with the branch-coverage floor |
| `make mutation` | breaks each rule in `mutations.toml` and checks the fast tests fail |
| `make test-slow` | tests marked `slow` against real local services, leaving out paid `eval` tests |
| `make image-check` | the `slow` image tests against a built image (`IMAGE`, default `week9-intake:local`) |
| `pytest -m eval` | paid model calls, manual only |

Fast tests cannot open a connection or see `OPENAI_*`, `ANTHROPIC_*`, `AWS_*` or `OLLAMA_*` variables
(`tests/conftest.py`). A test that needs a real service is marked `slow` or `eval`. Warnings
fail the run. When you add a guardrail, add a mutation for it to `mutations.toml` in the same branch.

## CI

`.github/workflows/ci.yml` runs on every push and every PR to `main`, with no cloud credentials:

1. **quality** on Python 3.12 and 3.14: `make lint`, `make typecheck`, `make test`, `make audit` (the same targets `make check` runs)
2. **mutation**: `make mutation`, after quality passes
3. **terraform**: fmt and validate with Terraform 1.17.3, the version `infra/terraform/versions.tf` requires
4. **image**: plants a canary `.env`, builds the image, then `make image-check` on it

Dependabot proposes weekly updates to the pins in `pyproject.toml`, to the actions, and to the
base image digest in the `Dockerfile`.

## Claude Code

[CLAUDE.md](CLAUDE.md) holds the shared instructions, and `.claude/skills/` holds the nine shared skills, listed in the CLAUDE.md skills table. Claude Code loads both automatically in this repo, so both of us get the same behaviour.

## Docs

- [docs/PLAN.md](docs/PLAN.md): plan, milestones, rubric checklist
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): deployment and access-control doc (M8)
- [docs/INCIDENTS.md](docs/INCIDENTS.md): incident write-ups
- [docs/test_input.json](docs/test_input.json): shared test input for both deployments
