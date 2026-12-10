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
| `UW_LLM_BACKEND` | `openai` | `openai` (the OpenAI Responses API, key in `OPENAI_API_KEY`), `bedrock` (the Bedrock Converse API, AWS credentials) or `ollama` (a local Ollama server, no key). Any other value fails with a `ValueError`. |
| `UNDERWRITING_MODEL` | `gpt-6.2-sol` | Model ID for the `openai` backend. It must have a price in `observability/pricing.py`. |
| `UNDERWRITING_EFFORT` | `low` | Reasoning effort: `minimal`, `low`, `medium`, `high`, `xhigh` or `max`. GPT-6.2 Sol rejects `none`. The `bedrock` backend accepts `low` to `max` and fails on any other value before it calls. |
| `UW_BEDROCK_MODEL_ID` | `us.openai.gpt-6.2-sol` | `bedrock` backend only. The inference profile to call; `UNDERWRITING_MODEL` is not used by this backend, because Bedrock cannot invoke the bare model id (PLAN.md D12). Blank means the default. |
| `AWS_REGION` | `us-east-1` | `bedrock` backend only. Passed to boto3 explicitly. Blank means the default. |
| `AWS_PROFILE` | none | `bedrock` backend, local runs only: the profile boto3 signs with (`cohort2-power`). On ECS the task role supplies credentials. |
| `OLLAMA_HOST` | `http://localhost:11434` | `ollama` backend only. Where the Ollama server listens. `ollama:11434` without a scheme also works. |
| `UW_OLLAMA_MODEL` | `llama3.2:3b` | `ollama` backend only. The Ollama model; `UNDERWRITING_MODEL` is not used by this backend. |

To run on Ollama instead (on-prem, $0 per run; see [onprem/README.md](onprem/README.md)):

```bash
ollama pull llama3.2:3b    # once, on a connected machine
UW_LLM_BACKEND=ollama uw run docs/test_input.json --step intake
```

To run on Bedrock (paid, about $0.01 per run by the PLAN.md §4 estimate; sign in first with `aws sso login --sso-session cohort2`):

```bash
AWS_PROFILE=cohort2-power UW_LLM_BACKEND=bedrock uw run docs/test_input.json --step intake --request-timeout 120
```

The first request with a new output schema can take about 90 seconds while Bedrock compiles
the schema, and AWS recommends a read timeout of at least 120 seconds. The default
`--request-timeout` is 60, so pass `--request-timeout 120` on the first run after a prompt or
schema change.

Each run prints the profile, then the model, token counts and cost for every call. Stdout is the log stream on Fargate, so the printed profile and every log line pass through the PII redaction filter (PLAN.md §5): names, dates of birth, national IDs, emails, postcodes and the submitted text show as `[REDACTED]`.

## Running the eval

```bash
uw eval                                   # both backends, 3 repeats, refuses over $1
uw eval --backend ollama --repeats 1      # free: Ollama only
```

`uw eval` runs the intake agent on all three sample applications on each backend, scores every
profile against `eval/expected/`, and writes `eval/results.csv` and `eval/results.md` (see
[eval/README.md](eval/README.md)). The `openai` backend is paid: about $0.02 for 9 runs. Before
any call, the eval works out the worst case (every run using all 3 attempts) and stops if that
is over `--max-cost-usd`. Bedrock is not a `uw eval` backend: its leg ran on Niraj's machine and
is committed as `eval/results_bedrock.csv`. To put every leg in one table (free, no model calls):

```bash
uw eval-merge eval/results.csv eval/results_bedrock.csv   # writes eval/results.md
```

It refuses legs that ran a different input file for the same application, or the same backend
twice.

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

## Release to AWS (owner only)

Every step here changes the shared account or costs money. Only the owner (Niraj) runs them,
each on an explicit go-ahead. The network, ECR repository, cluster, log group and IAM roles
must already exist ([infra/terraform/README.md](infra/terraform/README.md#applying)).

1. Build the arm64 image. The task definitions run on ARM64.

   ```bash
   docker buildx build --platform linux/arm64 --load -t week9-intake:release .
   ```

2. Push it under a new tag, with Power User. Tags are immutable, so each release uses a new one.

   ```bash
   repo="$(terraform -chdir=infra/terraform output -raw repository_url)"
   aws ecr get-login-password --profile cohort2-power --region us-east-1 \
     | docker login --username AWS --password-stdin "${repo%%/*}"
   tag="$(git rev-parse --short HEAD)"
   docker tag week9-intake:release "$repo:$tag"
   docker push "$repo:$tag"
   ```

3. Read the digest. The task definition pins the image by digest, never by tag.

   ```bash
   aws ecr describe-images --profile cohort2-power --region us-east-1 \
     --repository-name cohort2-teamjulian-underwriting --image-ids imageTag="$tag" \
     --query 'imageDetails[0].imageDigest' --output text
   ```

4. Put the OpenAI key into the empty secret from your own shell, once after the secret is
   created. The value never enters Terraform state, the repo, a command line or an assistant's
   context.

   ```bash
   read -rs OPENAI_KEY_VALUE    # paste the key; nothing is echoed
   printf '%s' "$OPENAI_KEY_VALUE" | aws secretsmanager put-secret-value \
     --profile cohort2-power --region us-east-1 \
     --secret-id cohort2-teamjulian-underwriting-openai-api-key --secret-string file:///dev/stdin
   unset OPENAI_KEY_VALUE
   ```

5. Create the task definitions, one per variant, and the OpenAI variant's NAT path, with Admin.
   The OpenAI task calls the address in `openai_base_url` (`infra/terraform/terraform.tfvars`): the Foundry resource's
   endpoint, ending `/openai/v1/`.

   ```bash
   AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply \
     -var image_digest=sha256:<digest> -var enable_openai_variant=true
   ```

6. Start the task, with Admin. The script builds `aws ecs run-task` from the `run_task` output,
   prints it, then runs it. An optional third argument is an input path inside the image.

   ```bash
   scripts/aws_run_task.sh openai cohort2-admin
   scripts/aws_run_task.sh openai cohort2-admin data/applications/app_002_high_risk.json
   ```

7. Read the result, with Power User: the task's exit code, then its log lines.

   ```bash
   aws ecs describe-tasks --profile cohort2-power --region us-east-1 \
     --cluster cohort2-teamjulian-underwriting --tasks <task-arn> \
     --query 'tasks[0].[lastStatus,containers[0].exitCode,stoppedReason]'
   aws logs tail /cohort2-teamjulian-underwriting/intake --profile cohort2-power --region us-east-1 --since 1h
   ```

8. Turn the OpenAI variant off the same hour, with Admin. This destroys the NAT path only.
   Leaving out `image_digest` also removes the task definitions, which cost nothing either way.

   ```bash
   AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -var enable_openai_variant=false
   ```

The Bedrock variant needs no NAT and no key: it reaches Bedrock through the `bedrock-runtime`
endpoint and signs with its task role. No Marketplace step is outstanding: a Converse call to
`us.openai.gpt-6.2-sol` succeeded from `cohort2-power` on 2026-12-08, and the task role's first
call succeeded on Fargate on 2026-12-10 (PLAN.md §4). The image must contain the Bedrock adapter:
one pushed before 2026-12-09 20:53 UTC does not, so repeat steps 1 to 3 from current `main` and use
the new digest. With Admin, apply with that digest and start the task. Read the result as in
step 7; its log streams start with `bedrock/`.

```bash
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -var image_digest=sha256:<digest>
scripts/aws_run_task.sh bedrock cohort2-admin
```

The NAT gateway with its public IP costs about $1.20 a day and the interface endpoints about $1
a day (PLAN.md §4). Run `terraform destroy` when no run is planned. The repository address and
the task ARN contain the account id, so crop it out of any screenshot.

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

The real Bedrock check makes one paid call of a fraction of a cent, so it is marked `eval` as
well as `slow` and runs only on the owner's go-ahead. It skips when `AWS_PROFILE` is not set.

```bash
aws sso login --sso-session cohort2
AWS_PROFILE=cohort2-power pytest -m eval -rs tests/integration/test_real_bedrock.py
```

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
