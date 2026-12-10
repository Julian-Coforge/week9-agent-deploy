"""Eval results: the CSV (one line per run) and the Markdown summary (one per backend).

The results files are committed and go into the PDF, so they hold field names and numbers,
never the applicant's name, date of birth or national ID (WEE-14).
"""

import csv
import io
from dataclasses import replace
from typing import Any

import pytest

from underwriting.evaluation.harness import ResultRow
from underwriting.evaluation.report import (
    CSV_COLUMNS,
    merge_results,
    percentile,
    read_results_csv,
    results_csv,
    results_markdown,
    summarise,
)

BASE_ROW = ResultRow(
    backend="ollama",
    model="llama3.2:3b",
    application_id="APP-003",
    repeat=1,
    input_sha256="c78972ce",
    outcome="ok",
    attempts=1,
    latency_ms=1000.0,
    input_tokens=426,
    output_tokens=118,
    cost_usd=0.0,
    correct=7,
    total=8,
    wrong_fields=("date_of_birth",),
    error="",
)


def _row(**changes: Any) -> ResultRow:
    return replace(BASE_ROW, **changes)


OLLAMA_ROWS = [
    _row(repeat=1, latency_ms=1000.0),
    _row(repeat=2, latency_ms=3000.0, attempts=2),
    _row(repeat=3, latency_ms=2000.0, correct=8, wrong_fields=()),
]
BEDROCK_ROWS = [
    _row(backend="bedrock", model="us.openai.gpt-6.2-sol", cost_usd=0.002559, wrong_fields=()),
]
OPENAI_ROWS = [
    _row(backend="openai", model="gpt-6.2-sol", cost_usd=0.0025, correct=8, wrong_fields=()),
]


def _csv_lines(rows: list[ResultRow]) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(results_csv(rows))))


# ---------- percentile (nearest rank) ----------
@pytest.mark.parametrize(
    ("values", "pct", "expected"),
    [
        ([3.0, 1.0, 2.0], 50, 2.0),
        ([3.0, 1.0, 2.0], 95, 3.0),
        ([5.0], 95, 5.0),
        ([float(n) for n in range(1, 21)], 95, 19.0),
    ],
    ids=["p50_of_three", "p95_of_three_is_max", "single_value", "p95_of_twenty"],
)
def test_percentile_returns_nearest_rank_value(
    values: list[float], pct: int, expected: float
) -> None:
    assert percentile(values, pct) == expected


def test_percentile_of_no_values_raises_value_error() -> None:
    with pytest.raises(ValueError, match="no values"):
        percentile([], 50)


# ---------- ResultRow ----------
def test_result_row_accuracy_is_correct_over_total() -> None:
    assert _row(correct=7, total=8).accuracy == 0.875


def test_result_row_retries_are_attempts_after_the_first() -> None:
    assert _row(attempts=3).retries == 2


# ---------- CSV ----------
def test_results_csv_header_lists_the_columns() -> None:
    header = results_csv([_row()]).splitlines()[0]

    assert header == ",".join(CSV_COLUMNS)


def test_results_csv_writes_one_line_per_run() -> None:
    assert len(_csv_lines(OLLAMA_ROWS + OPENAI_ROWS)) == 4


def test_results_csv_row_contains_input_sha256() -> None:
    assert _csv_lines([_row()])[0]["input_sha256"] == "c78972ce"


def test_results_csv_joins_wrong_field_names_with_semicolons() -> None:
    row = _row(wrong_fields=("date_of_birth", "declared_prior_claims[1]"))

    assert _csv_lines([row])[0]["wrong_fields"] == "date_of_birth;declared_prior_claims[1]"


def test_results_csv_writes_the_error_type() -> None:
    row = _row(outcome="escalated", error="ProviderUnavailableError")

    assert _csv_lines([row])[0]["error"] == "ProviderUnavailableError"


def test_results_csv_writes_accuracy_to_three_places() -> None:
    assert _csv_lines([_row(correct=7, total=8)])[0]["accuracy"] == "0.875"


@pytest.mark.parametrize(
    "personal_value",
    ["Marcus Okafor", "1979-03-02", "555-12-3456", "3456", "60614"],
    ids=["full_name", "date_of_birth", "national_id", "national_id_last_four", "postcode"],
)
def test_results_csv_holds_no_personal_values(personal_value: str) -> None:
    assert personal_value not in results_csv(OLLAMA_ROWS + OPENAI_ROWS)


# ---------- summary ----------
def test_summarise_gives_one_summary_per_backend_and_model_in_run_order() -> None:
    summaries = summarise(OLLAMA_ROWS + OPENAI_ROWS)

    assert [(s.backend, s.model) for s in summaries] == [
        ("ollama", "llama3.2:3b"),
        ("openai", "gpt-6.2-sol"),
    ]


def test_summarise_mean_accuracy_averages_every_run() -> None:
    # (7/8 + 7/8 + 8/8) / 3
    assert summarise(OLLAMA_ROWS)[0].mean_accuracy == pytest.approx(2.75 / 3)


def test_summarise_counts_retries_across_runs() -> None:
    assert summarise(OLLAMA_ROWS)[0].retries == 1


def test_summarise_counts_escalated_runs() -> None:
    rows = [*OLLAMA_ROWS, _row(outcome="escalated", attempts=3)]

    assert summarise(rows)[0].escalated == 1


def test_summarise_latency_percentiles() -> None:
    summary = summarise(OLLAMA_ROWS)[0]

    assert (summary.p50_latency_ms, summary.p95_latency_ms) == (2000.0, 3000.0)


def test_summarise_mean_cost_per_run() -> None:
    rows = [*OPENAI_ROWS, _row(backend="openai", model="gpt-6.2-sol", cost_usd=0.0035)]

    assert summarise(rows)[0].mean_cost_usd == pytest.approx(0.003)


def test_results_markdown_has_header_separator_and_one_line_per_summary() -> None:
    table = results_markdown(summarise(OLLAMA_ROWS + OPENAI_ROWS))

    assert len(table.strip().splitlines()) == 4


def test_results_markdown_shows_backend_accuracy_latency_and_cost() -> None:
    table = results_markdown(summarise(OPENAI_ROWS))

    assert table.strip().splitlines()[-1] == (
        "| openai | gpt-6.2-sol | 1 | 0 | 1.000 | 0 | 1000 | 1000 | $0.002500 |"
    )


# ---------- reading a results file back (to merge another machine's leg, WEE-14) ----------
def test_read_results_csv_returns_the_rows_that_were_written() -> None:
    rows = [*OLLAMA_ROWS, _row(outcome="escalated", attempts=3, error="TransientError")]

    assert read_results_csv(results_csv(rows)) == rows


def test_read_results_csv_with_other_columns_raises_value_error() -> None:
    with pytest.raises(ValueError, match="not an eval results file"):
        read_results_csv("backend,model\nollama,llama3.2:3b\n")


# ---------- merging legs run on different machines ----------
def test_merge_results_keeps_every_row_of_every_leg_in_order() -> None:
    merged = merge_results([OLLAMA_ROWS, BEDROCK_ROWS])

    assert [row.backend for row in merged] == ["ollama", "ollama", "ollama", "bedrock"]


def test_merge_results_with_another_input_for_the_same_application_raises_value_error() -> None:
    other_input = [_row(backend="bedrock", input_sha256="different")]

    with pytest.raises(ValueError, match="APP-003 has more than one input_sha256"):
        merge_results([OLLAMA_ROWS, other_input])


def test_merge_results_with_the_same_backend_in_two_legs_raises_value_error() -> None:
    with pytest.raises(ValueError, match=r"ollama llama3\.2:3b appears in more than one"):
        merge_results([OLLAMA_ROWS, OLLAMA_ROWS])
