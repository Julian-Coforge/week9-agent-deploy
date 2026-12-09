"""Behaviour of scripts/aws_run_task.sh, run against stub `terraform` and `aws` commands.

Every run gets a fresh stub directory and PATH is exactly that directory plus /usr/bin:/bin. The
stub terraform prints a fixture run_task output; the stub aws records its arguments and exits 0.
The real binaries live outside that PATH, so no test can reach AWS or read real Terraform state.
"""

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any, NamedTuple

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts/aws_run_task.sh"
TERRAFORM_DIR = REPO_ROOT / "infra/terraform"
HERMETIC_SYSTEM_PATH = "/usr/bin:/bin"
PROFILE = "stub-profile"
# Shaped like `terraform output -json run_task`: one variant deployed, one not.
RUN_TASK: dict[str, Any] = {
    "region": "us-east-1",
    "cluster": "stub-cluster",
    "container_name": "intake",
    "variants": {
        "openai": {
            "task_definition_arn": "stub-task-definition:3",
            "subnet_id": "subnet-stub",
            "security_group_id": "sg-stub",
        },
        "bedrock": None,
    },
}
EXPECTED_NETWORK = {
    "awsvpcConfiguration": {
        "subnets": ["subnet-stub"],
        "securityGroups": ["sg-stub"],
        "assignPublicIp": "DISABLED",
    }
}
INPUT_FILE = "data/applications/app_001_low_risk.json"
EXPECTED_OVERRIDES = {"containerOverrides": [{"name": "intake", "command": ["run", INPUT_FILE]}]}


class Run(NamedTuple):
    returncode: int
    stderr: str
    aws_argv: list[str] | None  # None when the script never called aws


def _write_stub(path: Path, body: str) -> None:
    path.write_text(f"#!/usr/bin/env bash\n{body}\n")
    path.chmod(0o755)


def _run(tmp_path: Path, *args: str, run_task: dict[str, Any] | None = RUN_TASK) -> Run:
    """Run the script; with run_task None, the stub terraform fails as before the first apply."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    record = tmp_path / "aws_argv"
    fixture = tmp_path / "run_task.json"
    fixture.write_text(json.dumps(run_task))
    expected_args = shlex.quote(f"-chdir={TERRAFORM_DIR} output -json run_task")
    output = f"cat {shlex.quote(str(fixture))}" if run_task is not None else "exit 1"
    _write_stub(
        stubs / "terraform",
        f'[[ "$*" == {expected_args} ]] || {{ echo "stub terraform: $*" >&2; exit 64; }}\n{output}',
    )
    _write_stub(stubs / "aws", f"printf '%s\\0' \"$@\" > {shlex.quote(str(record))}")

    result = subprocess.run(
        [str(SCRIPT), *args],
        env={"PATH": f"{stubs}:{HERMETIC_SYSTEM_PATH}"},
        capture_output=True,
        text=True,
        check=False,
    )
    argv = record.read_text().split("\0")[:-1] if record.exists() else None
    return Run(result.returncode, result.stderr, argv)


def _option(argv: list[str] | None, flag: str) -> str:
    assert argv is not None, "aws was never called"
    return argv[argv.index(flag) + 1]


# ---------- a deployed variant ----------
def test_aws_run_task_with_deployed_variant_starts_its_task_definition_on_fargate(
    tmp_path: Path,
) -> None:
    argv = _run(tmp_path, "openai", PROFILE).aws_argv

    assert argv is not None
    assert argv[:2] == ["ecs", "run-task"]
    assert _option(argv, "--task-definition") == "stub-task-definition:3"
    assert (_option(argv, "--cluster"), _option(argv, "--launch-type")) == (
        "stub-cluster",
        "FARGATE",
    )


def test_aws_run_task_with_deployed_variant_uses_the_given_profile_and_output_region(
    tmp_path: Path,
) -> None:
    argv = _run(tmp_path, "openai", PROFILE).aws_argv

    assert _option(argv, "--profile") == PROFILE
    assert _option(argv, "--region") == "us-east-1"


def test_aws_run_task_with_deployed_variant_runs_in_its_subnet_without_a_public_ip(
    tmp_path: Path,
) -> None:
    argv = _run(tmp_path, "openai", PROFILE).aws_argv

    assert json.loads(_option(argv, "--network-configuration")) == EXPECTED_NETWORK


def test_aws_run_task_with_input_file_runs_intake_on_that_file(tmp_path: Path) -> None:
    argv = _run(tmp_path, "openai", PROFILE, INPUT_FILE).aws_argv

    assert json.loads(_option(argv, "--overrides")) == EXPECTED_OVERRIDES


def test_aws_run_task_without_input_file_keeps_the_task_definition_command(
    tmp_path: Path,
) -> None:
    argv = _run(tmp_path, "openai", PROFILE).aws_argv

    assert argv is not None
    assert "--overrides" not in argv


def test_aws_run_task_prints_the_exact_command_before_running_it(tmp_path: Path) -> None:
    run = _run(tmp_path, "openai", PROFILE, INPUT_FILE)

    printed = shlex.split(run.stderr.splitlines()[-1])

    assert run.aws_argv is not None
    assert printed == ["aws", *run.aws_argv]


# ---------- refusals: nothing reaches aws ----------
@pytest.mark.parametrize(
    ("args", "run_task"),
    [
        ((), RUN_TASK),
        (("openai",), RUN_TASK),
        (("openai", ""), RUN_TASK),
        (("openai", PROFILE, INPUT_FILE, "extra"), RUN_TASK),
        (("mistral", PROFILE), RUN_TASK),
        (("bedrock", PROFILE), RUN_TASK),
        (("openai", PROFILE), None),
    ],
    ids=[
        "no_arguments",
        "no_profile",
        "empty_profile",
        "too_many_arguments",
        "unknown_variant",
        "undeployed_variant",
        "terraform_output_fails",
    ],
)
def test_aws_run_task_when_it_cannot_run_fails_without_calling_aws(
    tmp_path: Path, args: tuple[str, ...], run_task: dict[str, Any] | None
) -> None:
    run = _run(tmp_path, *args, run_task=run_task)

    assert run.returncode != 0
    assert run.aws_argv is None


@pytest.mark.parametrize(
    ("args", "fix"),
    [
        (("openai",), "profile"),
        (("mistral", PROFILE), "openai"),
        (("bedrock", PROFILE), "image_digest"),
    ],
    ids=["no_profile_asks_for_one", "unknown_variant_lists_known", "undeployed_names_apply"],
)
def test_aws_run_task_refusal_message_names_the_fix(
    tmp_path: Path, args: tuple[str, ...], fix: str
) -> None:
    assert fix in _run(tmp_path, *args).stderr
