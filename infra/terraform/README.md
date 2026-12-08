# infra/terraform (owner: Niraj, M5 and M6)

Terraform for the AWS half. Nothing here yet; CI's `terraform` job skips until the first `.tf` file lands, then runs `fmt -check`, `init -backend=false` and `validate` with no AWS credentials.

Planned layout (PLAN.md §2a, §9, §10):

```
infra/terraform/
├── main.tf, variables.tf, outputs.tf, versions.tf   # root: region us-east-1, default tags
├── terraform.tfvars.example                          # copy to terraform.tfvars (gitignored)
└── modules/
    ├── iam/        # execution role, task role per variant (applied first: -target=module.iam)
    ├── network/    # VPC, 1 AZ, private subnet (no IGW route), task SG, endpoint SG
    ├── endpoints/  # ecr.api, ecr.dkr, logs, secretsmanager, bedrock-runtime + S3 gateway
    ├── ecr/        # immutable tags, scan on push, force_delete
    ├── ecs/        # cluster, log group /week9/intake (7 days), task definitions per variant
    └── nat/        # temporary NAT for the anthropic variant, behind a variable
```

Every resource carries `project=week9-agent-deploy`, `owner=<name>`, `env=lab`. State stays local to Niraj (`*.tfstate` is gitignored). Run `terraform destroy` at the end of each milestone that does not need the infrastructure.
