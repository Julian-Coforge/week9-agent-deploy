# infra/terraform (owner: Niraj, M5 and M6)

Terraform for the AWS half. `make tf-check` runs `fmt -check`, `init` and `validate` with no AWS credentials, and CI's `terraform` job does the same.

Terraform is pinned to 1.17.3 and the AWS provider to 6.75.0 in `versions.tf`. `.terraform.lock.hcl` holds provider hashes for `linux_amd64` (CI) and `darwin_arm64` (laptops).

## What exists

```
infra/terraform/
├── versions.tf, main.tf, variables.tf, outputs.tf   # root: region us-east-1, default tags, local.prefix
├── terraform.tfvars.example                          # copy to terraform.tfvars (gitignored)
├── .terraform.lock.hcl
└── modules/
    └── iam/        # four roles, their inline policies, the empty OpenAI secret
        └── policies/*.json.tftpl   # one source for Terraform and for tests/unit/test_iam_policies.py
```

Planned modules (PLAN.md §2a, §9, §10): `network`, `endpoints`, `ecr`, `ecs`, `nat`.

## Rules the fast tests enforce

- Every resource name starts with `cohort2-teamjulian-underwriting`. The literal is written once, as `local.prefix` in `main.tf`. The log group is `/cohort2-teamjulian-underwriting/intake`.
- Every resource carries the provider default tags `Cohort=cohort2`, `Team=teamjulian`, `Project=underwriting`, `owner=<var.owner>`, `env=lab`.
- `modules/iam/main.tf` holds one map, `local.role_policies`, that says which role gets which policy template.
- No `aws_secretsmanager_secret_version` resource. The owner puts the key value from their own shell, so the value never enters Terraform state.
- No AWS account id in the repo. Terraform reads it from `aws_caller_identity` at apply time.

The guards are in `tests/unit/test_iam_policies.py` and `tests/unit/test_terraform_guards.py`. The second file parses the `.tf` files with `python-hcl2`, a dev dependency.

## Applying

Only the owner applies, with the Admin profile, on an explicit go-ahead. IAM and the secret go first, before any compute exists:

```bash
cp terraform.tfvars.example terraform.tfvars   # set owner
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -target=module.iam
```

State stays local to Niraj (`*.tfstate` is gitignored). Run `terraform destroy` at the end of each milestone that does not need the infrastructure.
