# Incidents

Any failure that costs more than 30 minutes (PLAN.md §11). Newest first.

## 2026-12-09: the M5 run was blocked because the plan named the wrong key provider (Niraj)

- **Symptom:** The M1b baseline call stopped before any request with the SDK's `Missing
  credentials` error, and nobody had an OpenAI API key to put in `.env`. The M5 Fargate run
  could not start, and more than 30 minutes went on working out which key was meant.
- **Cause:** `docs/PLAN.md` and `CLAUDE.md` say "OpenAI API", but the external-API key for this
  lab is provisioned through Azure Foundry. Nothing written down said so. The Fargate task
  definition also set no base URL, so with a Foundry key it would have called `api.openai.com`
  and failed after the NAT was already up.
- **Evidence:** `uw run docs/test_input.json` with `OPENAI_API_KEY` and `OPENAI_BASE_URL` (the
  Foundry resource's `/openai/v1/` endpoint) in `.env` returned HTTP 200 with no code change:
  548 input and 136 output tokens. The same request from Fargate succeeded once the task
  definition carried the base URL.
- **Fix:** The baseline is recorded as Foundry-hosted (PR 27). The task definition takes
  `OPENAI_BASE_URL` from a required variable, `openai_base_url`, guarded by tests and three
  mutations (PR 28). Still open: reword `docs/PLAN.md` (D15) and `CLAUDE.md` to name Foundry,
  and check the Foundry rate against a bill. `uw` also prints a traceback, not a one-line
  error, when the key is missing.

## 2026-12-09: `make tf-check` never returns on its second run (Niraj)

- **Symptom:** `terraform init -backend=false -input=false` in `infra/terraform` uses a full CPU
  core and never exits. The first run in a clean checkout passes, so CI is not affected.
- **Cause:** Terraform 1.17.3 on darwin_arm64 loops in its module installer when
  `.terraform/modules/modules.json` already lists a local module. Not specific to our code.
- **Evidence:** A root `main.tf` with `module "m" { source = "./modules/m" }` and a one-line
  module reproduces it in an empty directory: the first `init` exits 0, the second is still
  running after 20 seconds. `TF_LOG=trace` ends at `Module installer: begin m`. `terraform get`
  and `init -reconfigure` hang the same way. `init -upgrade` and `validate` do not.
- **Fix:** `make tf-check` runs `init -upgrade`. With exact version pins and the lock file it
  installs the same provider, in 0.4 seconds on a warm cache. If a plain `init` hangs, delete
  `infra/terraform/.terraform/modules/` and run it again.

<!--
## YYYY-MM-DD: short title (owner)

- **Symptom:**
- **Cause:**
- **Evidence:**
- **Fix:**
-->
