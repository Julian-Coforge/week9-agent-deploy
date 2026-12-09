# CLAUDE.md

Shared instructions for Claude Code. Julian and Niraj both work from this file, so keep it
short and change it by PR like any other code.

## Project

Week 9 lab: deploy the **intake agent** from the Week 8 underwriting pipeline three ways
behind one `LLMClient` port: OpenAI API and Bedrock on AWS (ECR + ECS/Fargate), both on GPT-6.2 Sol, and
Ollama on a simulated air-gapped on-prem network. Source of truth: `docs/PLAN.md`.

- **Julian** owns on-prem: `OllamaLLM`, `onprem/`, air-gap proof, eval harness, CI.
- **Niraj** owns AWS: Dockerfile, `infra/terraform/`, `BedrockLLM`, ECR push, Fargate runs.
- Shared foundation (M0 to M2) first, then the halves run in parallel. Tickets: Linear WEE-5 to WEE-15.

## Skills (in `.claude/skills/`, loaded automatically in this repo)

Use them on every task. Do not substitute personal variants.

| Skill | Use for |
|---|---|
| `production-code-standards` | Planning, writing and reviewing any code: pure core, thin edges, injected deps, one adapter per vendor, prompts module, typed and named code |
| `aaa-unit-testing` | Every test: TDD loop, one behaviour and few asserts per test (four at most), `test_<unit>_<condition>_<expected>`, fakes over mocks, `slow`/`eval` markers, strict xfail |
| `fde-engineering-patterns` | Choosing patterns (resilience, config, observability, security). Pick the smallest set that addresses the forces |
| `change-discipline` | Starting a task and before every commit: one purpose per branch, small commits that each pass the tests, files staged by name, a failing test before every bug fix |
| `strict-gates` | Adding or loosening a check: lint, format, strict types, warnings as errors, coverage floor, pins, hooks, CI order. Every exception names its rule and gives a reason |
| `test-isolation` | Any test of code that reaches outside the process: the network and credential guard, scripted fakes passed in, injected time, `slow` tests that skip with a named reason |
| `architecture-tests` | Any "only X may" or "never import" rule: turn it into a test with the exact allowed set, plus a meta-test that the scanner sees every import form |
| `mutation-check` | Every new guardrail or business rule: declare a break by hand and check the fast tests fail. A survivor is a missing test |
| `quality-audit` | Reviewing the repo's quality mechanisms without changing it: what is enforced, what is only written down, and which gap to close first |

## Commands

```bash
make setup        # once per clone: .venv, pinned tools, git hook, .env from .env.example
make check        # before every commit: ruff format check, ruff, mypy --strict, pyright strict, fast tests with coverage floor, pip-audit
make test         # fast tests only (default markers: not slow and not eval)
make test-slow    # real Ollama / Bedrock / Docker, local only; skips paid `eval` tests
make mutation     # breaks each rule in mutations.toml; every one must be killed by the fast tests
make tf-check     # terraform fmt + validate
```

## Rules

**Workflow**
- Test first. Write one failing AAA test, see it fail for the right reason, then write the least code to pass. Commit the test with or before the code.
- Never commit on `main`. One short-lived branch per ticket (`feat/ollama-adapter`, `infra/vpc`), merged by PR reviewed by the other person.
- Run `make check` before saying work is done. Report failures as they are; never skip or delete a test to get green (use `xfail(strict=True, reason=...)` for known bugs).
- Do the ticket in front of you. Don't implement other milestones' work or the other person's half.

**Code**
- Layout: `src/underwriting/` (vendored Week 8 intake slice only), new adapters in `src/underwriting/adapters/`, prompts in `src/underwriting/prompts/`. Dependencies go in `pyproject.toml` with exact pins; there is no `requirements.txt`.
- The core (`domain`, `agents`, `pipeline`) never imports `adapters`, `cli`, `anthropic`, `openai`, `boto3` or `botocore`. `tests/test_style_guard.py` enforces this and the AAA rules.
- Backend is chosen only in `cli.build_llm` via `UW_LLM_BACKEND=openai|bedrock|ollama`.
- Every LLM call logs `model_id`, tokens, `cost_usd`, `backend`, `run_id`. Unpriced models must fail loudly.

**Security and cost**
- Never read, print or commit `.env`, keys, or AWS account IDs. Secrets come from `.env` locally and Secrets Manager on AWS.
- No national IDs or other PII in logs; the redaction filter (M2) must cover every handler.
- IAM: no `*` in Action. No `*` in Resource except two named cases: `ecr:GetAuthorizationToken`, and the `:log-stream:*` suffix on the one intake log group. Every permission gets a justification row in `docs/DEPLOYMENT.md`.
- The AWS account is shared with other teams. Every named resource starts with `cohort2-teamjulian-underwriting` and carries the tags `Cohort=cohort2`, `Team=teamjulian`, `Project=underwriting`. Never touch a resource outside the prefix.
- Tests and CI never call a paid model or hold cloud credentials. Paid tests are marked `eval`.
- Never run `terraform apply`, `terraform destroy`, `aws ... run-task` or `docker push` without the owner's explicit go-ahead. Use the Admin role only for `terraform apply`, `terraform destroy` and `run-task`, plus two uses that change nothing and that Power User is denied: `terraform plan`, and read-only IAM calls (`aws iam get-*` and `list-*`, or the IAM console) on roles under the prefix. Every Admin command, read-only ones included, waits for the owner's go-ahead. Everything else runs under Power User. Always pass `--profile`. Remind the owner to destroy idle infrastructure (endpoints cost about $1.20 a day).

**Docs**
- Update `README.md` and `docs/PLAN.md` when behaviour or setup changes.
- Failures that cost more than 30 minutes go in `docs/INCIDENTS.md`.
