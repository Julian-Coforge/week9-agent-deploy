#!/usr/bin/env bash
# Start one intake task on Fargate from `terraform output -json run_task`, so the command that
# runs names exactly what Terraform created (PLAN.md §1).
#
# Usage: scripts/aws_run_task.sh <variant> <profile> [input-file]
#   variant     a key of run_task.variants, such as openai
#   profile     the AWS CLI profile. There is no default. It starts a paid task, so only the
#               owner runs it, under cohort2-admin, on an explicit go-ahead.
#   input-file  a path inside the image, such as data/applications/app_001_low_risk.json.
#               Without it the task runs the command in its task definition.
#
# Prints the command to stderr, then runs it. Stops before calling aws when an argument is
# missing, the variant is unknown, or the variant is not deployed.
set -euo pipefail

if (($# < 1 || $# > 3)); then
  echo "usage: scripts/aws_run_task.sh <variant> <profile> [input-file]" >&2
  exit 2
fi

variant="$1"
profile="${2:-}"
input_file="${3:-}"

if [[ -z "$profile" ]]; then
  echo "error: pass the AWS profile as the second argument (the owner runs this under cohort2-admin). There is no default." >&2
  exit 2
fi

terraform_dir="$(cd "$(dirname "$0")/../infra/terraform" && pwd -P)"
run_task="$(terraform -chdir="$terraform_dir" output -json run_task)"

if ! jq -e --arg variant "$variant" '.variants | has($variant)' <<<"$run_task" >/dev/null; then
  known="$(jq -r '.variants | keys | join(", ")' <<<"$run_task")"
  echo "error: unknown variant '$variant'. run_task.variants has: $known" >&2
  exit 2
fi

placement="$(jq -c --arg variant "$variant" '.variants[$variant]' <<<"$run_task")"
if [[ "$placement" == null ]]; then
  echo "error: variant '$variant' is not deployed: run_task.variants.$variant is null." >&2
  echo "The owner applies with -var image_digest=sha256:<digest> and the variant's network path on, then runs this again (README.md, Release to AWS)." >&2
  exit 2
fi

field() { jq -r "$1" <<<"$run_task"; }
network="$(jq -c '{awsvpcConfiguration: {subnets: [.subnet_id], securityGroups: [.security_group_id], assignPublicIp: "DISABLED"}}' <<<"$placement")"

command=(
  aws ecs run-task
  --profile "$profile"
  --region "$(field .region)"
  --cluster "$(field .cluster)"
  --task-definition "$(jq -r .task_definition_arn <<<"$placement")"
  --launch-type FARGATE
  --network-configuration "$network"
)
if [[ -n "$input_file" ]]; then
  overrides="$(jq -cn --arg name "$(field .container_name)" --arg file "$input_file" \
    '{containerOverrides: [{name: $name, command: ["run", $file]}]}')"
  command+=(--overrides "$overrides")
fi

# Shell-quoted so it can be pasted back, with the JSON arguments in single quotes, not escaped.
print_command() {
  local arg plain='^[A-Za-z0-9_./:=@+-]+$'
  for arg in "$@"; do
    if [[ "$arg" =~ $plain ]]; then
      printf '%s ' "$arg"
    elif [[ "$arg" != *"'"* ]]; then
      printf "'%s' " "$arg"
    else
      printf '%q ' "$arg"
    fi
  done
  printf '\n'
}

print_command "${command[@]}" >&2
exec "${command[@]}"
