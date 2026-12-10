# Deployment, networking and access control

Written in M8 (deliverable item 7). Outline and owners from PLAN.md.

## A. IAM (Niraj)

Four roles, an execution role and a task role for each variant (PLAN.md §9, D11). Each name
starts with `cohort2-teamjulian-underwriting-`: `exec-openai`, `exec-bedrock`, `task-openai`,
`task-bedrock`. All permissions are inline policies rendered from the JSON templates in
`infra/terraform/modules/iam/policies/`, and one table in `modules/iam/main.tf` says which role
gets which template. `tests/unit/test_iam_policies.py` checks the exact action list, the allowed
wildcards, the trust condition, and that every granted action has a row below.

ECS uses the two kinds of role at different times. The ECS agent assumes the execution role to
start the task: it pulls the image, reads the secret and writes the log stream. The application
code receives only the task role's credentials. So the OpenAI key is readable by the agent that
starts the container, and by nothing the container runs.

| Role | Used as | Inline policies |
|---|---|---|
| `cohort2-teamjulian-underwriting-exec-openai` | Execution role of the OpenAI task | `execution-base`, `execution-secret` |
| `cohort2-teamjulian-underwriting-exec-bedrock` | Execution role of the Bedrock task | `execution-base` |
| `cohort2-teamjulian-underwriting-task-openai` | Task role of the OpenAI task | None |
| `cohort2-teamjulian-underwriting-task-bedrock` | Task role of the Bedrock task | `task-bedrock` |

Every role has the same trust policy, `trust.json.tftpl`. The table below has one row for each
action that the policies grant.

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
- AWS Marketplace permissions. GPT-6.2 Sol is sold through AWS Marketplace, but the account
  already has access, so the task role does not subscribe to anything.
- A Bedrock API key. The Bedrock task signs its calls with the task role's credentials.

### IAM was applied before any compute

Niraj applied the roles and the empty secret first, alone, on 2026-12-09:

```bash
AWS_PROFILE=cohort2-admin terraform -chdir=infra/terraform apply -target=module.iam
```

`module.iam` builds every ARN from names and the account id, and reads no other module. So the
command creates the four roles, their policies and the secret, and nothing else. The network,
the ECR repository, the cluster and the log group followed at 18:58 UTC the same day. Those
creation times were read from the account on 2026-12-10. Role creation times are readable only
under the Admin role, so screenshot 1 shows them.

### What the two Fargate runs proved

Each task definition names its own pair of roles. These values were read from the account on
2026-12-10 with `ecs:DescribeTaskDefinition`, under Power User. The account id is masked.

| Task definition | `taskRoleArn` | `executionRoleArn` |
|---|---|---|
| `cohort2-teamjulian-underwriting-openai:2` | `arn:aws:iam::<ACCOUNT_ID>:role/cohort2-teamjulian-underwriting-task-openai` | `arn:aws:iam::<ACCOUNT_ID>:role/cohort2-teamjulian-underwriting-exec-openai` |
| `cohort2-teamjulian-underwriting-bedrock:1` | `arn:aws:iam::<ACCOUNT_ID>:role/cohort2-teamjulian-underwriting-task-bedrock` | `arn:aws:iam::<ACCOUNT_ID>:role/cohort2-teamjulian-underwriting-exec-bedrock` |

The OpenAI task ran on revision 1 on 2026-12-09. Revision 2 has the same roles and the newer
image. This command reads the same fields:

```bash
aws ecs describe-task-definition --profile cohort2-power --region us-east-1 \
  --task-definition cohort2-teamjulian-underwriting-bedrock \
  --query 'taskDefinition.[taskDefinitionArn,taskRoleArn,executionRoleArn]'
```

Both tasks stopped with exit code 0 (section C). Each run therefore proved the permissions that
it used:

- **Image pull.** Both tasks pulled the image by digest. The four ECR actions on the one
  repository ARN are enough.
- **Logs.** Each task wrote 19 events to its own stream in the one log group. The
  `:log-stream:*` resource is the right shape, and `logs:CreateLogGroup` is not needed.
- **Secret.** The OpenAI task started with `OPENAI_API_KEY` set from the secret's ARN, and its
  model call returned HTTP 200.
- **Bedrock.** The Bedrock task's Converse call succeeded under `task-bedrock`. The two ARNs
  are enough for a call through the `us.openai.gpt-6.2-sol` profile from us-east-1.

No run tested a denial. No task tried to read the secret under `exec-bedrock`, or to call an AWS
API under `task-openai`. Those limits rest on the policy files, and
`tests/unit/test_iam_policies.py` and `tests/unit/test_terraform_guards.py` fail if a policy or
the role table gains an entry. `make mutation` breaks each rule once and checks that a fast test
fails.

Screenshot 1 is the IAM console view of the four roles: the policy JSON, the trust policy with
its `aws:SourceAccount` condition, and `task-openai` with no policies. Mask the account id in
the trust policy and in every ARN before the screenshot goes into the PDF.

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

### What exists in the account

Read from the account on 2026-12-10 under Power User, with the EC2 `Describe*` calls filtered to
the VPC. The OpenAI variant is off, so the VPC holds the Bedrock path only.

| Resource | Value read |
|---|---|
| VPC `cohort2-teamjulian-underwriting-vpc` | `10.90.0.0/16`, DNS support and DNS hostnames on |
| Subnets | One: `private-bedrock`, `10.90.0.0/24`, `us-east-1a`, `MapPublicIpOnLaunch: false` |
| Route table `private-bedrock` | Two routes: `10.90.0.0/16` to `local`, and the S3 prefix list `pl-63a5400a` to the S3 gateway endpoint. No `0.0.0.0/0` route |
| Internet gateways, NAT gateways, Elastic IPs | 0, 0 and 0 |
| Security group `bedrock-task` | Inbound: no rules. Outbound: tcp 443 to the `endpoint` group, and tcp 443 to `pl-63a5400a` |
| Security group `endpoint` | Inbound: tcp 443 from the `bedrock-task` group. Outbound: no rules |
| Interface endpoints | `bedrock-runtime`, `ecr.api`, `ecr.dkr`, `logs`. Each is `available`, in `private-bedrock`, in the `endpoint` group, with private DNS on |
| Gateway endpoint | `s3`, attached to the `private-bedrock` route table only |
| `bedrock-runtime` endpoint policy | `bedrock:InvokeModel` on the inference-profile ARN and the foundation-model ARN, and nothing else |

AWS also creates two things in every VPC, and Terraform leaves them alone. The main route table
holds the local route only, and no subnet uses it. The default security group has AWS's default
rules, and nothing is attached to it. The endpoints and the tasks each name their own group.

### What the two Fargate runs proved

- **OpenAI variant, 2026-12-09.** The task ran in `private-openai` with no public IP. It reached
  the Foundry endpoint through the NAT gateway. Private DNS sends its ECR, CloudWatch Logs and
  Secrets Manager calls to the interface endpoints. Niraj then applied with `enable_openai_variant=false`.
  That apply destroyed `modules/nat`: the internet gateway, the NAT gateway, its Elastic IP, both
  extra subnets, the OpenAI task group and the `secretsmanager` endpoint.
- **Bedrock variant, 2026-12-10.** The task ran in `private-bedrock` with no public IP, while the
  VPC had no NAT gateway, no internet gateway and no Elastic IP. The image pull, the log
  stream and the Converse call all went through the endpoints.

Measurements for both runs are in section C.

Screenshot 4 is the VPC console view of the table above: the `private-bedrock` route table, the
two security groups and the endpoint list. The plan also lists the `private-openai` route table
while the NAT is up. That path no longer exists, so the PDF shows it only if the variant is
turned on again for the capture.

## C. Architecture changes between AWS and on-prem

### AWS side (Niraj)

The agent is the same on every backend. `uw run docs/test_input.json` loads the application,
calls the model through the `LLMClient` port and prints an `ApplicantProfile`. `cli.build_llm`
reads `UW_LLM_BACKEND` and picks one adapter from the `BACKENDS` table. The core never imports
an adapter or an SDK, and `tests/test_style_guard.py` holds that rule. So the two AWS variants
run one image, and they differ only in the task definition.

| What changes | OpenAI variant on AWS | Bedrock variant on AWS |
|---|---|---|
| Adapter | `OpenAILLM`, the `openai` SDK | `BedrockLLM`, boto3 Converse |
| Where the model runs | GPT-6.2 Sol behind an Azure Foundry endpoint, outside AWS | GPT-6.2 Sol on Bedrock in us-east-1, through the `us.openai.gpt-6.2-sol` profile |
| Identity for the model call | An API key | The task role, signed with SigV4. No key exists |
| Secret | `OPENAI_API_KEY` in Secrets Manager. The execution role reads the secret, and ECS sets the variable at start | None |
| Network path to the model | NAT gateway, then the internet | `bedrock-runtime` interface endpoint. The call stays on the AWS network |
| Where the application text goes | To the Foundry resource | To Bedrock in us-east-1 |
| Extra infrastructure | Public subnet, internet gateway, NAT gateway, Elastic IP, `secretsmanager` endpoint | One more interface endpoint |
| Token price per million | $2 input, $10 output | $2.20 input, $11 output |

Both variants share the rest of the AWS setup:

- **Packaging.** One image, built for arm64 and pushed to ECR under an immutable tag. The task
  definition names the image by digest. The base image is pinned by digest, the process runs as
  the non-root user `uw`, and the root filesystem is read-only.
- **Compute.** A one-off Fargate task with 0.25 vCPU and 0.5 GB on ARM64. No service, no load
  balancer and no public IP exist.
- **Configuration.** Environment variables in the task definition. No `.env` file is in the
  image, because the `Dockerfile` copies named paths only.
- **Logs.** The `awslogs` driver sends stdout to the log group
  `/cohort2-teamjulian-underwriting/intake`, which keeps events for 7 days. The redaction filter
  runs inside the process, so personal fields are replaced before a line leaves the container.
- **Provisioning.** Terraform creates everything, and `scripts/aws_run_task.sh` builds
  `aws ecs run-task` from the Terraform output.

#### Build, push and deploy

The steps are in the top-level `README.md` under "Release to AWS". Niraj ran them twice.

| | OpenAI variant (M5) | Bedrock variant (M6) |
|---|---|---|
| Image tag, the git commit | `77bfa7e` | `404e23c` |
| Image digest | `sha256:a6531d2a7b96964698d685a468b5337695baadcc0743954d6a1f6ed1d319eaa7` | `sha256:493339a400e2aa7b6b49a071aa24c9e0cdfcb7464dc9ba8449e378667023272b` |
| Pushed to ECR (UTC) | 2026-12-09 19:01 | 2026-12-10 14:21 |
| Task definition run | `cohort2-teamjulian-underwriting-openai:1` | `cohort2-teamjulian-underwriting-bedrock:1` |
| Image last pulled (UTC) | 2026-12-09 19:18 | 2026-12-10 14:44 |

The tags, digests and times were read from ECR on 2026-12-10. The second image exists because
the first one predates the Bedrock adapter. Screenshot 2 is the terminal for these steps:
`docker buildx build`, `docker push` with the digest, the `terraform apply` summary,
`aws ecs run-task`, and `aws ecs describe-tasks` with both role ARNs and `lastStatus`.

#### Run output on the same test input

Both tasks ran `docs/test_input.json`, application APP-003. The numbers come from PLAN.md §4,
and the log lines were read again from CloudWatch on 2026-12-10.

| | OpenAI variant | Bedrock variant |
|---|---|---|
| Run time (UTC) | 2026-12-09 19:18 | 2026-12-10 14:44 |
| Result | `STOPPED`, exit code 0 | `STOPPED`, exit code 0 |
| Container run time | 7 seconds | 4 seconds |
| Image pull to task stop | 42 seconds | 36 seconds |
| Tokens, input and output | 548 and 136 | 548 and 123 |
| Token cost | $0.002456 | $0.002559 |
| Fargate cost | $0.0002 | $0.0002 |
| Log events | 19 | 19 |
| Events that match a national ID pattern | 0 | 0 |

The Bedrock task's log stream, `bedrock/intake/f3fdc76786764dd8ab156fab5c25b18c`, in full:

```text
input_sha256 c78972ce7e1c0473af673dcfd537b4f46be12a60dbbda4f7da27e272be84a73f
intake_agent  APP-003
{
  "application_id": "APP-003",
  "full_name": "[REDACTED]",
  "date_of_birth": "[REDACTED]",
  "national_id": "[REDACTED]",
  "coverage_type": "home",
  "sum_insured_usd": 310000.0,
  "property_postcode": "[REDACTED]",
  "declared_prior_claims": [
    {
      "year": 2022,
      "amount_usd": 18500.0,
      "description": "Kitchen fire"
    }
  ]
}
model us.openai.gpt-6.2-sol  tokens in 548 out 123 total 671  cost $0.002559
```

The OpenAI task's stream, `openai/intake/851ba0a082c04ae1bce6270638448629`, holds the same
profile. Three lines differ. The first line is the SDK's request line, which names the Foundry
host. The claim description is longer, "Kitchen fire; the kitchen has since been fully rewired
and refitted." The cost line is
`model gpt-6.2-sol  tokens in 548 out 136 total 684  cost $0.002456`.

The national ID check counts the events in each stream that match `[0-9]{3}-[0-9]{2}-[0-9]{4}`.
Each stream had 19 events and 0 matches on 2026-12-10. Every field on the redaction list prints
as `[REDACTED]`. Screenshot 3 is the CloudWatch view of the two streams.

The eval harness also ran against Bedrock from Niraj's laptop on 2026-12-10, with no
infrastructure involved. The harness made 9 runs, 3 on each application. Mean accuracy was
1.000 with 0 retries, and the mean cost was $0.002326 a run. The rows are in
`eval/results_bedrock.csv`.

#### What changed from the plan during the build

- **Two Bedrock ARNs, not four.** The model card lists three destination Regions for the `us.`
  profile. Called from us-east-1, the profile routes to us-east-1 only, so the task role and the
  endpoint policy name one profile ARN and one model ARN (PLAN.md §9).
- **One more wildcard.** `logs:PutLogEvents` acts on a log stream, and the stream name holds the
  task id. The rule now allows `:log-stream:*` on the one log group (PLAN.md D10).
- **Two execution roles and two private subnets.** The plan's diagram shows one of each. Two
  roles keep the secret away from the Bedrock task. Two subnets keep a default route away from
  the Bedrock path, even while the NAT gateway exists (PLAN.md D11).
- **S3 egress rule.** ECR serves image layers from S3 addresses outside the VPC range. The task
  group needs an egress rule to the S3 prefix list, or the pull fails.
- **Foundry, not api.openai.com.** The lab's key is provisioned through Azure Foundry. The task
  definition sets `OPENAI_BASE_URL` from a Terraform variable (`docs/INCIDENTS.md`, 2026-12-09).

#### Known gaps

- The cost line has no `backend` or `run_id` field, although `CLAUDE.md` requires both. The
  model id and the stream prefix identify the backend.
- The OpenAI run printed no `input_sha256`, because its image predates that line. The two AWS
  runs are tied by the same file path in the same repo, not by two matching hashes.
- The run prints no `run_complete` line. The exit code from `aws ecs describe-tasks` stands in
  for it, and ECS no longer returns the two stopped tasks.
- The OpenAI SDK's request line logs the Foundry host name. The line holds no key and no
  applicant data.
- The OpenAI variant's token cost uses the OpenAI list price. The Foundry rate is not yet
  checked against a bill.
- The architecture diagram still shows one execution role, one private subnet and the old log
  group name (PLAN.md, architecture diagram).
- Section A's limits on `exec-bedrock` and `task-openai` are tested as policy content, not by a
  denied call.

### On-prem side (Julian)

The agent code is the same image and the same `LLMClient` port. On-prem, `UW_LLM_BACKEND=ollama`
picks `OllamaLLM`, which sends one `POST /api/chat` to a local Ollama server with the output
JSON schema as Ollama's `format`. The adapter uses only the Python standard library, so the
air-gapped image needs no extra package. The simulation runs on Julian's Mac with Docker
(PLAN.md §2b, `onprem/README.md`).

| What changes | AWS (both variants) | Simulated on-prem |
|---|---|---|
| Where the model runs | GPT-6.2 Sol at Azure Foundry or on Bedrock, run by someone else | `llama3.2:3b` in an Ollama container next to the agent, run by us |
| Model version | Whatever the provider serves under the model id | Pinned: the exact model blobs copied in, and `ollama/ollama:0.40.21` pinned by digest |
| Identity for the model call | API key, or the task role with SigV4 | None. Nothing outside the network can be called, so there is nothing to authenticate to |
| Secrets | `OPENAI_API_KEY` in Secrets Manager for the OpenAI variant | None needed |
| Network path to the model | NAT and the internet, or the `bedrock-runtime` endpoint | Docker network `uw-airgap`, created with `--internal`: the two containers reach each other and nothing else |
| Where the application text goes | Foundry or Bedrock in us-east-1 | Never leaves the machine |
| Packaging | `docker push` to ECR, and ECS pulls by digest | `docker save` to `onprem/artefacts/intake.tar` and `ollama.tar` while online, then `docker load` offline |
| Python packages | Installed in the image at build time | The same image, so the same packages. `pip install` inside the container fails |
| Model weights | Nothing to install | `make airgap-stage` copies only the `llama3.2:3b` manifest and blobs (about 2 GB) into a Docker volume |
| Compute | Fargate, 0.25 vCPU and 0.5 GB, ARM64 | Docker Desktop on the Mac. No GPU inside Docker on a Mac, so the model runs on the CPU |
| Logs | stdout to CloudWatch Logs through the `awslogs` driver | stdout in the terminal. The same redaction filter runs, so personal fields print as `[REDACTED]` |
| Cost per run | About $0.0022 to $0.0026 in tokens, plus Fargate and network | $0 per token. The owner pays for hardware, power and the people who run it |

#### Run output on the same test input

`make airgap-up` loads both images from the tarballs, creates `uw-airgap` with `--internal`,
and starts Ollama on it from the staged volume. `make airgap-run` then runs two commands in a
fresh, read-only intake container on that network:

1. `uw probe-airgap` passed 3 of 3 checks. HTTPS to `api.openai.com` failed with a name
   resolution error, `pip install requests` found no index, and `http://ollama:11434/api/tags`
   answered.
2. `uw run docs/test_input.json --step intake` printed
   `input_sha256 c78972ce7e1c0473af673dcfd537b4f46be12a60dbbda4f7da27e272be84a73f`, the same
   hash as the Bedrock run in CloudWatch, then the profile and
   `model llama3.2:3b  tokens in 426 out 118 total 544  cost $0.000000`.

The profile matches both AWS runs field for field: coverage `home`, sum insured 310000.0,
one prior claim in 2022 for 18500.0, and every personal field `[REDACTED]`. The claim
description is "Kitchen fire", the same as the Bedrock run and shorter than the OpenAI run's.
The description is free text and is not scored (`eval/README.md`). The token counts differ
from the AWS runs because Llama and GPT-6.2 Sol use different tokenisers and prompt formats,
not because the prompt differs.

Across the M7 eval, `llama3.2:3b` scored 1.000 on 9 of 9 runs, the same as GPT-6.2 Sol on both
cloud paths (section E). On this input we saw no meaningful difference in output quality.

#### Known gaps

- A laptop is not an air-gapped site. The Mac itself stays online, and only the two containers
  are cut off. The probe proves what the agent container can reach, not what the host can.
- Ollama is a development server. It has no authentication on its API and is not built for
  many concurrent requests (section D).
- Traffic between the two containers is plain HTTP. On one host that is acceptable. Across
  machines on a client network it would need TLS.
- Logs go to the terminal only. A real site would ship them to the client's own log store,
  with the same redaction.
- The eval latencies for Ollama come from the native Mac install, which uses the GPU. The
  containerised run is slower, because Docker on a Mac has no GPU.

## D. Air-gap considerations and why clients need on-prem (Julian)

### What an air gap breaks, and how this deployment handles it

An air-gapped site has no connection to the internet at all. Three things this course has
relied on every week stop working: calling an LLM API, pulling a base image from a public
registry, and `pip install` from PyPI. Each one has to be brought inside the boundary in
advance, through the client's approved transfer process.

| What breaks | Handled here by | Proof |
|---|---|---|
| Calling an external LLM API | An open-weight model served inside the boundary by Ollama | The probe's HTTPS check fails, and the run still completes |
| Pulling images from Docker Hub or ECR | Both images are built and pinned while online, saved with `docker save`, and loaded from tarballs with `docker load`. `make airgap-up` deletes the local images first, so the tarballs are what runs | `make airgap-up` output (screenshot 5) |
| `pip install` | Every Python dependency is installed into the image at build time, with exact pins in `pyproject.toml` | The probe's `pip install` check fails |
| Downloading model weights | The model's manifest and blobs are copied from the build machine into a Docker volume. Each blob is named by its SHA-256 digest, so the copy can be checked against the source | `ollama list` inside the container (screenshot 5) |
| Live updates | None are possible. A new model, image or package means staging a new tarball and moving it in again | By design |

On a real site, the tarballs and the model volume would cross the boundary through the
client's transfer process, such as a reviewed physical transfer or a one-way data diode.
Updates take days or weeks, not minutes. That is a good reason to pin every version, as this
deployment does: the Ollama image by digest, the model by its blob digests, and Python
packages by exact version.

### Ollama for development, vLLM for production

Ollama was the right tool for this lab. It installs in minutes and runs a small model on a
laptop. It is not built for production. It serves few concurrent requests well, and it has no
authentication. For a client's air-gapped production system, we would serve a larger
open-weight model with vLLM on GPU servers inside the boundary. vLLM is built for many
concurrent requests from many underwriters at once. The agent code would not change. vLLM
serves an OpenAI-compatible API, so the backend would be one more entry in the `BACKENDS`
table: either the existing `OpenAILLM` adapter pointed at an internal URL, if vLLM supports
the API it calls, or a small new adapter. Only the model's location and the network path change.

### Why regulated clients require on-prem

"Compliance" is several separate pressures, and each points to a different design.

- **Data residency.** Some regulators require that customer records stay inside a country or
  region. A cloud region in the wrong country fails this, however secure it is.
- **Data sovereignty.** Residency covers where data is stored, but an LLM call processes the
  application text wherever the provider runs inference. A client has to trace every
  processing step, not only storage. In our OpenAI variant, the full application text leaves
  AWS for an Azure Foundry endpoint over the internet. That is exactly the step a sovereignty
  review would stop.
- **Third-party risk.** Every external service a regulated insurer adds needs a vendor risk
  review: what the provider sees, how long it keeps it, and what happens in an outage or a
  breach. That review can take months, and it can say no. Self-hosting adds no new vendor.
- **Model risk management.** Underwriting decisions must be explainable and auditable. A
  hosted model can change behaviour when the provider updates it, without the client seeing
  the change. A self-hosted, version-pinned model stays the same until the client's own
  validation approves a new version. Our eval harness (`uw eval`) is the kind of check that
  validation would run before every model change.

For this intake agent, the application text holds names, dates of birth, national IDs and
postcodes. So an insurer under any of these pressures would treat the model call as the
riskiest step in the pipeline, not the storage.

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

The first question for any client is which rule applies, because "strict data residency"
can mean two different things.

**A client whose rule is "in region".** The data must stay in a named country or region, and
an approved cloud provider may process it there. **Recommend the Bedrock variant**, deployed in
that region:

- The application text goes from a private subnet through the `bedrock-runtime` VPC endpoint
  to Bedrock in the same region. It never crosses the internet, and the VPC has no NAT
  gateway and no internet gateway (section B).
- There is no API key to store, rotate or leak. The task role signs each call, and both the
  role and the endpoint policy allow only the one model.
- It adds no new vendor if the client already uses AWS.
- Check two things before committing. First, that the model is offered in the client's region.
  Second, that the inference profile routes only to regions the rule allows. A cross-region
  profile can route requests to other regions, so name the in-region model or a profile
  limited to that geography in the IAM and endpoint policies. Ours routes from us-east-1 to
  us-east-1 only (PLAN.md §9).

**A client whose rule is "inside our own boundary".** No third party may process the data,
the site is air-gapped, or model risk management requires a pinned model. **Recommend
on-prem**: vLLM on GPU servers inside the client's network, serving a version-pinned
open-weight model, with images, packages and weights staged in as section D describes.
`llama3.2:3b` scored 1.000 on our three applications, which shows the pattern works.
Three synthetic applications are not enough evidence for production, though. Before go-live,
we would run the same eval harness on a larger labelled set of the client's own applications,
including hard cases, and pick the smallest model that passes. The extra cost is hardware and the staff to run it,
not tokens. For a regulated insurer, that cost is the price of meeting the rule.

**A client without residency rules.** **Recommend the Bedrock variant on AWS** here as well.
Both cloud variants run the same GPT-6.2 Sol and scored the same 1.000, so the choice is not
about the model. Bedrock costs about 8% more per run ($0.0023 against $0.0022, under $2 more
per 10,000 applications). For that, it removes the API key, the NAT gateway and the internet
path, and it keeps one vendor and one bill. The OpenAI API variant is a reasonable choice only
if the client already has an OpenAI or Azure agreement, or needs new models before Bedrock
offers them.

| Client | Recommendation | Why |
|---|---|---|
| Strict residency, "in region" | Bedrock in the client's region, through a VPC endpoint, no NAT | Text stays in region and off the internet; no key; no new vendor |
| Strict residency, "inside our own boundary" | On-prem: vLLM, pinned open-weight model, staged dependencies | No third party sees the text; works air-gapped; the model only changes when the client approves it |
| No residency rules | Bedrock on AWS (OpenAI API if the client already has that agreement) | Same model and accuracy; about 8% more per run buys no key, no NAT and one vendor |

We would not recommend the OpenAI API variant to a strict-residency client of either kind.
Its application text leaves AWS for a third party over the internet.
