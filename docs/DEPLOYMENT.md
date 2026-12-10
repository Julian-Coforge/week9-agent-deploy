# Deployment, networking and access control

Written in M8 (deliverable item 7). Outline and owners from PLAN.md.

## A. IAM (Niraj)

Four roles, an execution role and a task role for each variant (PLAN.md §9, D11). Each name
starts with `cohort2-teamjulian-underwriting-`: `exec-openai`, `exec-bedrock`, `task-openai`,
`task-bedrock`. All permissions are inline policies rendered from the JSON templates in
`infra/terraform/modules/iam/policies/`, and one table in `modules/iam/main.tf` says which role
gets which template. `tests/unit/test_iam_policies.py` checks the exact action list, the allowed
wildcards, the trust condition, and that every granted action has a row below.

| Role | Permission | Resource | Why |
|---|---|---|---|
| Execution, both variants | `ecr:GetAuthorizationToken` | `*` | AWS does not support resource scoping for this action. Needed to get a pull token |
| Execution, both variants | `ecr:BatchCheckLayerAvailability` | The one repository ARN | Check which layers of this image exist |
| Execution, both variants | `ecr:GetDownloadUrlForLayer` | The one repository ARN | Fetch this image's layers |
| Execution, both variants | `ecr:BatchGetImage` | The one repository ARN | Fetch this image's manifest |
| Execution, both variants | `logs:CreateLogStream` | Log group `/cohort2-teamjulian-underwriting/intake`, stream ARN pattern `:log-stream:*` | The `awslogs` driver creates one stream per task |
| Execution, both variants | `logs:PutLogEvents` | Same | Ship container stdout. Stream names contain the task id, so the stream part is a wildcard inside this one group |
| Execution, openai variant only | `secretsmanager:GetSecretValue` | The one secret ARN | Inject `OPENAI_API_KEY` at start, never baked into the image. The bedrock execution role cannot read it |
| Task, openai variant | none | | The app calls no AWS API. An empty role shows that |
| Task, bedrock variant | `bedrock:InvokeModel` | The `us.openai.gpt-6.2-sol` inference-profile ARN in us-east-1, plus the `openai.gpt-6.2-sol` foundation-model ARN in us-east-1 (the only Region the profile routes to from us-east-1, PLAN.md §9) | The only AWS call the agent makes. Converse is authorised by this action |
| Trust policy, all roles | `sts:AssumeRole` by `ecs-tasks.amazonaws.com` | Condition `aws:SourceAccount` equals this account | Only ECS tasks in this account can assume the roles |

The account is shared with other cohort teams, so `aws:SourceAccount` keeps out other accounts
but does not separate us from those teams. The prefix on role names and the exact resource ARNs
do that. Terraform reads the account id from `aws_caller_identity` at apply time; it is never
written in the repo.

Deliberately left out:

- `AmazonECSTaskExecutionRolePolicy`, the AWS managed execution policy. It grants ECR pull and
  log writes on `*`.
- `logs:CreateLogGroup`. Terraform creates the log group, so the task never needs to.
- `kms:Decrypt`. The secret uses the AWS managed key, which Secrets Manager decrypts for
  `GetSecretValue` without a separate grant.
- `bedrock:InvokeModelWithResponseStream`. The agent does not stream.
- X-Ray and ECS Exec permissions. Neither is used, and ECS Exec would open a shell into the task.

## B. Networking (Niraj)

One VPC, `10.90.0.0/16`, in one AZ of us-east-1 (PLAN.md §2a, §9, D11). The Terraform is in
`infra/terraform/modules/network`, `modules/endpoints` and `modules/nat`, and
`tests/unit/test_terraform_guards.py` checks each rule below. The range overlaps none of the
VPCs already in the shared account.

| Subnet | Exists | Route table | Who runs there |
|---|---|---|---|
| `private-bedrock` | Always | Local route and the S3 gateway only. No `aws_route` | Bedrock task. Interface endpoints `bedrock-runtime`, `ecr.api`, `ecr.dkr`, `logs` |
| `private-openai` | Only with `enable_openai_variant` | Default route to the NAT gateway | OpenAI task. `secretsmanager` endpoint |
| `public` | Only with `enable_openai_variant` | Default route to the internet gateway | NAT gateway and its Elastic IP |

| Security group | Inbound | Outbound |
|---|---|---|
| Bedrock task | None | tcp 443 to the endpoint group, tcp 443 to the S3 prefix list |
| OpenAI task | None | tcp 443 to `0.0.0.0/0` |
| Endpoint | tcp 443 from the Bedrock task group, and from the OpenAI task group while it exists | None |

Why it is built this way:

- **Private subnet.** The task runs a single job and serves nothing, so it needs no public
  address. A private subnet keeps it unreachable from the internet whatever its security group
  says.
- **No inbound rules.** Nothing calls the task. It only makes calls, and security groups are
  stateful, so replies come back without an inbound rule. Without one, nothing in the VPC or
  outside it can open a connection to the task.
- **Endpoints, not NAT, for AWS services.** The Bedrock task reaches Bedrock, ECR, CloudWatch Logs
  and S3 through VPC endpoints, so that traffic never leaves the AWS network and the Bedrock subnet needs
  no default route. Private DNS on the interface endpoints makes the usual service names resolve
  to them, so the app and the ECS agent need no special configuration.
- **Endpoint policy on `bedrock-runtime`.** It allows `bedrock:InvokeModel` on the same two ARNs
  as the Bedrock task role and nothing else, both built from the same locals in the root
  `main.tf`. If the role were ever widened by mistake, the endpoint would still refuse any other
  model or action from inside this VPC. The other interface endpoints keep AWS's default policy,
  because the execution roles already limit what goes through them. Proven by the first Bedrock
  task on 2026-12-10: the two ARNs are enough for a Converse call through the profile.
- **S3 prefix-list egress.** ECR serves image layers from S3, at addresses outside the VPC range.
  The S3 gateway endpoint routes them, and the task's second egress rule allows tcp 443 to the
  region's AWS-managed S3 prefix list and nowhere else. Proven by the first Bedrock task on
  2026-12-10: this rule and the gateway are enough for the image pull, with no NAT in the VPC.
- **NAT only for the OpenAI variant.** api.openai.com is on the internet, so that variant needs a
  NAT gateway. Everything internet-facing sits in `modules/nat`, which exists only while
  `enable_openai_variant` is true. The module is given no private-bedrock resource, so it cannot
  route or open the Bedrock path. The OpenAI task's image layers come from S3 over the NAT,
  because the S3 gateway is on the private-bedrock route table only.
- **One AZ.** A one-off lab job does not need a second AZ, and each AZ adds a copy of every
  interface endpoint to the bill. Production would use two or more AZs for availability.
- **Cost.** The interface endpoints cost about $1 a day while they exist, and the NAT gateway with
  its public IP about $1.20 a day (PLAN.md §4). Both are destroyed when no run is planned.

The Bedrock variant's Terraform (M6) was applied on 2026-12-10: `bedrock-runtime`, its endpoint
policy, the `task_bedrock` policy and the Bedrock task definition. One Bedrock task then ran in
`private-bedrock` with no NAT and stopped with exit code 0 (PLAN.md §4, measured on Fargate in M6).

## C. Architecture changes between AWS and on-prem

### AWS side (Niraj)

_TODO M8._

### On-prem side (Julian)

_TODO M8._

## D. Air-gap considerations and why clients need on-prem (Julian)

_TODO M8._

## E. Comparison and recommendation

### Comparison: cost, complexity, quality (Julian drafts from the eval)

_Draft from the M7 eval, 2026-12-10._

**Quality.** The eval ran the intake agent 3 times on each of the 3 sample applications per
backend and scored every profile against the hand-labelled answer key in `eval/expected/`
(scoring rules in `eval/README.md`). All three backends scored 1.000 on all 9 runs, with no
retries and no failed runs. The merged table is `eval/results.md`; every leg ran on the same
three input files (same `input_sha256`).

| Backend | Model | Runs | Mean accuracy | Retries | p50 latency | p95 latency | Cost per run |
|---|---|---|---|---|---|---|---|
| OpenAI API (Azure Foundry) | GPT-6.2 Sol | 9 | 1.000 | 0 | 1.9 s | 2.6 s | $0.0022 |
| Bedrock (`us.` inference profile) | GPT-6.2 Sol | 9 | 1.000 | 0 | 1.3 s | 1.8 s | $0.0023 |
| Ollama, on-prem | llama3.2:3b | 9 | 1.000 | 0 | 2.7 s | 4.6 s (first run, model load) | $0 per token |

The OpenAI and Ollama legs ran on Julian's Mac; the Bedrock leg ran on Niraj's laptop over the
public Bedrock endpoint, not from Fargate through the VPC endpoint. So the latencies come from
different machines and networks and show only rough size.

The API and Bedrock rows are the same model with the same prompt, so they differ only in the
hosting path: same accuracy, and Bedrock costs about 8% more per run here because of the 10%
inference-profile premium. On these three applications the 3B model extracts the profile as
well as GPT-6.2 Sol. Three
synthetic applications cannot show a difference between two models that both get everything
right, so this says the small model is good enough for this input, not that the models are
equal. Harder inputs (long, handwritten-style or contradictory applications) are not tested.

**Cost.** GPT-6.2 Sol cost $0.0022 per application on the API and $0.0023 on Bedrock, so
10,000 applications a month is about $22 or $23 in tokens. Ollama has no per-token charge, but the client pays for the hardware,
power and the people who run it; for a small volume that is far more than the token bill, and
the case for on-prem is control of the data, not price.

**Complexity.**
- *OpenAI API on AWS:* the key lives in Secrets Manager and is injected at start-up; the task
  needs outbound internet (a NAT gateway) to reach the API; the model is someone else's to run
  and update.
- *Bedrock on AWS:* no key and no NAT: the task role signs the call and it goes through the
  `bedrock-runtime` VPC endpoint, whose policy allows only the two GPT-6.2 Sol ARNs. The data
  stays inside AWS, but it costs about 10% more per token and needs the inference-profile ARNs
  kept in step with where AWS routes the profile (PLAN.md §9).
- *Ollama on-prem:* no key and no egress, but the client stages the model and both images by
  hand (`make airgap-stage`), runs the model server on an internal-only network, and owns
  model updates, capacity and monitoring. The air-gap proof (section D) shows the container
  cannot reach the internet or PyPI.

### Recommendation per client type (Julian and Niraj)

_TODO M8._
