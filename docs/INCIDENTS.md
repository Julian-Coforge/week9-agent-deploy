# Incidents

Any failure that costs more than 30 minutes (PLAN.md §11). Newest first.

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
