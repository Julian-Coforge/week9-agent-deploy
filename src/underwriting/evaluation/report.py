"""Eval results as a CSV (one line per run) and a Markdown table (one line per backend).

Both are text: the CLI writes them to ``eval/results.csv`` and ``eval/results.md``. They
carry field names and numbers only, because ``ResultRow`` holds no profile values.
"""

import csv
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass

from underwriting.evaluation.harness import OUTCOME_ESCALATED, ResultRow

CSV_COLUMNS = (
    "backend",
    "model",
    "application_id",
    "repeat",
    "input_sha256",
    "outcome",
    "attempts",
    "latency_ms",
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "correct",
    "total",
    "accuracy",
    "wrong_fields",
    "error",
)
MARKDOWN_HEADER = (
    "| Backend | Model | Runs | Escalated | Mean accuracy | Retries "
    "| p50 latency (ms) | p95 latency (ms) | Mean cost per run |\n"
    "|---|---|---|---|---|---|---|---|---|\n"
)


@dataclass(frozen=True, slots=True)
class BackendSummary:
    backend: str
    model: str
    runs: int
    escalated: int
    mean_accuracy: float
    retries: int
    p50_latency_ms: float
    p95_latency_ms: float
    mean_cost_usd: float


def percentile(values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile: always one of the measured values, never an interpolation."""
    if not values:
        raise ValueError("percentile of no values")
    ordered = sorted(values)
    rank = math.ceil(pct / 100 * len(ordered))
    return ordered[max(rank, 1) - 1]


def results_csv(rows: Sequence[ResultRow]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    writer.writerows(
        [
            row.backend,
            row.model,
            row.application_id,
            row.repeat,
            row.input_sha256,
            row.outcome,
            row.attempts,
            f"{row.latency_ms:.0f}",
            row.input_tokens,
            row.output_tokens,
            f"{row.cost_usd:.6f}",
            row.correct,
            row.total,
            f"{row.accuracy:.3f}",
            ";".join(row.wrong_fields),
            row.error,
        ]
        for row in rows
    )
    return buffer.getvalue()


def read_results_csv(text: str) -> list[ResultRow]:
    """Rows from a file ``results_csv`` wrote, on this machine or another (WEE-14).

    The Bedrock leg runs on Niraj's machine and arrives as its own file. Accuracy is not read
    back: it is derived from ``correct`` and ``total``.
    """
    reader = csv.DictReader(io.StringIO(text))
    if tuple(reader.fieldnames or ()) != CSV_COLUMNS:
        raise ValueError("not an eval results file: the columns differ from CSV_COLUMNS")
    return [
        ResultRow(
            backend=line["backend"],
            model=line["model"],
            application_id=line["application_id"],
            repeat=int(line["repeat"]),
            input_sha256=line["input_sha256"],
            outcome=line["outcome"],
            attempts=int(line["attempts"]),
            latency_ms=float(line["latency_ms"]),
            input_tokens=int(line["input_tokens"]),
            output_tokens=int(line["output_tokens"]),
            cost_usd=float(line["cost_usd"]),
            correct=int(line["correct"]),
            total=int(line["total"]),
            wrong_fields=tuple(field for field in line["wrong_fields"].split(";") if field),
            error=line["error"],
        )
        for line in reader
    ]


def merge_results(legs: Sequence[Sequence[ResultRow]]) -> list[ResultRow]:
    """One list from eval legs run separately, in the order given.

    Refuses legs that ran different input files for the same application, so the merged
    table compares backends on byte-identical input. Refuses a backend and model that appear
    in two legs, which would count its runs twice.
    """
    rows = [row for leg in legs for row in leg]
    inputs: dict[str, set[str]] = {}
    for row in rows:
        inputs.setdefault(row.application_id, set()).add(row.input_sha256)
    for application_id, hashes in inputs.items():
        if len(hashes) > 1:
            raise ValueError(f"{application_id} has more than one input_sha256 across the legs")
    seen: set[tuple[str, str]] = set()
    for leg in legs:
        keys = {(row.backend, row.model) for row in leg}
        repeated = sorted(keys & seen)
        if repeated:
            backend, model = repeated[0]
            raise ValueError(f"{backend} {model} appears in more than one leg")
        seen |= keys
    return rows


def summarise(rows: Sequence[ResultRow]) -> list[BackendSummary]:
    """One summary per backend and model, in the order they first ran."""
    groups: dict[tuple[str, str], list[ResultRow]] = {}
    for row in rows:
        groups.setdefault((row.backend, row.model), []).append(row)
    return [_summary(backend, model, group) for (backend, model), group in groups.items()]


def _summary(backend: str, model: str, rows: Sequence[ResultRow]) -> BackendSummary:
    latencies = [row.latency_ms for row in rows]
    return BackendSummary(
        backend=backend,
        model=model,
        runs=len(rows),
        escalated=sum(row.outcome == OUTCOME_ESCALATED for row in rows),
        mean_accuracy=sum(row.accuracy for row in rows) / len(rows),
        retries=sum(row.retries for row in rows),
        p50_latency_ms=percentile(latencies, 50),
        p95_latency_ms=percentile(latencies, 95),
        mean_cost_usd=sum(row.cost_usd for row in rows) / len(rows),
    )


def results_markdown(summaries: Sequence[BackendSummary]) -> str:
    lines = [
        f"| {s.backend} | {s.model} | {s.runs} | {s.escalated} | {s.mean_accuracy:.3f} "
        f"| {s.retries} | {s.p50_latency_ms:.0f} | {s.p95_latency_ms:.0f} "
        f"| ${s.mean_cost_usd:.6f} |"
        for s in summaries
    ]
    return MARKDOWN_HEADER + "\n".join(lines) + "\n"
