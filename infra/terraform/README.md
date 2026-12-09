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
    ├── iam/        # four roles, their inline policies, the empty OpenAI secret
    │   └── policies/*.json.tftpl   # one source for Terraform and for tests/unit/test_iam_policies.py
    ├── network/    # VPC 10.90.0.0/16, private-bedrock subnet and route table, task and endpoint security groups
    ├── endpoints/  # interface endpoints ecr.api, ecr.dkr, logs; S3 gateway endpoint
    └── nat/        # OpenAI variant only: internet gateway, NAT, public and private-openai subnets, secretsmanager endpoint
```

Planned modules (PLAN.md §2a, §9, §10): `ecr`, `ecs`.

The root writes the VPC range, the one AZ (`us-east-1a`) and a table of subnet ranges once, as locals in `main.tf`. Each subnet is a /24 of the VPC.

## Rules the fast tests enforce

- Every resource name starts with `cohort2-teamjulian-underwriting`. The literal is written once, as `local.prefix` in `main.tf`. The log group is `/cohort2-teamjulian-underwriting/intake`.
- Every resource carries the provider default tags `Cohort=cohort2`, `Team=teamjulian`, `Project=underwriting`, `owner=<var.owner>`, `env=lab`.
- `modules/iam/main.tf` holds one map, `local.role_policies`, that says which role gets which policy template.
- No `aws_secretsmanager_secret_version` resource. The owner puts the key value from their own shell, so the value never enters Terraform state.
- No AWS account id in the repo. Terraform reads it from `aws_caller_identity` at apply time.
- Every resource has a `name` or a `Name` tag, and it starts with the prefix. `aws_route` and `aws_route_table_association` are exempt: they take neither.
- The VPC range overlaps none of the ranges already taken in the shared account, and DNS support and hostnames are on.
- Security group rules are standalone `aws_vpc_security_group_ingress_rule` and `aws_vpc_security_group_egress_rule` resources, and routes are standalone `aws_route` resources. No inline `ingress`, `egress` or `route` blocks, and no `aws_security_group_rule`.
- No task security group has an ingress rule. The only group that admits anything is the endpoint group: tcp 443 from the Bedrock task group, and from the OpenAI task group when the NAT module exists. The endpoint group has no egress rule.
- The Bedrock task group sends tcp 443 only, to the endpoint group and to the region's S3 prefix list. The OpenAI task group sends tcp 443 only, to `0.0.0.0/0`.
- The interface endpoints are exactly `ecr.api`, `ecr.dkr` and `logs` (plus `secretsmanager` in `modules/nat`), each with private DNS on and the endpoint group. The S3 gateway endpoint attaches to the private-bedrock route table only.
- Every `aws_route` lives in `modules/nat` on a route table declared there, and the root gives that module no private-bedrock resource, so the private-bedrock route table never has a default route.
- Internet gateways, NAT gateways, Elastic IPs and routes appear in `modules/nat` only. The root creates that module only when `enable_openai_variant` is true, and the variable defaults to `false`.

The guards are in `tests/unit/test_iam_policies.py` and `tests/unit/test_terraform_guards.py`. The second file parses the `.tf` files with `python-hcl2`, a dev dependency. `make mutation` breaks each rule one way and checks a fast test fails.

## Applying

Only the owner applies, with the Admin profile, on an explicit go-ahead. IAM and the secret go first, before any compute exists:

```bash
cp terraform.tfvars.example terraform.tfvars   # set owner
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -target=module.iam
```

No module reads `module.iam`, and `module.iam` reads no other module, so `-target=module.iam` still creates IAM and nothing else.

A plain `apply` adds the network and the endpoints, the Bedrock path. The OpenAI variant's internet path is off by default. Turn it on for the demo and off again straight after, which destroys only `module.nat`:

```bash
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -var enable_openai_variant=true
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -var enable_openai_variant=false
```

Idle infrastructure costs money. The interface endpoints cost about $1 a day while they exist, and the NAT gateway with its public IP about $1.20 a day (PLAN.md §4). Destroy them when no run is planned.

State stays local to Niraj (`*.tfstate` is gitignored). Run `terraform destroy` at the end of each milestone that does not need the infrastructure.
