# Week 9 Plan: Deploy the Intake Agent to AWS and a Simulated On-Prem Environment

## Summary

We will take the **intake agent** from Julian's own Week 8 underwriting pipeline (the local project at `~/Desktop/FDE Course/Week 8/Assignment/Multi-Agent-Underwriting-Pipeline`, with only its intake slice vendored into this repo in M0) (`uw run <file> --step intake`: `RawApplication` in, `ApplicantProfile` out) and run it behind three LLM backends:

1. **External API:** a new `OpenAILLM` calling the OpenAI API with **GPT-6.2 Sol** (`gpt-6.2-sol`). It replaces the vendored `AnthropicLLM` (Claude Sonnet 5.5) in M1b, because only OpenAI models are available on Bedrock in Niraj's AWS account and we want the same model on both cloud paths (D15, decided 2026-12-08). GPT-6.2 Sol is OpenAI's mid tier at the same list price as Sonnet 5.5 ($2 / $10), so the cost reasoning behind the original Sonnet choice still holds. Bedrock uses the same GPT-6.2 Sol model.
2. **Private cloud:** a new `BedrockLLM`, running on ECS/Fargate in a private subnet. It reaches Bedrock through VPC endpoints, with no NAT gateway on that path.
3. **On-prem:** a new `OllamaLLM` calling `llama3.2:3b`. It runs in a container on an internal Docker network with no internet route.

The agent logic stays the same everywhere. Only the `LLMClient` adapter and the network path change. That is the architectural point the lab asks us to show.

**Why intake, not risk scoring or recommendation (the lab's suggestions):** intake is just as self-contained. It needs only a raw application file, not other agents' output, so it runs alone with `--step intake`. It also handles the most raw PII of any agent, which makes the redaction, data-residency and air-gap arguments concrete. Only the intake agent is deployed; the other agents are out of scope.

**Tier: Prototype, with production-grade security and cost sections.** The tier fits because this is a course lab with no real users or real applicant data. The security, IAM, networking and cost sections are still written in full, because 60 of the 100 rubric points are about them.

**Main risks:** GPT-6.2 Sol on Bedrock can only be called through an inference profile, which widens the IAM resource list from one ARN to two (§9, D12; was four until 2026-12-09); the AWS account is shared with other teams (D13); NAT gateways and interface endpoints cost money even when idle.

**Estimated cost:** about **$3.30 total** if infrastructure is torn down the same day it goes up (see §4). Model spend for the whole lab is about $0.60. That figure is an estimate: GPT-6.2 Sol always spends some reasoning tokens, billed as output, so the per-run cost is set from the M1b baseline run, not from the Sonnet run in M0.

**First milestone:** M0. Bring the intake agent into this repo, run it locally on the chosen test input, and record the Claude baseline output (done). M1b records a new GPT-6.2 Sol baseline on the same input.

**Team:** Julian owns the **on-prem half** (Ollama adapter, air-gap proof, eval harness, CI; screenshots 5 and 6). Niraj owns the **AWS half** (Dockerfile, Terraform for IAM/VPC/SG/endpoints/ECR, Bedrock adapter, ECR push, Fargate runs; screenshots 1 to 4). They build the shared foundation together first. See §13.

## Architecture diagram

![Architecture](architecture.png)

Source: [`architecture.mmd`](architecture.mmd), also rendered as [`architecture.svg`](architecture.svg). Dashed red = temporary (NAT exists only for the openai-variant demo). Green = network or security controls. Yellow = IAM roles.

**The diagram is behind the text on four points** proposed in §14 (D10 to D13): it shows one execution role (the text has two), one private subnet (two), "1 model ARN" on the Bedrock task role (one profile ARN plus one model ARN, §9) and the log group `/week9/intake` (`/cohort2-teamjulian-underwriting/intake`). It is redrawn from `architecture.mmd` once those rows are agreed. The model names in it already show GPT-6.2 Sol (D15).

```mermaid
flowchart LR
  classDef role fill:#fff4d6,stroke:#b58900,color:#222
  classDef temp fill:#fde2e2,stroke:#c0392b,stroke-dasharray:5 3,color:#222
  classDef sec fill:#e3f2e3,stroke:#2e7d32,color:#222
  classDef ext fill:#eceff1,stroke:#546e7a,color:#222

  subgraph DEV["Developer workstation and CI"]
    direction TB
    SRC["week9-agent-deploy repo<br/>vendored Week 8 'underwriting' pkg<br/>intake agent + LLMClient port<br/>OpenAI | Bedrock | Ollama adapters"]
    GHA["GitHub Actions CI<br/>ruff, mypy, pytest -m 'not slow'<br/>terraform validate, pip-audit<br/>docker build + image checks<br/>(no AWS credentials)"]
    TF["Terraform<br/>IAM, VPC, SG, endpoints,<br/>ECR, task definitions<br/>apply / destroy"]
    BUILD["docker buildx build<br/>tag = git SHA"]
    SRC --> GHA
    SRC --> BUILD
  end

  subgraph AWS["AWS account, us-east-1"]
    direction TB
    subgraph IAM["IAM (least privilege)"]
      EXR["Execution role<br/>ecr pull: 1 repo<br/>logs:PutLogEvents: 1 log group<br/>secretsmanager:GetSecretValue: 1 secret (openai variant only)"]:::role
      TRA["Task role, openai variant<br/>no permissions"]:::role
      TRB["Task role, bedrock variant<br/>bedrock:InvokeModel: 1 model ARN"]:::role
    end
    ECR[("ECR repo<br/>immutable tags<br/>scan on push")]
    subgraph VPC["VPC, 1 AZ"]
      direction TB
      subgraph PRIV["Private subnet (no IGW route)"]
        TASK["Fargate task: intake<br/>uw run test_input.json --step intake<br/>PII redaction log filter"]
        SG{{"Task SG<br/>inbound: none<br/>outbound: 443 only"}}:::sec
        VPCE["Interface endpoints<br/>ecr.api, ecr.dkr, logs,<br/>secretsmanager, bedrock-runtime<br/>+ S3 gateway endpoint"]:::sec
      end
      subgraph PUB["Public subnet (openai demo only)"]
        NAT["NAT gateway<br/>temporary, destroyed after demo"]:::temp
      end
    end
    CW[("CloudWatch Logs<br/>/week9/intake, 7-day retention<br/>JSON logs + spans, redacted")]
    SM[("Secrets Manager<br/>OPENAI_API_KEY")]
    BR["Amazon Bedrock<br/>GPT-6.2 Sol (same model as API)"]
  end

  OAI["OpenAI API<br/>GPT-6.2 Sol"]:::ext

  subgraph ONPREM["Simulated on-prem: Mac + Docker"]
    direction TB
    TARBALL["Pre-staged artefacts<br/>docker save image tarball<br/>model weights volume"]
    subgraph AIRGAP["docker network --internal uw-airgap (no route out)"]
      AGENT["intake container<br/>UW_LLM_BACKEND=ollama<br/>OLLAMA_HOST=http://ollama:11434"]
      OLL["Ollama container<br/>llama3.2:3b"]
    end
    PROBE["Air-gap probe<br/>curl api.openai.com: FAIL<br/>pip install: FAIL<br/>ollama /api/tags: OK"]:::sec
    TARBALL --> AGENT
    TARBALL --> OLL
    AGENT -- "HTTP 11434" --> OLL
    PROBE -.-> AGENT
  end

  TF --> IAM
  TF --> VPC
  TF --> ECR
  BUILD -- "docker push" --> ECR
  ECR -- "image pull via endpoints" --> VPCE
  VPCE --> TASK
  EXR -. "assumed by ECS agent" .-> TASK
  TRA -. "openai variant" .-> TASK
  TRB -. "bedrock variant" .-> TASK
  SG --- TASK
  TASK -- "logs via endpoint" --> CW
  TASK -- "secret at start (openai only)" --> SM
  TASK -- "bedrock variant: PrivateLink, no NAT" --> BR
  TASK -- "openai variant: HTTPS" --> NAT
  NAT --> OAI
  BUILD -. "docker save" .-> TARBALL
```

---

## 1. Goal and success criteria

**Goal:** show the same agent running under least-privilege access in AWS and fully inside a local boundary, and compare the two with numbers, not impressions.

| # | Criterion | Target | How measured |
|---|---|---|---|
| S1 | AWS run succeeds under the dedicated roles and gives a correct result | Exit code 0, a valid `ApplicantProfile`, and it matches the hand-labelled expected profile for the test input on the key fields | ECS task `STOPPED` with exit 0; output in CloudWatch; eval scorer run on that output |
| S2 | On-prem run succeeds with no internet route | Exit code 0 and a valid `ApplicantProfile` | Container on an `--internal` network. An outbound probe to `api.openai.com` fails |
| S3 | Same test input on every backend | 3 of 3 backends run on `docs/test_input.json` | Run log lists the input file's SHA-256 for each run |
| S4 | IAM is least privilege | Every action has a written justification. No `*` in Action. No `*` in Resource except the two listed exceptions: `ecr:GetAuthorizationToken`, and the log-stream suffix of the one log group (§9, D10) | Policy JSON is checked by a unit test, plus the IAM screenshot |
| S5 | Field accuracy is measured | Score reported for each backend over the 3 apps × 3 repeats | Eval harness compares output against hand-labelled expected profiles |
| S6 | No PII reaches CloudWatch | 0 national-ID matches in the log group after the eval run | Redaction unit tests, plus a CloudWatch Logs Insights query over the log group |
| S7 | Infrastructure is reproducible and removable | `terraform apply` and `terraform destroy` both succeed. No billable resources left afterwards | Terraform output, plus a check in the Billing console the next day |
| S8 | CI is green | pytest (fast tests) and image build pass on every PR | GitHub Actions |

**Non-goals**
- Deploying the other three Week 8 agents, or the full pipeline.
- A long-running service, load balancer or public endpoint. The agent runs as a one-off task.
- vLLM, GPUs, or a real air-gapped data centre. We describe vLLM in the docs as the production choice but do not build it.
- Pushing images from CI to AWS. CI builds and tests only, so CI holds no AWS credentials.
- Fine-tuning or changing prompts to make the 3B model score better. We report the gap as it is.

## 2. Architecture and data flow

**Shared core (unchanged from Week 8):** the `uw` CLI loads a `RawApplication` JSON, validates it, runs the intake step, and emits an `ApplicantProfile`. The LLM call goes through `LLMClient.complete(LLMRequest) -> LLMResponse` in `ports.py`. `cli.py build_llm` picks the adapter.

**New adapters (this repo):** `OpenAILLM` (the `openai` SDK, replacing the vendored `AnthropicLLM` in M1b), `BedrockLLM` (boto3 `bedrock-runtime`, Converse API) and `OllamaLLM` (HTTP to `OLLAMA_HOST`). The backend is chosen with `UW_LLM_BACKEND=openai|bedrock|ollama`.

### 2a. AWS (two task definitions, one image)

```
ECR ──pull (via ecr.api, ecr.dkr endpoints + S3 gateway)──┐
                                                          ▼
          ┌──────────── VPC (us-east-1, one AZ) ─────────────────────┐
          │  Private subnet (no route to IGW)                         │
          │   ┌──────────────────────────┐                            │
          │   │ Fargate task: intake     │──logs──▶ logs endpoint ────┼─▶ CloudWatch Logs
          │   │ SG: no inbound,          │──bedrock──▶ bedrock-runtime│─▶ Bedrock   [bedrock variant]
          │   │     443 out only         │──secret──▶ secretsmanager ─┼─▶ Secrets Mgr [openai variant]
          │   └──────────────────────────┘──https──▶ NAT (temporary) ─┼─▶ api.openai.com [openai variant]
          └───────────────────────────────────────────────────────────┘
```

The drawing shows one private subnet. The proposal (D11) is two, in the same AZ, so the Bedrock path never has a default route, even while the NAT exists:

- **Bedrock variant:** runs in `private-bedrock`, whose route table holds the local route and the S3 gateway only, always. No NAT and no secret. Its task role allows `bedrock:InvokeModel` on the `us.openai.gpt-6.2-sol` inference-profile ARN and the model ARN in us-east-1, the one region the profile routes to from us-east-1 (§9). Its execution role cannot read the OpenAI secret.
- **OpenAI variant:** runs in `private-openai`, whose route table has a default route to a NAT gateway in a public subnet. That subnet, the NAT, the internet gateway and the `secretsmanager` endpoint all sit behind one Terraform variable (`enable_openai_variant`, off by default) and exist **only while that demo runs**. Its own execution role reads one secret (`OPENAI_API_KEY`), and its task role is empty.

Interface endpoints are reachable from both subnets, so the second subnet adds no endpoint cost.

### 2b. Simulated on-prem

```
Mac (host) ── docker network create --internal uw-airgap
   ├── ollama container (model pre-loaded into a volume) ── on uw-airgap only
   └── intake container (image loaded from a tarball)    ── on uw-airgap only
         OLLAMA_HOST=http://ollama:11434
```

Note: `--network none` would cut the agent off from Ollama as well. An `--internal` network gives the same proof (no route out) while still letting the two containers talk to each other. The proof is a probe from inside the agent container: `pip install`, `curl https://api.openai.com` and DNS resolution of public names must all fail, while `http://ollama:11434/api/tags` succeeds.

### Trust and cost boundaries

| Boundary | Where | Data crossing | Paid? |
|---|---|---|---|
| B1 | Task to `api.openai.com` via NAT | Full application text | Yes: tokens + NAT hours/GB |
| B2 | Task to Bedrock via PrivateLink | Full application text (stays in the AWS region) | Yes: tokens + endpoint hours/GB |
| B3 | Task to CloudWatch Logs | Logs (redacted, §5) | Yes: ingestion/storage |
| B4 | Task to Secrets Manager | API key | Yes: per secret/month + API calls |
| B5 | Agent container to Ollama container | Full application text (never leaves the Mac) | No marginal cost |

## 3. Data

| Source | Owner | Changes? |
|---|---|---|
| `data/applications/app_001_low_risk.json`, `app_002_high_risk.json`, `app_003_borderline.json` (Week 8) | Julian | Frozen for this lab. Copied in with a SHA-256 recorded |
| `docs/test_input.json` | This repo | Set once in M0, then frozen |
| `eval/expected/*.json` (hand-labelled `ApplicantProfile` per app) | Julian and Niraj | Written in M0, **before** any backend is tuned or compared |

All three apps are synthetic. No real applicant data is used. National IDs in them are still treated as PII, so we practise the handling we would need with real data.

**Validation at ingestion:** reuse the Week 8 `RawApplication` model. Missing fields, wrong types or unexpected formats raise an error and exit non-zero; nothing is defaulted silently. Model output is validated against `ApplicantProfile` in the same way. A backend that returns invalid JSON counts as a failure in the eval (with retries counted), not a crash.

**Lineage on every run record:** `input_file`, `input_sha256`, `backend`, `model_id`, `prompt_version`, `image_digest` (or `local`), `git_sha`, `run_id`, `timestamp_utc`. This lets the eval and the PDF show which version produced which output.

## 4. Cost transparency

All prices are for us-east-1 and were checked on 2026-12-07 unless marked **unverified**. Figures are estimates.

### Unit prices

| Item | Price | Source / status |
|---|---|---|
| Fargate x86 | $0.000011244 per vCPU-second, $0.000001235 per GB-second | [AWS Fargate pricing](https://aws.amazon.com/fargate/pricing/), verified |
| Fargate ARM | $0.0000089944 per vCPU-second, $0.0000009889 per GB-second | Same, verified |
| GPT-6.2 Sol (OpenAI API), `gpt-6.2-sol` | $2 / M input tokens, $10 / M output tokens (reasoning tokens bill as output) | [OpenAI model page](https://developers.openai.com/api/docs/models/gpt-6.2-sol), read 2026-12-08, verified |
| GPT-6.2 Sol on Bedrock, `us.openai.gpt-6.2-sol` profile | $2.20 / M input tokens, $11 / M output tokens (10% over the API rate), up to 272K input tokens | [Bedrock model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-2-sol.html) Geo CRIS row, read 2026-12-08, verified. The global profile is $2 / $10 and is not used, because it can route outside the US. Sold through AWS Marketplace, so the first Bedrock bill line confirms the rate |
| Claude Sonnet 5.5 (M0 baseline only) | $2 / M input, $10 / M output | [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing), verified. Kept for the M0 run record; no longer a backend |
| Interface VPC endpoint | ~$0.01 per endpoint per AZ per hour, $0.01/GB | Per-GB verified ([PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/)). Hourly rate **unverified** |
| S3 gateway endpoint | Free | [VPC pricing](https://aws.amazon.com/vpc/pricing/), verified |
| NAT gateway | ~$0.045/hour + $0.045/GB | Verified for us-east-2 only. us-east-1 **unverified** |
| Public IPv4 address (NAT) | $0.005/hour | VPC pricing, verified |
| Secrets Manager, ECR storage, CloudWatch Logs | A few cents at this volume | **Unverified**, expected under $0.10 total |
| Ollama on the Mac | $0 marginal | Hardware and electricity not costed |

### Unit cost per intake run (estimate until the M1b baseline)

Measured on 2026-12-08 in M0: Sonnet 5.5 on the frozen test input (APP-003) used 1,220 input and 145 output tokens, $0.0039 per run (`eval/baseline/app_003_anthropic.json`). GPT-6.2 Sol has not been run yet. The estimate below keeps the 1,220 input tokens (same prompt and input) and assumes **700 output tokens**: about 145 visible plus reasoning tokens at `low` effort. GPT-6.2 Sol rejects reasoning effort `none`, so some reasoning spend is unavoidable. M1b replaces these figures with the measured baseline.

- **Tokens (GPT-6.2 Sol, OpenAI API):** 1,220 × $2/M + 700 × $10/M = $0.00244 + $0.00700 = **~$0.0094 per run**
- **Tokens (GPT-6.2 Sol, Bedrock `us.` profile):** 1,220 × $2.20/M + 700 × $11/M = $0.00268 + $0.00770 = **~$0.0104 per run**
- **Fargate (0.25 vCPU, 0.5 GB, billed at the 1-minute minimum):** 0.25 × 60 × $0.000011244 + 0.5 × 60 × $0.000001235 = $0.00017 + $0.00004 = **~$0.0002 per run**
- **Ollama:** **$0** marginal, but slower (latency is measured in the eval).

**Measured on Fargate in M5 (2026-12-09, 19:18 UTC).** One task of the OpenAI variant on the frozen test input, image `sha256:a6531d2a…9eaa7`, task definition `cohort2-teamjulian-underwriting-openai:1`, ARM64, 0.25 vCPU and 0.5 GB:

- **Result:** `lastStatus: STOPPED`, `exitCode: 0`, `stopCode: EssentialContainerExited`. The container ran for 7 seconds; from the start of the image pull to the task stopping was 42 seconds, under the 1-minute billing minimum.
- **Tokens:** 548 input and 136 output, **$0.002456**, the same counts as the local baseline. The CloudWatch cost line reads `model gpt-6.2-sol  tokens in 548 out 136 total 684  cost $0.002456`.
- **Fargate:** 0.25 × 60 × $0.0000089944 + 0.5 × 60 × $0.0000009889 = **$0.0002** at the ARM rates.
- **Roles:** the task definition names `cohort2-teamjulian-underwriting-task-openai` and `cohort2-teamjulian-underwriting-exec-openai`. `describe-tasks` does not return role ARNs unless they are overridden at `run-task`, so they are read with `describe-task-definition` on the revision the task ran.
- **PII:** the log group held 19 events, all from this task. The Logs Insights query `filter @message like /[0-9]{3}-[0-9]{2}-[0-9]{4}/` returned 0 rows, and a counted form of the same pattern reported 19 events and 0 matches. Name, date of birth, national ID and postcode print as `[REDACTED]`.
- **First proofs:** the `:log-stream:*` resource (D10), the S3 prefix-list egress for image layers, secret injection by ARN, and the read-only root filesystem all worked on the first run.
- **Gaps against the rules:** the cost line has no `backend` or `run_id`, and the run prints no `input_sha256`, although `CLAUDE.md` and the lineage line above require them. The SDK's request line also logs the Foundry endpoint's host name. Neither is fixed here.

**Measured on Fargate in M6 (2026-12-10, 14:44 UTC).** One task of the Bedrock variant on the frozen test input, image `sha256:493339a4…3272b` (tag `404e23c`, rebuilt because the M5 image predates the Bedrock adapter), task definition `cohort2-teamjulian-underwriting-bedrock:1`, ARM64, 0.25 vCPU and 0.5 GB, in `private-bedrock` with no public IP. No NAT gateway, internet gateway or Elastic IP existed in the VPC, and `enable_openai_variant` was false:

- **Result:** `lastStatus: STOPPED`, `exitCode: 0`, `stopCode: EssentialContainerExited`. The container ran for 4 seconds; from the start of the image pull to the task stopping was 36 seconds, under the 1-minute billing minimum.
- **Input:** the task printed `input_sha256 c78972ce7e1c0473af673dcfd537b4f46be12a60dbbda4f7da27e272be84a73f`, the hash of `docs/test_input.json` and the one in `eval/baseline/`. The M5 OpenAI run printed no hash (its image predates the print), so the two AWS runs are tied by running the same file from the same repo path, not by two matching log lines.
- **Tokens:** 548 input and 123 output, **$0.002559** at the `us.` profile rates. The CloudWatch cost line reads `model us.openai.gpt-6.2-sol  tokens in 548 out 123 total 671  cost $0.002559`. Same input count as the OpenAI run, 13 fewer output tokens, and 4% dearer because of the 10% profile premium.
- **Fargate:** **$0.0002**, as in M5.
- **Roles:** the task definition names `cohort2-teamjulian-underwriting-task-bedrock` and `cohort2-teamjulian-underwriting-exec-bedrock`.
- **PII:** the log group held 38 events, 19 from each AWS run. The Logs Insights query `filter @message like /[0-9]{3}-[0-9]{2}-[0-9]{4}/` returned 0 rows, and the counted form reported 19 events and 0 matches in each stream. The filter query's statistics said 19 records scanned, not 38, on two tries; that is unexplained, so the counted form, which scanned all 38, is the evidence. Name, date of birth, national ID and postcode print as `[REDACTED]`.
- **First proofs:** the two-ARN `bedrock:InvokeModel` policy on the task role, the same two ARNs on the `bedrock-runtime` endpoint policy, a Converse call through the endpoint's private DNS, and an image pull through `ecr.api`, `ecr.dkr` and the S3 gateway with no NAT all worked on the first run.
- **Gaps against the rules:** the cost line still has no `backend` or `run_id`; the model id `us.openai.gpt-6.2-sol` and the `bedrock/` stream prefix identify the backend instead. The run prints no `run_complete` line, which screenshot 3 (Screenshot capture plan) lists; the exit code from `describe-tasks` stands in for it. Neither is fixed here.
- **Eval leg (2026-12-10, Niraj's laptop, `cohort2-power`, no infrastructure involved):** the M7 harness's `run_eval` on `us.openai.gpt-6.2-sol`, 3 applications × 3 repeats. 9 runs, 0 escalated, mean accuracy 1.000, 0 retries, p50 latency 1,331 ms, p95 1,759 ms, mean cost $0.002326 a run, $0.0209 in total. Rows are in `eval/results_bedrock.csv`, with the same three input hashes as `eval/results.csv`. `uw eval` does not accept `bedrock` yet (`EVAL_BACKENDS`), so the leg ran through a one-off driver that calls the same harness functions; adding the rows to the combined table is M7 work.

### Fixed costs while infrastructure is up (estimate)

| Resource | Count | Per hour | Per day | If forgotten for a month (730 h) |
|---|---|---|---|---|
| Interface endpoints (ecr.api, ecr.dkr, logs, bedrock-runtime, secretsmanager), 1 AZ | 5 | $0.05 | $1.20 | $36.50 |
| NAT gateway + its public IP (OpenAI demo only) | 1 | $0.05 | $1.20 | $36.50 |

This is why teardown is part of the plan (§10) and why we use one AZ. One AZ is acceptable for a lab task. Production would use two or more AZs for availability, which doubles endpoint cost.

### Lab total (estimate)

| Item | Arithmetic | Estimate |
|---|---|---|
| Eval, paid backends | 3 apps × 3 repeats = 9 runs each: 9 × $0.0094 (API) + 9 × $0.0104 (Bedrock) | $0.18 |
| Dev and debug runs, M1b baseline included | ~45 runs × $0.0094 | $0.42 |
| Endpoints | ~2 days up × $1.20 | $2.40 |
| NAT | ~3 hours × $0.05 | $0.15 |
| Fargate, ECR, logs, secret | | < $0.20 |
| **Total** | | **~$3.30** |

### Measurement, controls and reporting
- **Measurement:** every LLM call logs `model_id`, `input_tokens`, `output_tokens`, `cost_usd`, `backend`, `env` and `run_id`, using Week 8 `observability/pricing.py`. That module errors on unpriced models, so M0 added the Sonnet 5.5 entry (the M0 baseline needed it), M1b adds `gpt-6.2-sol` at $2 / $10, M3 adds the Ollama model ($0), and M6 adds the Bedrock entry, keyed by the profile id `us.openai.gpt-6.2-sol` at $2.20 / $11 (the id the adapter sends and reports). Output tokens include reasoning tokens, so the adapter reports the total output count the API bills. This keeps the "fail loudly" behaviour.
- **Naming and tagging (shared account, D13):** the AWS account is shared with the other cohort teams. Every named resource starts with the prefix `cohort2-teamjulian-underwriting`, written once as a Terraform local. All Terraform resources carry `Cohort=cohort2`, `Team=teamjulian`, `Project=underwriting`, plus `owner=<name>` and `env=lab`, through the provider's `default_tags`. The prefix is how we tell our resources from another team's, and no command of ours touches a resource outside it. Cost Explorer can filter on the tags only if the cohort admin has activated them as cost-allocation tags (not yet confirmed).
- **Controls:** an AWS Budget of **$10/month** with email alerts at 50% and 100% (amount to be confirmed, §14). An OpenAI project budget limit on the key's project. The eval harness refuses to start if its projected cost is over a `--max-cost-usd` flag (default $1).
- **CI cost:** CI never calls a paid model. Slow tests (`-m slow`) run only locally.
- **Reporting:** the eval writes `eval/results.csv` and a Markdown table with cost, latency and accuracy per backend. That table goes straight into deliverable item 8.

## 5. Logging

- **Format:** JSON lines on stdout, one object per event, with levels DEBUG/INFO/WARNING/ERROR. On AWS, the `awslogs` driver ships stdout to CloudWatch log group `/cohort2-teamjulian-underwriting/intake` with **7-day retention**. Locally, logs go to stdout and `runs/<run_id>.jsonl`.
- **Correlation:** every line carries `run_id` and `trace_id`.
- **Per stage:** `input_loaded` (file, sha256, field count), `validation_ok|failed`, `llm_request` (backend, model, prompt_version), `llm_response` (tokens, latency_ms, cost_usd, attempt), `output_validated`, `run_complete` (status, total_ms).
- **Never logged:** API keys or secrets; national IDs; full prompt or response bodies at INFO. Prompt and response bodies may appear only at DEBUG, only locally, and only after redaction.
- **PII redaction (scope item 5, built in M2):** `observability/redaction.py`. The CLI installs one stdout handler on the root logger and attaches the redaction filter to every root handler. It goes on the handlers, not the root logger itself, because Python runs a logger's filters only for records logged on that logger; records from `openai` or `httpx` loggers propagate to root's handlers and would skip a filter on root.
  1. Field-based: these keys are replaced with `"[REDACTED]"` before serialisation, wherever they appear (Julian decided 2026-12-08, M0):
     - `RawApplication`: `submitted_text` (it holds the name, date of birth and street address), and the `form_fields` keys `national_id` and `email`.
     - `ApplicantProfile`: `full_name`, `date_of_birth`, `national_id` and `property_postcode`.
  2. Pattern-based: regexes for formats found in the test data catch values in free text: SSN-style national IDs (`\b\d{3}-\d{2}-\d{4}\b`) and email addresses.
  3. Fail closed: if the filter raises, the line is dropped and a counter goes up. The raw line is never emitted.
  4. Printed output too (Julian decided 2026-12-08, M2): on Fargate all of stdout reaches CloudWatch, so `uw run` prints the profile through the same redaction. Listed fields show `[REDACTED]` (this replaces the earlier last-four ID mask), and error lines are pattern-masked.
  5. Each rule has a mutation in `mutations.toml`.
  
  Reason: field-based redaction is precise but misses PII inside free text. Patterns catch those, but cannot know every format. Using both covers more than either one alone.
- **Search:** CloudWatch Logs Insights on AWS. `jq` locally.

## 6. Tracing

- **One trace per run**, with spans: `load_input`, `validate_input`, `build_prompt`, `llm_call` (one child span per attempt), `parse_output`, `validate_output`.
- **Reuse Week 8 observability first.** If it already emits spans, keep its format. If not, use the OpenTelemetry SDK with a JSON console exporter, so spans land in the same log stream as the logs and share `trace_id`.
- **Why not X-Ray:** the task is a one-shot job. X-Ray would need an ADOT sidecar, extra IAM permissions (`xray:PutTraceSegments`) and an `xray` VPC endpoint. That adds cost and widens the role, with no benefit for a single-span-tree job. We say this in the access-control doc as a deliberate least-privilege choice.
- **Each `llm_call` span records:** backend, model_id, prompt_version, input/output tokens, latency_ms, attempt number, outcome. There are no retrieved documents in intake. This is enough to rebuild any output from the run record.

## 7. Metrics and alerting

| Measure | Kind | Source | Alert |
|---|---|---|---|
| Run success rate per backend | Service | Eval results | None (lab). Reported in the eval table |
| Latency p50 / p95 per backend | Service | `llm_call` spans | None. Reported |
| Retries per run | Service | `attempt` field | None. Reported |
| Field accuracy per backend | Quality | Eval harness | None. Reported |
| Cost per run and lab total | Cost | `cost_usd` in logs | AWS Budget at $5 and $10, emailed to Niraj (AWS account owner) and Julian |
| PII matches in logs | Security | Logs Insights query | Manual check after each AWS run. Any match blocks the PDF until fixed |

No paging or on-call: there is no live service.

## 8. Quality and testing

**Static checks:** `ruff format`, `ruff check`, `mypy --strict` and `pyright` in strict mode (the checker Pylance runs, so the editor and CI agree) on new code, run locally and in CI. Reason: these catch typos and type errors in seconds, before a slow docker or AWS cycle.

**Test layers**

| Layer | Marker | Covers | Dependencies |
|---|---|---|---|
| Unit | (default) | Adapters (request mapping, response parsing, error mapping), backend selection, redaction filter, eval scorer, cost calculation, IAM policy content | Fakes only: a fake `LLMClient`, `botocore.stub.Stubber` for Bedrock, a fake HTTP transport for Ollama. Zero network |
| Integration | `slow` | `OllamaLLM` against real local Ollama; `BedrockLLM` against real Bedrock; container smoke test (`docker run ... --help`) | Real services, run locally only |
| Infra | (CI) | `terraform fmt -check`, `terraform validate`, plus a unit test that loads the rendered IAM policy JSON and asserts the exact action list | No AWS credentials |
| Evaluation | `eval` | 3 apps × 3 backends × 3 repeats against expected profiles | Real backends, run manually |

**Test-driven development.** All production code in this repo is written test-first, following the `aaa-unit-testing` TDD loop:
1. **Red:** name the next behaviour as `unit_condition_expected`, write one Arrange-Act-Assert test with as few asserts as the behaviour needs (one is the ideal, four the limit), run it, and confirm it fails for the right reason (not an import error).
2. **Green:** write the least code that passes, then run `pytest -m "not slow"`.
3. **Refactor** while green.
4. When a unit is done, add its `test_real_` slow twin against the real dependency.

Reason: seeing a test fail first proves it can catch the bug. Tests written after the code tend to describe the code instead of the requirement. Where practical, the failing test is committed before or with the code, so red-before-green shows in history. Every bug gets a failing regression test before its fix.

The per-milestone test-first backlogs are in §13.

**Evaluation design**
- **Fixed set:** the 3 Week 8 apps. Expected profiles are hand-labelled in M0, before any backend is compared. Reason: labelling after seeing outputs biases the labels toward whichever model we saw first.
- **Baseline:** `OpenAILLM` with GPT-6.2 Sol, run locally (outside any container) in M1b, on the same frozen input and expected profiles as M0. The M0 Sonnet 5.5 run stays in `eval/baseline/` as a record but is not compared in the eval.
- **Scoring:** per-field exact match for categorical and numeric fields; normalised match for strings. The score also checks what must **not** appear: invented fields, a national ID copied into the profile when not expected, or values not present in the input (hallucination check).
- **One variable at a time:** the Bedrock comparison uses the same model (GPT-6.2 Sol) and prompt as the API baseline, so only the hosting path changes. The Ollama comparison changes the model, and we report it as such.
- **Not covered:** 3 synthetic apps cannot show statistical significance. Results show the size of the gap, not a rigorous ranking. Adversarial inputs and very long applications are not tested.

## 9. Security

- **Secrets:** `OPENAI_API_KEY` lives in AWS Secrets Manager for the AWS run and in the local `.env` for local runs. `.dockerignore` excludes `.env`, `.git` and `runs/`. A CI step asserts that `.env` is not in the built image. Keys never appear in logs, screenshots or the PDF. Any key that is exposed is rotated in the OpenAI dashboard. The Bedrock variant needs no key: it calls Bedrock with the task role (SigV4), not with a Bedrock API key.
- **IAM (scope item 1 and rubric item 1).** Four roles: an execution role and a task role for each variant (D11). Each has a justification table in the deliverable doc:

  | Role | Permission | Resource | Why needed |
  |---|---|---|---|
  | Execution role, both variants | `ecr:GetAuthorizationToken` | `*` (AWS does not support resource scoping for this action) | Get a token to pull the image |
  | Execution role, both variants | `ecr:BatchGetImage`, `ecr:GetDownloadUrlForLayer`, `ecr:BatchCheckLayerAvailability` | This one repository ARN | Pull this image's layers, and nothing else |
  | Execution role, both variants | `logs:CreateLogStream`, `logs:PutLogEvents` | Log streams of the one log group: `...:log-group:/cohort2-teamjulian-underwriting/intake:log-stream:*` | Ship container stdout. `PutLogEvents` acts on a log stream, and the `awslogs` driver names each stream after the task id, so the stream part cannot be written in advance. The group part is exact. The log group is created by Terraform, so `CreateLogGroup` is not granted |
  | Execution role, openai variant only | `secretsmanager:GetSecretValue` | One secret ARN | Inject `OPENAI_API_KEY` at start-up, so it is never baked into the image |
  | Execution role, bedrock variant | nothing more | | A separate role, so a Bedrock task cannot read the OpenAI secret |
  | Task role, openai variant | none | | The app calls no AWS APIs. An empty role shows that |
  | Task role, bedrock variant | `bedrock:InvokeModel` | Two ARNs: the `us.openai.gpt-6.2-sol` inference-profile ARN in us-east-1, and the `openai.gpt-6.2-sol` foundation-model ARN in us-east-1 | The only AWS call the agent makes. On `bedrock-runtime`, Bedrock serves the model through the `us.` or `global.` profile only (no in-region calls), and IAM checks both the profile and the model in whichever region the profile routes the call to. Called from us-east-1, the `us.` profile routes to us-east-1 only (see the note below) |

  **Two ARNs, not four (corrected 2026-12-09).** This row listed four ARNs, taken from the model card, which says the `us.` profile routes to us-east-1, us-east-2 and us-west-2. The profile's `models` list depends on the region it is called from. `GetInferenceProfile us.openai.gpt-6.2-sol`, read in each region on 2026-12-08, lists all three regions when called from us-east-2 or us-west-2, but only us-east-1 when called from us-east-1, which is where our tasks run. So the task role and the endpoint policy name two ARNs. AWS can add destinations to the profile later. If it does, the invoke fails with `AccessDeniedException` naming the new region's model ARN, and the fix is one line, the ARN local in `infra/terraform/main.tf`. With one destination region, the risk that an account policy blocks Bedrock in us-east-2 or us-west-2 (§12) no longer applies.

  **Marketplace subscription.** GPT-6.2 Sol is a third-party model sold through AWS Marketplace. Niraj accepts the subscription once from the Bedrock console under his own role before the first task runs, so the task role needs no `aws-marketplace:*` permission. If the first invoke still fails with `AccessDeniedException`, CloudTrail shows which action or ARN was missing (§11).

  **Wildcards (D10).** Two Resource wildcards are allowed and no others: `*` for `ecr:GetAuthorizationToken`, and the `:log-stream:*` suffix on the one log group. A unit test holds the allowed set, so a third wildcard fails the build. The log-stream ARN shape is taken from the AWS ARN format and is first proven by the first Fargate run.

  Not using the AWS managed `AmazonECSTaskExecutionRolePolicy`, because it grants ECR pull and log writes on `*`. A trust policy with `aws:SourceAccount` condition limits each role to ECS tasks in this account. The account is shared, so this condition does not separate us from the other teams; the prefix on role names and the exact resource ARNs do. No human credentials are used by the task.
- **Network:** two private subnets in one AZ (§2a). `private-bedrock` never has a route to an internet gateway or NAT. `private-openai` has a NAT route and exists only for the openai demo. Security group: **no inbound rules**; outbound TCP 443 only, to the VPC CIDR (endpoints) plus `0.0.0.0/0` only on the openai variant. Endpoint security group allows inbound 443 only from the task SG. An endpoint policy on `bedrock-runtime` limits it to `bedrock:InvokeModel` on the same two ARNs as the Bedrock task role (four until 2026-12-09, see the IAM note above).
- **Container:** pinned `python:3.12-slim` base by digest, non-root user, read-only root filesystem, no shell tools added.
- **Dependencies:** pinned exactly in `pyproject.toml`; `pip-audit` in CI; ECR scan-on-push enabled.
- **Sensitive data:** synthetic only. Redaction (§5) still applies, because the lab is practice for real regulated data.

## 10. Delivery process

- **Branches:** short-lived, one purpose each (`feat/ollama-adapter`, `infra/vpc`), merged by PR into a protected `main`. Each person's PRs are reviewed by the other, so both understand both halves for the write-up.
- **CI (scope item 6), ordered fast to slow:** `ruff`, then `mypy` and `pyright`, then `pytest -m "not slow"` with the branch-coverage floor, then `pip-audit`, then the mutation check (`mutations.toml`), then `terraform fmt/validate`, then `docker build`, then the image check (no `.env`, runs as non-root, `uw --help` exits 0). No AWS credentials in CI.
- **Environments:** `local` (native Python), `airgap` (Docker internal network), `aws-lab` (Terraform workspace). No staging or production.
- **Release to AWS:** local `docker buildx build --platform linux/amd64` (or arm64, §14), tag with the git SHA, push to ECR, `terraform apply` with the new image digest, then `aws ecs run-task`. Terminal output is captured for deliverable item 2.
- **AWS profiles (D14):** Niraj signs in through IAM Identity Center with two roles. Power User (`cohort2-power`) is for everyday and read-only work: `docker push`, Bedrock `slow` and eval runs, Logs queries. Admin (`cohort2-admin`) is used for `terraform apply`, `terraform destroy` and `aws ecs run-task`, because those create or pass IAM roles. It is also used for two things that change nothing, because Power User cannot read IAM: `terraform plan` (it refreshes the roles once they exist), and read-only IAM calls (`aws iam get-*` and `list-*`, or the IAM console for screenshot 1) on roles under the prefix. Every Admin command waits for Niraj's explicit go-ahead each time. There is no default profile, so a command without `--profile` fails instead of running under the wrong role.
- **Rollback:** re-run the task definition revision pinned to the previous digest. Tags are immutable in ECR, so a digest cannot change under us.
- **Teardown (scope item 4):** `terraform destroy` removes everything, including the ECR repo (`force_delete = true`) and the secret (`recovery_window_in_days = 0`). The NAT gateway lives in its own Terraform module behind a variable, so it can be destroyed on its own right after the openai demo. The next day, check the Billing console for leftovers.

## 11. Operations

**Owners:** Niraj owns the AWS account, the Terraform state, the budget and teardown. Julian owns the Mac on-prem environment, CI and the eval results.

**Runbook**

| Symptom | Likely cause | Check | Fix |
|---|---|---|---|
| Task stuck in `PENDING`, then `CannotPullContainerError` | Missing ecr.dkr, ecr.api or S3 gateway endpoint, or SG blocks 443 | Task "stopped reason"; endpoint SG rules | Add the endpoint or rule |
| `ResourceInitializationError` (secrets) | Missing secretsmanager endpoint, or execution role lacks the secret ARN | Stopped reason | Fix the endpoint or policy |
| `AccessDeniedException` from Bedrock | Marketplace subscription for GPT-6.2 Sol not accepted, or ARN is a model ARN when an inference profile is required | CloudTrail event; Bedrock console model access | Accept the subscription, update ARNs |
| Task exits 1 with validation error | Model returned invalid JSON | `llm_response` and `output_validated` logs | Check retry count; compare with the eval |
| Ollama run very slow | Docker on macOS cannot use the Apple GPU, so the model runs on CPU | Latency in spans | Expected; document it. Native Ollama for a speed comparison |
| Agent container can reach the internet | Network created without `--internal` | `docker network inspect uw-airgap` | Recreate the network |

**Incident write-up:** any failure that costs more than 30 minutes goes into `docs/INCIDENTS.md` as symptom, cause, evidence, fix. These make good material for the architecture-change section of the PDF.

## 12. Risks and assumptions

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Bedrock GPT-6.2 Sol needs a cross-region inference profile | Confirmed 2026-12-08 from the model card (no in-region calls on `bedrock-runtime`) | Medium: IAM and the endpoint policy list two ARNs, not one (§9); the regional profile costs 10% more than the API (§4) | Document why the two ARNs are still least privilege. Updated 2026-12-09: from us-east-1 the profile routes to us-east-1 only, so the earlier open question, whether an account policy blocks Bedrock in us-east-2 or us-west-2, no longer applies. If AWS adds a destination, the invoke fails with `AccessDeniedException` naming that region's model ARN, and the fix is one line (§9) |
| Another team's resources are changed or deleted by our commands (shared account) | Low | High | Prefix on every name, with a fast test that every resource name starts with it; no cleanup command outside the prefix; Admin role only for the three changing commands in §10, plus `terraform plan` and read-only IAM calls |
| Bedrock model access not approved in time | Low | Medium | Request access in M0, not M6 |
| GPT-6.2 Sol is not listed in Niraj's account (only some OpenAI models are) | Medium, until Niraj checks | Medium | Niraj checks that `us.openai.gpt-6.2-sol` appears in the Bedrock console before M1b starts. If it does not, pick the closest OpenAI model listed there for both backends and redo the price rows (§4, D15) |
| GPT-6.2 Sol spends more output tokens than planned (reasoning) | Medium | Low | Reasoning effort `low`; M1b measures the real count and updates §4; the eval's `--max-cost-usd` guard still applies |
| Changing the external API model after M0 to M2 merged | Certain (decided 2026-12-08) | Low | M1b swaps one adapter behind the existing `LLMClient` port and `cli.BACKENDS` table. Agent logic, expected profiles, redaction and frozen inputs are unchanged |
| Julian's air-gap proof (M4) and CI image step wait on Niraj's Dockerfile (M5) | Medium | Medium | Niraj does the Dockerfile first in M5, right after the shared foundation |
| Bedrock leg of the eval needs AWS access Julian doesn't hold | Medium | Low | The harness is backend-agnostic; Niraj runs the Bedrock leg and commits the results file |
| Infrastructure left running | Medium | Low–Medium (~$1.20/day per group) | Teardown step in each milestone's done-definition; Budget alert |
| `llama3.2:3b` gives poor or invalid JSON | High | Medium | Use Ollama's JSON/structured-output mode; count retries; report the quality gap honestly rather than tune around it |
| Ollama in Docker on macOS is slow (CPU only) | High | Low | Accept and document; it strengthens the vLLM-for-production argument |
| Scope (6 extras) outruns the deadline | Medium | High | Cut line in §13: rubric-critical milestones come first |
| Real `.env` leaks into an image or the PDF | Low | High | `.dockerignore`, CI image check, screenshot review before export |

**Assumptions**
- Intake runs alone with `uw run <file> --step intake` and needs no other agent's output.
- The `LLMClient` port is the only place the LLM is called. No direct SDK calls elsewhere in intake. Checked in M0.
- `RawApplication` JSON format is as in the three Week 8 app files.
- AWS region is us-east-1. The account is the shared cohort account, and Niraj's Admin role there can create IAM roles and VPCs under our prefix (to be confirmed with the cohort admin, along with any permissions boundary).
- Docker Desktop is installed on Julian's Mac (on-prem) and on Niraj's machine (image build and push).
- Week 8 code is brought into this repo as a vendored copy (§14).

## 13. Milestones

Rubric-critical milestones are marked **(R)**. After the shared foundation (M0 to M2), the two tracks run in parallel. If time runs short, cut extras in this order: eval depth, then CI, then IaC (fall back to documented CLI commands).

| # | Owner | Milestone | Scope item | Screenshots | Depends on |
|---|---|---|---|---|---|
| M0 | Julian + Niraj | Vendor the intake slice of `underwriting` from Julian's local Week 8 project (no other agents, mock sources or their models and ports); intake runs locally on the test input; Sonnet 5.5 baseline; expected profiles labelled; test input frozen; request Bedrock model access | Base (R) | | |
| M1 | Julian + Niraj | Swap layer: `UW_LLM_BACKEND` selection in `build_llm`, model ID from config (Sonnet 5.5 default; its price entry landed in M0) | Base (R) | | M0 |
| M2 | Julian + Niraj | PII redaction log filter | Extra 5 | | M0 |
| M1b | Julian + Niraj | `OpenAILLM` adapter replaces `AnthropicLLM` (removed, with the `anthropic` dependency); `openai` becomes the default backend with `gpt-6.2-sol`; price entry; GPT-6.2 Sol baseline on the frozen input; `.env.example`, README and `CLAUDE.md` updated (D15) | Base (R) | | M1, M2 |
| M3 | Julian | `OllamaLLM` adapter; native on-prem run (GitHub Actions CI for lint, types and fast tests already runs from `.github/workflows/ci.yml`) | Base (R) | 5, 6 | M1 |
| M4 | Julian | Air-gap proof on internal Docker network; CI image checks | Extra 3, extra 6 | 5 (extended), 6 | M3, Dockerfile from M5 |
| M5 | Niraj | Dockerfile and image checks first; then Terraform IAM (`terraform apply -target=module.iam`, confirm and screenshot); then VPC, SG, endpoints, ECR, task definitions; ECR push; openai-variant run on Fargate | Base (R), extra 4 | 1, 2, 3, 4 | M1b, M2 |
| M6 | Niraj | `BedrockLLM` adapter; bedrock-variant run with no NAT; Bedrock leg of the eval | Extra 1 | 1, 3 (updated) | M5 |
| M7 | Julian | Eval harness across all three apps and backends; results table; comparison draft | Extra 2 | 8 | M1b, M3, M6 (Bedrock results) |
| M8 | Julian + Niraj | `DEPLOYMENT.md` (each writes their own half), recommendation written together, PDF assembled; `terraform destroy` (Niraj) | Base (R) | 7, 8 | M4, M6, M7 |

PII redaction (M2) comes before anything reaches CloudWatch (M5), so no unredacted log is ever shipped. IAM is applied and checked before any compute exists, as the lab's suggested approach asks.

### Write-up ownership

| `DEPLOYMENT.md` section | Owner |
|---|---|
| A. IAM | Niraj |
| B. Networking | Niraj |
| C. Architecture changes, AWS side | Niraj |
| C. Architecture changes, on-prem side | Julian |
| D. Air-gap considerations, why clients need on-prem | Julian |
| E. Comparison (cost, complexity, quality) | Julian drafts from the eval |
| E. Recommendation per client type | Julian and Niraj together |

### Definition of done (every milestone)
- Tests for the milestone's behaviours were written first, seen failing for the right reason, then passing.
- Tests meet the `aaa-unit-testing` review checklist.
- Cost and trace data for any run in the milestone are visible in logs.
- PR reviewed by the other person.
- README and this plan are updated; any AWS resources not needed for the next milestone are destroyed.

### Test-first backlogs

**M0 (shared)**
- `run_intake_with_fake_llm_returns_valid_profile` (happy path through the port): covered by the vendored `test_intake_agent_known_application_*` and `test_run_intake_success_returns_exit_ok`
- `run_intake_with_missing_required_field_raises_validation_error`: covered by the vendored `test_intake_agent_model_reports_missing_field_raises_permanent_error` and `test_run_intake_missing_field_returns_permanent_exit_code` (a missing field is a `PermanentError`, exit code 2)
- `test_input_file_sha256_matches_recorded_value` and `test_sample_applications_match_recorded_sha256` (frozen input and samples)
- Scanner cases for `openai`, `httpx`, `httpx2` and `requests` in `FORBIDDEN_IN_CORE`

**M1 (shared)**
- `build_llm_with_unknown_backend_raises_value_error`
- `build_llm_with_backend_env_unset_defaults_to_anthropic` (renamed `..._defaults_to_openai` in M1b)
- `build_llm_with_model_env_unset_uses_sonnet_5_5` (renamed `..._uses_gpt_6_2_sol` in M1b)
- `pricing_for_sonnet_5_5_returns_configured_price`: landed in M0 as `test_call_cost_usd_sonnet_matches_published_rates`
- `test_only_the_anthropic_adapter_imports_the_anthropic_sdk` (architecture test, exact allowed set in `SDK_OWNERS`; replaced by the openai test in M1b)
- Shape for M3 and M6: `build_llm(env, timeout_seconds, backends)` looks up `UW_LLM_BACKEND` in the `cli.BACKENDS` table. Each new adapter adds one entry, a builder taking `(model, timeout_seconds, env)`. M1b replaced the `anthropic` row with an `openai` row. Done in M6: `BACKENDS` has a `bedrock` entry, and `SDK_OWNERS` has `boto3` and `botocore` rows owned by `adapters/bedrock.py`.

**M2 (shared)**
- `redact_with_national_id_field_replaces_value`
- `redact_with_national_id_in_free_text_masks_pattern`
- `redact_with_each_listed_pii_field_replaces_value` (parametrized over the §5 list)
- `redact_with_email_in_free_text_masks_pattern`
- `redact_with_no_pii_returns_line_unchanged`
- `redact_does_not_mutate_input_record`
- `filter_when_redaction_raises_drops_line`
- `redact_with_empty_message_returns_empty`

**M1b (shared)** Code landed on `feat/openai-adapter`. Still open: the paid GPT-6.2 Sol baseline run and the paid smoke test, which need `OPENAI_API_KEY`.
- `openai_complete_maps_request_to_responses_payload` (model, instructions, input, `reasoning.effort=low`, `max_output_tokens`)
- `openai_complete_parses_response_into_llm_response` (text and token counts, reasoning tokens counted as output)
- `openai_complete_with_rate_limit_error_raises_transient_error`: landed as the `rate-limit` case of `test_openai_complete_with_retryable_sdk_error_raises_transient_error`. A 429 with code `insufficient_quota` is `ProviderUnavailableError`, not transient
- `openai_complete_with_authentication_error_raises_permanent_error` (`ProviderUnavailableError`, a `PermanentError`)
- Every exported SDK error class has a reviewed category (`EXPECTED_SDK_ERRORS`), and each HTTP status is checked through the real SDK over a mocked transport
- The request sets `store=False` (application text is personal data) and a strict JSON-schema format
- `pricing_for_gpt_6_2_sol_returns_configured_price`
- `build_llm_with_backend_env_unset_defaults_to_openai`
- `build_llm_with_model_env_unset_uses_gpt_6_2_sol`
- `test_only_the_openai_adapter_imports_the_openai_sdk` (replaces the anthropic `SDK_OWNERS` row; `openai` stays in `FORBIDDEN_IN_CORE`)
- Isolation guard: fast tests cannot see `OPENAI_*` variables, as already holds for `ANTHROPIC_*` (which stays blocked)
- `test_real_openai_complete_returns_text` (`slow` and `eval`, in `tests/eval/test_real_openai.py`; written, not yet run), then the paid baseline run recorded in `eval/baseline/`

**M3 (Julian)** Code landed on `feat/ollama-adapter`. The adapter speaks Ollama's HTTP API with the standard library (`urllib`), so there is no new dependency and nothing extra in the air-gapped image. `urllib` and `http.client` joined `FORBIDDEN_IN_CORE`, and `SDK_OWNERS` has a `urllib` row for the Ollama adapter only. Connection refused or an unknown host is `ProviderUnavailableError`; a timeout or HTTP 5xx is transient; HTTP 404 (model not pulled), any other status, a non-JSON body or output cut off at `max_tokens` is permanent. The model comes from `UW_OLLAMA_MODEL`, not `UNDERWRITING_MODEL`.
- `ollama_complete_maps_request_to_chat_payload`
- `ollama_complete_parses_response_into_llm_response`
- `ollama_complete_with_connection_refused_raises_llm_unavailable`
- `ollama_complete_with_non_json_body_raises_parse_error`
- `ollama_complete_records_token_counts_from_eval_count_fields`
- `pricing_for_ollama_model_returns_zero_cost`
- `build_llm_with_backend_ollama_returns_ollama_llm`
- `test_real_ollama_complete_returns_text` (slow)

**M4 (Julian)** Code landed on `feat/airgap-proof`. The probe is a CLI command, `uw probe-airgap`, built into the intake image, so the image needs no `curl`. It uses the standard library, so `SDK_OWNERS` gives `urllib` a second owner, `src/underwriting/airgap_probe.py`. A check passes when the outcome matches the expectation: any HTTP answer from outside (even a 401) counts as reaching the internet, the pip check is a `--dry-run --ignore-installed` against the index, and Ollama must answer `/api/tags` with a success status. `uw run` now prints `input_sha256` as its first line. The `airgap-*` make targets stage both images as tarballs and copy the model the Mac app already pulled into a volume, so nothing is downloaded twice. The CI image checks named in WEE-11 already ran in the `image` job (M5a), so CI is unchanged; the air-gap tests are local only, because CI has no model.
- `airgap_probe_external_https_fails` (slow, real Docker; unit twins with fakes in `tests/unit/test_airgap_probe.py`)
- `airgap_probe_ollama_tags_succeeds`
- `airgap_probe_pip_install_fails`
- `airgap_network_is_internal`
- `airgap_intake_run_shows_the_frozen_input_sha256`
- `main_prints_input_sha256_of_the_input_file`

**M5 (Niraj)**
- `image_build_excludes_env_file` (CI check)
- `image_default_user_is_not_root`
- `execution_policy_actions_equal_expected_set`
- `execution_policy_resource_wildcards_equal_allowed_exceptions` (the two in §9, D10)
- `execution_role_bedrock_variant_cannot_read_secret`
- `task_role_openai_variant_has_no_statements`
- `security_group_has_no_ingress_rules`
- `bedrock_route_table_has_no_default_route`
- `all_resources_have_cohort_team_project_tags`
- `all_resource_names_start_with_prefix`
- (infra) `terraform validate` passes
- OpenAI-variant run on Fargate: done on 2026-12-09, task `STOPPED` with exit code 0 (measurements in §4). The key is provisioned through Azure Foundry, so the task definition sets `OPENAI_BASE_URL` from `var.openai_base_url`

**M6 (Niraj)** Adapter code landed on `feat/bedrock-adapter`. `BedrockLLM` calls Converse with the output schema in `outputConfig` and `additionalModelRequestFields.text.format.strict` set, as the model card requires. `reasoning.effort` sits beside the documented `reasoning.summary`; that is inferred until the real test runs. botocore retries are off, so retrying is the pipeline's job (M7) and the throttling test checks for one attempt. Throttling, model-not-ready, model timeout, service unavailable and internal server errors are transient; access denied and rejected credentials are `ProviderUnavailableError`; validation, resource not found, model error and unknown errors are permanent. The profile id comes from `UW_BEDROCK_MODEL_ID`, not `UNDERWRITING_MODEL`. `build_llm_with_backend_bedrock_returns_bedrock_llm` is not a fast test: building a boto3 client resolves real credentials. The fast tests check the `bedrock` entry in `BACKENDS` and `bedrock_settings` instead.

Terraform landed on `infra/bedrock-variant` (2026-12-09) and was applied on 2026-12-10. The root `main.tf` names the profile id and builds the two ARNs once, as locals. The `task_bedrock` role gets one inline policy, `bedrock:InvokeModel` on those two ARNs. `bedrock-runtime` joins the interface endpoints in the private-bedrock subnet, and it alone carries an endpoint policy: the same action on the same two ARNs, so a role widened by mistake still cannot reach another model through the VPC. The endpoints module declares its services as one map, service to policy template or null. The ECS variants table gains `bedrock`, under `exec_bedrock` and `task_bedrock`. Its container has no `secrets` and sets `UW_LLM_BACKEND=bedrock`, `UW_BEDROCK_MODEL_ID` from the same profile-id local, and `AWS_REGION`. `run_task.variants.bedrock` is null until `image_digest` is set, and `scripts/aws_run_task.sh bedrock <profile>` needs no change. The apply added four resources and replaced the OpenAI task definition with one on the new image digest. The first Bedrock task ran the same day and proved the two ARNs and the endpoint policy (§4, measured on Fargate in M6).
- `bedrock_complete_maps_request_to_converse_payload` (model id `us.openai.gpt-6.2-sol`)
- `bedrock_complete_parses_converse_response`
- `bedrock_complete_with_throttling_error_raises_transient_error` (was `..._retries_then_raises`: botocore no longer retries)
- `bedrock_complete_with_access_denied_raises_provider_unavailable_error`
- `task_role_bedrock_variant_allows_only_invoke_model_on_listed_arns`
- `bedrock_endpoint_policy_resources_equal_task_role_resources`
- `bedrock_endpoint_policy_allows_only_invoke_model`, `interface_endpoint_policy_only_on_bedrock_runtime`
- `bedrock_locals_name_one_inference_profile_and_its_us_east_1_model`
- `bedrock_container_has_no_secrets`, `bedrock_container_environment_selects_backend_profile_and_region`
- `run_task_output_bedrock_variant_is_null_until_its_task_definition_exists`
- `pricing_for_bedrock_profile_id_returns_configured_price`
- `build_llm_with_backend_bedrock_returns_bedrock_llm`
- `test_real_bedrock_complete_returns_text` (`slow` and `eval`, because it is a paid call; written, not yet run)

**M7 (Julian)** Code landed on `feat/eval-harness`. The harness is a core package, `src/underwriting/evaluation/` (scorer, harness, report), so the style guard forbids it from importing an adapter; `uw eval` in the CLI wires it. It calls `intake_agent` in-process and retries with `call_with_retry`. The claim description is not scored; the national ID is compared on its last four characters; an extra field, an invented claim or a national ID copied into another field each add a failed check. The cost guard projects every run at 3 attempts from each backend's baseline token counts. `results.csv` records a failed run's error type, never its message. First real run on 2026-12-10: both GPT-6.2 Sol and llama3.2:3b scored 1.000 on 9 runs each (`eval/README.md`), so the optional Qwen or Gemma comparison row was not needed. Niraj's Bedrock leg (`eval/results_bedrock.csv`, 1.000 on 9 runs) is merged with `uw eval-merge`, which reads results files back and refuses legs with different input hashes for the same application or the same backend twice; `eval/results.md` now covers all three backends.
- `score_with_identical_profiles_returns_full_accuracy`
- `score_with_one_wrong_field_returns_fraction`
- `score_with_hallucinated_extra_field_counts_as_error`
- `score_with_empty_expected_raises_value_error`
- `eval_with_projected_cost_over_limit_refuses_to_start`
- `eval_results_row_contains_input_sha256`
- `eval_merge_with_external_results_file_includes_bedrock_rows`

## 14. Open decisions

Only Julian and Niraj can make these. A recommendation is given for each. Decided so far: Julian's local Week 8 code, intake agent only, GPT-6.2 Sol for both cloud backends (D15; was Sonnet 5.5 until 2026-12-08), Julian on-prem / Niraj AWS.

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D2 | How Week 8 code gets into this repo | Vendor a copy / git submodule / pip install from git | **Vendor a copy** of the intake slice of the `underwriting` package from Julian's local Week 8 project (never its `.env`): the intake agent, its prompt, the `LLMClient` port, the Anthropic adapter (replaced by `OpenAILLM` in M1b), observability and retry. The other agents and mock sources stay out. Docker build and the air-gap demo then need no network fetch, which is the point of the air-gap section |
| D3 | IaC tool (Niraj) | Terraform / CloudFormation | **Terraform**, if Niraj has used it: `plan` output makes good screenshots and `destroy` is reliable. CloudFormation if you prefer to stay AWS-only with no extra install |
| D4 | Keep the external-API (OpenAI) variant on AWS? | Keep both variants / Bedrock only on AWS | **Keep both**: it needs a temporary NAT (~$0.15) but gives the three-way comparison you asked for, and shows the secret-injection pattern |
| D6 | Test input for the PDF | app_001 / app_002 / app_003 | **app_003_borderline**: a borderline case is where model quality differences show most |
| D7 | CPU architecture | amd64 / arm64 (Graviton, ~20% cheaper) | **arm64**: matches Apple Silicon Macs so no cross-build emulation (check Niraj's machine), and is cheaper. Cost difference is cents either way |
| D8 | Budget cap (Niraj's AWS account) | $5 / $10 / other | **$10** with alerts at $5 and $10 |
| D9 | Deadline | | Needed to date the milestones |

### Proposed by Niraj for the AWS half, waiting for Julian's agreement

The text above already reads as if these are agreed, so the PR that adds them is the place to object. Each changes a rule or a number that both halves rely on.

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D10 | CloudWatch log-stream wildcard | Keep "no `*` except `ecr:GetAuthorizationToken`" and fail to ship logs / allow one more named exception / use the managed execution policy | **One more named exception**: `:log-stream:*` on the one log group. `PutLogEvents` acts on a stream, and stream names carry the task id. `CLAUDE.md` and S4 name both exceptions, and a test holds the exact set |
| D11 | Execution roles and private subnets | One of each (as the diagram shows) / two of each | **Two execution roles**, so the Bedrock variant cannot read the OpenAI secret. **Two private subnets**, so the Bedrock path has no default route even while the NAT is up, and one variable removes everything internet-facing. Cost: none (roles are free; endpoints serve both subnets) |
| D12 | Bedrock model id and price | Bare model id (not callable) / `us.` profile / `global.` profile | **`us.openai.gpt-6.2-sol`** at $2.20 / $11 per million tokens (was `us.anthropic.claude-sonnet-5-5` at the same rates before D15). It keeps data in the US. The global profile is 10% cheaper ($2 / $10) but can route anywhere, which weakens the residency argument in the write-up. Effect on the eval: Bedrock and the API are the same model at different prices, so the cost column differs by 10% with no quality reason |
| D13 | Shared-account naming | No convention / prefix and tags | **Prefix `cohort2-teamjulian-underwriting`** on every named resource, and tags `Cohort=cohort2`, `Team=teamjulian`, `Project=underwriting`. The log group becomes `/cohort2-teamjulian-underwriting/intake`. This replaces `project=week9-agent-deploy` |
| D14 | Which AWS role runs what | Admin for everything / Power User by default, Admin for three commands | **Power User by default; Admin for `terraform apply`, `terraform destroy` and `aws ecs run-task`, plus `terraform plan` and read-only IAM calls on roles under the prefix**, each on Niraj's go-ahead (§10). That Power User cannot create or pass IAM roles is how the AWS managed policy works. It cannot read them either: on 2026-12-09, after the `module.iam` apply, `aws iam get-role-policy` under `cohort2-power` returned `AccessDenied` ("no identity-based policy allows the iam:GetRolePolicy action"). So `terraform plan`, which refreshes the roles, and IAM reads for screenshot 1 joined the Admin list. A plan under Power User was not tried; that it fails is inferred from the same denial |

### Decided 2026-12-08: OpenAI models on both cloud backends

| # | Decision | Options | Decision |
|---|---|---|---|
| D15 | Model for the external API and Bedrock, now that only OpenAI models are available on Bedrock in Niraj's account | Change only Bedrock / replace Sonnet everywhere | **Replace Sonnet everywhere (Julian).** Both cloud backends run **GPT-6.2 Sol**: `gpt-6.2-sol` on the OpenAI API ($2 / $10) and `us.openai.gpt-6.2-sol` on Bedrock ($2.20 / $11). Same model on both paths keeps the eval's one-variable rule. Bedrock is called with boto3 Converse over the existing `bedrock-runtime` endpoint, so IAM, the endpoint list and the four-ARN shape are unchanged. Amended 2026-12-09: the shape is two ARNs, not four, because from us-east-1 the profile routes to us-east-1 only (§9 note). Not chosen: `gpt-oss-120b` on Bedrock ($0.15 / $0.60, in-region, one ARN), because it is not on the OpenAI API, so the API and Bedrock would compare two models; and the cheaper GPT-6 Luna ($0.10 / $0.50), which drops a tier from the Sonnet-class choice |

Not changed here and still open with the cohort admin, because the account is shared: who owns the budget alarm (§4, §7, D8 assume Niraj's own account), whether the tags are activated for cost allocation, and whether a permissions boundary applies to roles we create.

---

## Rubric coverage

Audit of this plan against each rubric line. "Covered" means the plan names the work, the evidence and the milestone that produces it.

| Rubric line (pts) | Status | Where in the plan | Evidence in the PDF |
|---|---|---|---|
| IAM least privilege with justification per permission (20) | Covered | §9 IAM table; M5 tests assert the exact action list and no wildcards; IAM applied before compute | Screenshot 1 (both roles, policy JSON); doc §A justification table |
| AWS deploy via ECR + ECS/Fargate under that role (15) | Covered | §10 release steps; M5 | Screenshot 2 shows build, push, `run-task`, and `describe-tasks` with `taskRoleArn` and `executionRoleArn` |
| Networking deliberate and documented (15) | Covered | §2a, §9 Network; M5 SG test | Screenshot 4 (subnet route table with no IGW route, task SG with no inbound, endpoint SG); doc §B reasoning |
| Ollama deploy runs with reasonable output (15) | Covered | §2b; M3, M4 | Screenshots 5 and 6; scorer result against expected profile |
| Docs explain architectural changes, air-gap, why on-prem (15) | Covered | Doc outline §C and §D below, drawn from this week's articles | Screenshot 7 |
| Comparison and recommendation per client type (10) | Covered | §4 costs, M7 eval table, doc outline §E | Screenshot 8 |
| Both deployments on the same test input (10) | Covered | S3; `input_sha256` on every run record | Screenshots 3 and 6 both show the same SHA-256 |

**Gaps closed in this revision:** IAM applied and checked before compute (the lab's step 2); "correct output" on AWS now checked against the expected profile, not just a valid schema; screenshot 2 now must show the role ARNs on the running task; screenshot 4 now must show the route table, not only the SG; doc outline added so rubric lines 5 and 6 have a home.

**Main way to still lose marks:** the 3B model gives a poor profile on the test input. The rubric asks for "reasonable" output, so the doc should show the scorer result and explain any gap, rather than hide it.

## Screenshot capture plan

| # | Screenshot | What to capture | Milestone | Owner |
|---|---|---|---|---|
| 1 | IAM role and policy | IAM console: both execution roles and both task roles, with policy JSON expanded and trust policy | M5 (after `-target=module.iam`), updated in M6 | Niraj |
| 2 | Build, push, deploy | One terminal: `docker buildx build`, `docker push` (digest shown), `terraform apply` summary, `aws ecs run-task`, `aws ecs describe-tasks` with role ARNs and `lastStatus` | M5 | Niraj |
| 3 | AWS run output | CloudWatch log stream for the task: `input_sha256`, the `ApplicantProfile`, `run_complete` exit 0, cost line; one run per AWS variant | M5, M6 | Niraj |
| 4 | Networking config | VPC console: the `private-bedrock` subnet and its route table (local + S3 gateway only); the `private-openai` subnet's route table while the NAT is up; task SG (no inbound, 443 out); endpoint list; NAT shown as temporary for the openai variant | M5 | Niraj |
| 5 | Ollama setup and modified code | `ollama --version`, `ollama list` showing `llama3.2:3b`; `docker network inspect uw-airgap` showing `Internal: true`; the `OllamaLLM` adapter and the `build_llm` change | M3, M4 | Julian |
| 6 | On-prem run output | Terminal: same `input_sha256`, the `ApplicantProfile`, air-gap probe output (external fails, Ollama OK) | M4 | Julian |
| 7 | Deployment doc | `docs/DEPLOYMENT.md` exported, following the outline below | M8 | Both |
| 8 | Comparison and recommendation | Eval table (accuracy, retries, p50/p95 latency, cost per run) plus the recommendation text | M7, M8 | Julian drafts, both sign off |

Before export, check every screenshot for keys, account IDs you would rather mask, and any unredacted PII.

## Deployment document outline (`docs/DEPLOYMENT.md`, written in M8)

- **A. IAM.** Each role, each permission, the resource it is scoped to, and why it is needed. What was deliberately left out (managed policy, `CreateLogGroup`, X-Ray) and why.
- **B. Networking.** Why a private subnet (the task needs no inbound traffic); why no inbound SG rules; why VPC endpoints instead of NAT for AWS services; why the NAT exists only for the external-API variant; why one AZ for the lab and what production would change.
- **C. What changed architecturally between AWS and on-prem.** The agent logic and `LLMClient` port stay the same. Changes: where the model lives (external API or Bedrock, versus a local Ollama container); identity (IAM roles versus no cloud identity at all); secrets (Secrets Manager versus none needed); network path (PrivateLink or NAT versus an internal Docker network); logs (CloudWatch versus local files); packaging (pull from ECR versus a pre-staged image tarball).
- **D. Air-gap considerations and why clients need on-prem.** What an air gap breaks that this course relies on: external LLM APIs, pulling base images, `pip install`. How each was handled here (pre-staged image, vendored code, pre-loaded model). Ollama for development versus vLLM on server hardware for production. Why regulated clients (insurance, banking) require on-prem: data residency, regulation or contract, and security policy that rules out an external API regardless of model quality.
- **E. Comparison and recommendation.** Cost, complexity and output quality from the eval. Recommendation for a client with strict data residency: on-prem, with vLLM and a larger open-weight model for production. Note that Bedrock in the client's region can satisfy residency rules that only require data to stay in a region, so the answer depends on whether the rule is "in region" or "inside our own boundary". Recommendation for a client without such rules: Bedrock or the external API, for model quality and lower operations effort. Note that the same GPT-6.2 Sol is reachable both ways, so the choice between them is about the network path, identity and data handling, not the model.

## Rubric checklist (100 pts)

- [x] **IAM role scoped to least privilege**, with a justification for each permission (20)
- [x] **AWS deployment via ECR + ECS/Fargate** runs under that IAM role (15)
- [x] **Networking is deliberate and documented**: subnet choice and security group rules (15)
- [x] **Ollama on-prem deployment** runs and produces reasonable output (15)
- [x] **Docs explain the architectural differences** between the two deployments, air-gap considerations, and why clients need on-prem (15)
- [x] **Comparison of cost, complexity and output quality**, with a recommendation for a strict data-residency client vs one without (10)
- [x] **Both deployments confirmed on the same test input** (10)

## Extended scope checklist

- [x] 1. `BedrockLLM` backend; task role with `bedrock:InvokeModel` on the inference profile and its us-east-1 model ARN; VPC endpoints, no NAT on that path
- [x] 2. Eval harness: 3 apps × all backends; field accuracy, retries, latency, cost
- [x] 3. Air-gap proof: agent container on an internal Docker network, reaching only Ollama
- [ ] 4. IaC for IAM, VPC, SG, ECR, task definitions, with teardown (written and applied; ticked once Niraj has run `terraform destroy` and the Billing console shows nothing left running, WEE-15)
- [x] 5. PII redaction (national IDs) before logs reach CloudWatch
- [x] 6. GitHub Actions CI: lint, types, pytest, image build

## Deliverable checklist

Single PDF, screenshots in this order: built from `docs/report/main.tex` (`make report`), deliverables 7 and 8 from `docs/DEPLOYMENT.md`.

- [x] 1. IAM role and policy
- [x] 2. Terminal output of build, push and deploy to ECS/Fargate
- [x] 3. AWS run output for the test input
- [x] 4. Networking config (subnets, security groups)
- [x] 5. Ollama setup and the modified agent code calling it
  - [x] Ollama + `llama3.2:3b` installed and verified
  - [x] Modified agent code calling Ollama
- [x] 6. On-prem run output for the same test input
- [x] 7. Full deployment, networking and access-control doc
- [x] 8. Comparison and recommendation
