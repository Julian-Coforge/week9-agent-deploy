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
    ├── endpoints/  # interface endpoints bedrock-runtime, ecr.api, ecr.dkr, logs; S3 gateway endpoint
    │   └── policies/*.json.tftpl   # bedrock-runtime's endpoint policy, also read by tests/unit/test_iam_policies.py
    ├── nat/        # OpenAI variant only: internet gateway, NAT, public and private-openai subnets, secretsmanager endpoint
    ├── ecr/        # the one image repository: immutable tags, scan on push, force_delete
    └── ecs/        # cluster, log group, one task definition per task variant (openai, bedrock) once image_digest is set
        └── container_definitions/*.json.tftpl   # one source for Terraform and for tests/unit/test_container_definitions.py
```

`outputs.tf` gives `repository_url` for the push, and `run_task`, the one output `scripts/aws_run_task.sh` reads.

The root writes the VPC range, the one AZ (`us-east-1a`) and a table of subnet ranges once, as locals in `main.tf`. Each subnet is a /24 of the VPC. It also names the Bedrock inference profile `us.openai.gpt-6.2-sol` once and builds the two ARNs the Bedrock task may invoke: the profile, and the `openai.gpt-6.2-sol` foundation model in us-east-1, the one Region the profile routes to from us-east-1 (PLAN.md §9). The IAM module, the endpoints module and the Bedrock container all read those locals.

## Rules the fast tests enforce

- Every resource name starts with `cohort2-teamjulian-underwriting`. The literal is written once, as `local.prefix` in `main.tf`. The log group is `/cohort2-teamjulian-underwriting/intake`.
- Every resource carries the provider default tags `Cohort=cohort2`, `Team=teamjulian`, `Project=underwriting`, `owner=<var.owner>`, `env=lab`.
- `modules/iam/main.tf` holds one map, `local.role_policies`, that says which role gets which policy template. Only `task_bedrock` calls an AWS API: `bedrock:InvokeModel` on the two Bedrock ARNs and nothing else.
- No `aws_secretsmanager_secret_version` resource. The owner puts the key value from their own shell, so the value never enters Terraform state.
- No AWS account id in the repo. Terraform reads it from `aws_caller_identity` at apply time.
- Every resource has a `name`, a `family` (task definitions) or a `Name` tag, and it starts with the prefix. `aws_route` and `aws_route_table_association` are exempt: they take neither. The one name that starts with `/` instead is the log group's, `/${var.prefix}/intake`, on `aws_cloudwatch_log_group` only.
- The VPC range overlaps none of the ranges already taken in the shared account, and DNS support and hostnames are on.
- Security group rules are standalone `aws_vpc_security_group_ingress_rule` and `aws_vpc_security_group_egress_rule` resources, and routes are standalone `aws_route` resources. No inline `ingress`, `egress` or `route` blocks, and no `aws_security_group_rule`.
- No task security group has an ingress rule. The only group that admits anything is the endpoint group: tcp 443 from the Bedrock task group, and from the OpenAI task group when the NAT module exists. The endpoint group has no egress rule.
- The Bedrock task group sends tcp 443 only, to the endpoint group and to the region's S3 prefix list. The OpenAI task group sends tcp 443 only, to `0.0.0.0/0`.
- The interface endpoints are exactly `bedrock-runtime`, `ecr.api`, `ecr.dkr` and `logs` (plus `secretsmanager` in `modules/nat`), each with private DNS on and the endpoint group. The S3 gateway endpoint attaches to the private-bedrock route table only.
- `modules/endpoints/main.tf` holds one map, `local.interface_endpoints`, from service to its endpoint policy template or null. Only `bedrock-runtime` has a policy: `bedrock:InvokeModel` on the same two ARNs as the Bedrock task role, both modules fed from the same root locals.
- Every `aws_route` lives in `modules/nat` on a route table declared there, and the root gives that module no private-bedrock resource, so the private-bedrock route table never has a default route.
- Internet gateways, NAT gateways, Elastic IPs and routes appear in `modules/nat` only. The root creates that module only when `enable_openai_variant` is true, and the variable defaults to `false`.
- The ECR repository has immutable tags, scan on push and `force_delete`, and is named exactly the prefix, the name in the execution roles' pull ARN.
- The log group keeps logs for 7 days, and its name matches the execution roles' log ARN.
- `modules/ecs/main.tf` holds one map, `local.task_variants`, that says which roles each task variant runs under. Each variant has one container template, and the templates use exactly the values the module passes.
- Task definitions exist only when `image_digest` is set. Its validation accepts `sha256:` and 64 lowercase hex characters, or null. They are Fargate, `awsvpc`, ARM64, 256 CPU units and 512 MiB.
- Both containers run `uw run docs/test_input.json` with a read-only root filesystem, the image by digest, and logs to the intake group through `awslogs` under their variant's stream prefix, with no `awslogs-create-group`.
- The OpenAI container's environment is `UW_LLM_BACKEND=openai`, `UNDERWRITING_MODEL=gpt-6.2-sol` and `OPENAI_BASE_URL` from `var.openai_base_url`, and `OPENAI_API_KEY` comes only from the secret's ARN. The key is provisioned through Azure Foundry, so the base URL is the Foundry resource's OpenAI-compatible endpoint; it has no default and must start with `https://`.
- The Bedrock container runs under `exec_bedrock` and `task_bedrock` and has no `secrets`. Its environment is `UW_LLM_BACKEND=bedrock`, `UW_BEDROCK_MODEL_ID` from the root's profile id, and `AWS_REGION`.
- `run_task.variants` has one entry per task variant. The OpenAI entry is null until its task definition and `module.nat` both exist, and holds the task definition ARN with its revision. The Bedrock entry is null until its task definition exists, and names the private-bedrock subnet and the Bedrock task security group.

The guards are in `tests/unit/test_iam_policies.py`, `tests/unit/test_container_definitions.py` and `tests/unit/test_terraform_guards.py`. The last file parses the `.tf` files with `python-hcl2`, a dev dependency. `make mutation` breaks each rule one way and checks a fast test fails.

## Applying

Only the owner applies, with the Admin profile, on an explicit go-ahead. IAM and the secret go first, before any compute exists:

```bash
cp terraform.tfvars.example terraform.tfvars   # set owner and openai_base_url
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -target=module.iam
```

`module.ecs` reads the role ARNs and the secret ARN from `module.iam`, but `module.iam` reads no other module, so `-target=module.iam` still creates IAM and nothing else.

A plain `apply` adds the network and the endpoints (the Bedrock path, `bedrock-runtime` included), the ECR repository, the cluster and the log group. No task definition exists until `image_digest` is set after the first push; the release steps are in the top-level README, under Release to AWS. The OpenAI variant's internet path is off by default. Turn it on for the demo and off again straight after, which destroys only `module.nat`. Variables are not remembered between applies, so pass `-var image_digest=...` each time to keep the task definition:

```bash
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -var enable_openai_variant=true
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -var enable_openai_variant=false
```

Idle infrastructure costs money. The interface endpoints cost about $1 a day while they exist, and the NAT gateway with its public IP about $1.20 a day (PLAN.md §4). Destroy them when no run is planned.

State stays local to Niraj (`*.tfstate` is gitignored). Run `terraform destroy` at the end of each milestone that does not need the infrastructure.
