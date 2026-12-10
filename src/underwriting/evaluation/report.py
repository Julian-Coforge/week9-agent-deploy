"""Eval results as a CSV (one line per run) and a Markdown table (one line per backend)."""

from collections.abc import Sequence
from dataclasses import dataclass

from underwriting.evaluation.harness import ResultRow

CSV_COLUMNS: tuple[str, ...] = ()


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
    raise NotImplementedError


def results_csv(rows: Sequence[ResultRow]) -> str:
    raise NotImplementedError


def summarise(rows: Sequence[ResultRow]) -> list[BackendSummary]:
    raise NotImplementedError


def results_markdown(summaries: Sequence[BackendSummary]) -> str:
    raise NotImplementedError
