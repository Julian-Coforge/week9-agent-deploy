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
| Task, bedrock variant | none yet | | `bedrock:InvokeModel` on the listed model ARNs arrives with the Bedrock variant (M6), with its own row |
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

_TODO M8._

## C. Architecture changes between AWS and on-prem

### AWS side (Niraj)

_TODO M8._

### On-prem side (Julian)

_TODO M8._

## D. Air-gap considerations and why clients need on-prem (Julian)

_TODO M8._

## E. Comparison and recommendation

### Comparison: cost, complexity, quality (Julian drafts from the eval)

_TODO M7/M8._

### Recommendation per client type (Julian and Niraj)

_TODO M8._
