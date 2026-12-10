"""``uw eval``: loads the cases and plans from the repo, runs the harness, writes results.

Scripted models only: no network, no key, no real clock. Each test builds its own copy of
the repo layout under ``tmp_path``, except the one that reads the real committed files.
"""

import io
import json
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

import pytest

from tests.fakes import FakeClock, ScriptedLLM
from tests.unit.data.test_frozen_inputs import REPO_ROOT, TEST_INPUT_SHA256
from underwriting.cli import (
    EVAL_BACKENDS,
    EXIT_OK,
    EXIT_PERMANENT_FAILURE,
    load_backend_plan,
    load_eval_cases,
    main,
    run_eval_command,
)
from underwriting.evaluation.harness import BackendPlan, EvalSettings
from underwriting.ports import LLMClient

APP_003 = "app_003_borderline.json"
# What intake returns for APP-003 when every field is right.
APP_003_EXTRACTION = json.dumps(
    {
        "full_name": "Marcus Okafor",
        "date_of_birth": "1979-03-02",
        "national_id": "555-12-3456",
        "coverage_type": "home",
        "sum_insured_usd": 310000,
        "property_postcode": "60614",
        "declared_prior_claims": [
            {"year": 2022, "amount_usd": 18500, "description": "Kitchen fire."}
        ],
        "missing_fields": [],
    }
)
ONE_RUN = EvalSettings(repeats=1)


class _NoSleep:
    def sleep(self, seconds: float) -> None:
        pass


def _repo_copy(tmp_path: Path) -> Path:
    """The repo files ``uw eval`` reads, with APP-003 as the only application."""
    for folder in ("data/applications", "eval/expected", "eval/baseline"):
        (tmp_path / folder).mkdir(parents=True)
    shutil.copy(REPO_ROOT / "data" / "applications" / APP_003, tmp_path / "data/applications")
    shutil.copy(REPO_ROOT / "eval" / "expected" / APP_003, tmp_path / "eval/expected")
    for baseline in ("app_003_openai.json", "app_003_ollama.json"):
        shutil.copy(REPO_ROOT / "eval" / "baseline" / baseline, tmp_path / "eval/baseline")
    return tmp_path


def _scripted(_backend: str) -> LLMClient:
    return ScriptedLLM([APP_003_EXTRACTION] * 3, model="gpt-6.2-sol")


def _run_command(root: Path, settings: EvalSettings = ONE_RUN, out: TextIO | None = None) -> int:
    return run_eval_command(
        ["openai"], settings, _scripted, root, out or io.StringIO(), FakeClock(), _NoSleep()
    )


# ---------- loading cases and plans ----------
def test_load_eval_cases_from_repo_returns_the_three_sample_applications() -> None:
    cases = load_eval_cases(REPO_ROOT / "data" / "applications", REPO_ROOT / "eval" / "expected")

    assert [case.application.application_id for case in cases] == ["APP-001", "APP-002", "APP-003"]


def test_load_eval_cases_pairs_each_application_with_its_expected_profile() -> None:
    cases = load_eval_cases(REPO_ROOT / "data" / "applications", REPO_ROOT / "eval" / "expected")

    assert [case.expected["application_id"] for case in cases] == ["APP-001", "APP-002", "APP-003"]


def test_load_eval_cases_records_each_input_sha256() -> None:
    cases = load_eval_cases(REPO_ROOT / "data" / "applications", REPO_ROOT / "eval" / "expected")

    assert cases[2].input_sha256 == TEST_INPUT_SHA256


def test_load_eval_cases_without_expected_profile_raises_file_not_found(tmp_path: Path) -> None:
    root = _repo_copy(tmp_path)
    (root / "eval/expected" / APP_003).unlink()

    with pytest.raises(FileNotFoundError):
        load_eval_cases(root / "data/applications", root / "eval/expected")


def test_load_backend_plan_reads_model_and_tokens_from_the_baseline() -> None:
    plan = load_backend_plan("openai", REPO_ROOT / "eval" / "baseline")

    assert plan == BackendPlan(
        backend="openai",
        model="gpt-6.2-sol",
        estimated_input_tokens=548,
        estimated_output_tokens=136,
    )


def test_eval_backends_leave_bedrock_out_until_its_results_land() -> None:
    assert EVAL_BACKENDS == ("ollama", "openai")


# ---------- run_eval_command ----------
def test_run_eval_command_returns_exit_ok(tmp_path: Path) -> None:
    assert _run_command(_repo_copy(tmp_path)) == EXIT_OK


def test_run_eval_command_writes_one_csv_line_per_run(tmp_path: Path) -> None:
    root = _repo_copy(tmp_path)

    _run_command(root, EvalSettings(repeats=3))

    assert len((root / "eval/results.csv").read_text().splitlines()) == 1 + 3


def test_run_eval_command_writes_the_markdown_table(tmp_path: Path) -> None:
    root = _repo_copy(tmp_path)

    _run_command(root)

    assert "| openai | gpt-6.2-sol | 1 | 0 | 1.000 |" in (root / "eval/results.md").read_text()


def test_run_eval_command_prints_the_markdown_table(tmp_path: Path) -> None:
    root, out = _repo_copy(tmp_path), io.StringIO()

    _run_command(root, out=out)

    assert (root / "eval/results.md").read_text() in out.getvalue()


@pytest.mark.parametrize(
    "personal_value",
    ["Marcus Okafor", "1979-03-02", "555-12-3456", "60614"],
    ids=["full_name", "date_of_birth", "national_id", "postcode"],
)
def test_run_eval_command_prints_no_personal_values(tmp_path: Path, personal_value: str) -> None:
    out = io.StringIO()

    _run_command(_repo_copy(tmp_path), out=out)

    assert personal_value not in out.getvalue()


def test_run_eval_command_over_cost_limit_exits_permanent_failure(tmp_path: Path) -> None:
    settings = EvalSettings(repeats=3, max_cost_usd=0.0001)

    assert _run_command(_repo_copy(tmp_path), settings) == EXIT_PERMANENT_FAILURE


def test_run_eval_command_over_cost_limit_writes_no_results(tmp_path: Path) -> None:
    root = _repo_copy(tmp_path)

    _run_command(root, EvalSettings(repeats=3, max_cost_usd=0.0001))

    assert not (root / "eval/results.csv").exists()


def test_run_eval_command_over_cost_limit_says_why(tmp_path: Path) -> None:
    out = io.StringIO()

    _run_command(_repo_copy(tmp_path), EvalSettings(repeats=3, max_cost_usd=0.0001), out)

    assert "eval refused: projected cost" in out.getvalue()


# ---------- main: argument parsing ----------
class _RecordingEval:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], EvalSettings]] = []

    def __call__(self, backends: Sequence[str], settings: EvalSettings, out: TextIO) -> int:
        self.calls.append((list(backends), settings))
        return EXIT_OK


def _main_eval(argv: list[str]) -> tuple[list[str], EvalSettings]:
    recording = _RecordingEval()
    main(argv, out=io.StringIO(), eval_command=recording)
    return recording.calls[0]


def test_main_eval_with_no_backend_runs_every_eval_backend() -> None:
    assert _main_eval(["eval"])[0] == ["ollama", "openai"]


def test_main_eval_with_backend_flags_runs_only_those() -> None:
    assert _main_eval(["eval", "--backend", "ollama"])[0] == ["ollama"]


def test_main_eval_defaults_to_three_repeats_and_one_dollar() -> None:
    settings = _main_eval(["eval"])[1]

    assert (settings.repeats, settings.max_cost_usd) == (3, 1.0)


def test_main_eval_passes_repeats_and_cost_limit() -> None:
    settings = _main_eval(["eval", "--repeats", "2", "--max-cost-usd", "0.25"])[1]

    assert (settings.repeats, settings.max_cost_usd) == (2, 0.25)


def test_main_eval_returns_the_command_exit_code() -> None:
    assert main(["eval"], out=io.StringIO(), eval_command=_RecordingEval()) == EXIT_OK


@pytest.mark.parametrize(
    "argv",
    [
        ["eval", "--backend", "bedrock"],
        ["eval", "--repeats", "0"],
        ["eval", "--repeats", "two"],
        ["eval", "--max-cost-usd", "0"],
        ["eval", "--max-cost-usd", "free"],
    ],
    ids=["bedrock_not_yet", "zero_repeats", "word_repeats", "zero_cost_limit", "word_cost_limit"],
)
def test_main_eval_rejects_bad_arguments(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(argv, out=io.StringIO(), eval_command=_RecordingEval())


# ---------- uw eval-merge: one table from legs run on different machines ----------
def _write_leg(path: Path, backend: str, model: str) -> Path:
    """A one-run results file for APP-003 on ``backend``, in the harness's own format."""
    header = "backend,model,application_id,repeat,input_sha256,outcome,attempts,latency_ms,"
    header += "input_tokens,output_tokens,cost_usd,correct,total,accuracy,wrong_fields,error"
    line = f"{backend},{model},APP-003,1,{TEST_INPUT_SHA256},ok,1,1331,548,123,0.002559,8,8,1.000,,"
    path.write_text(f"{header}\n{line}\n")
    return path


def _merge(tmp_path: Path, *legs: Path) -> tuple[int, str, Path]:
    out, table = io.StringIO(), tmp_path / "results.md"
    code = main(["eval-merge", *map(str, legs), "--out", str(table)], out=out)
    return code, out.getvalue(), table


def test_eval_merge_with_external_results_file_includes_bedrock_rows(tmp_path: Path) -> None:
    own = _write_leg(tmp_path / "results.csv", "openai", "gpt-6.2-sol")
    bedrock = _write_leg(tmp_path / "results_bedrock.csv", "bedrock", "us.openai.gpt-6.2-sol")

    _, _, table = _merge(tmp_path, own, bedrock)

    assert "| bedrock | us.openai.gpt-6.2-sol | 1 | 0 | 1.000 |" in table.read_text()


def test_eval_merge_keeps_the_own_rows_too(tmp_path: Path) -> None:
    own = _write_leg(tmp_path / "results.csv", "openai", "gpt-6.2-sol")
    bedrock = _write_leg(tmp_path / "results_bedrock.csv", "bedrock", "us.openai.gpt-6.2-sol")

    _, _, table = _merge(tmp_path, own, bedrock)

    assert "| openai | gpt-6.2-sol | 1 | 0 | 1.000 |" in table.read_text()


def test_eval_merge_prints_the_table_it_wrote(tmp_path: Path) -> None:
    leg = _write_leg(tmp_path / "results.csv", "openai", "gpt-6.2-sol")

    code, printed, table = _merge(tmp_path, leg)

    assert (code, table.read_text() in printed) == (EXIT_OK, True)


def test_eval_merge_of_the_committed_legs_covers_all_three_backends(tmp_path: Path) -> None:
    legs = [REPO_ROOT / "eval" / "results.csv", REPO_ROOT / "eval" / "results_bedrock.csv"]

    _, _, table = _merge(tmp_path, *legs)

    assert [line.split(" | ")[0] for line in table.read_text().splitlines()[2:]] == [
        "| ollama",
        "| openai",
        "| bedrock",
    ]


def test_eval_merge_of_legs_with_different_inputs_exits_permanent_failure(tmp_path: Path) -> None:
    own = _write_leg(tmp_path / "results.csv", "openai", "gpt-6.2-sol")
    other = tmp_path / "other.csv"
    other.write_text(
        _write_leg(tmp_path / "b.csv", "bedrock", "m").read_text().replace(TEST_INPUT_SHA256, "x")
    )

    code, printed, table = _merge(tmp_path, own, other)

    assert (code, "merge refused: APP-003" in printed, table.exists()) == (
        EXIT_PERMANENT_FAILURE,
        True,
        False,
    )


def test_main_eval_merge_without_files_is_rejected() -> None:
    with pytest.raises(SystemExit):
        main(["eval-merge"], out=io.StringIO())
