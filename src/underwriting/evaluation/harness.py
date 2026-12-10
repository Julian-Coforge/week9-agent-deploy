"""Runs the intake agent over every case, repeat and backend, with a cost guard (WEE-14)."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from underwriting.domain.models import RawApplication
from underwriting.pipeline.retry import RetryPolicy
from underwriting.ports import Clock, LLMClient, Sleeper


class CostLimitError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class EvalCase:
    application: RawApplication
    expected: Mapping[str, object]
    input_sha256: str


@dataclass(frozen=True, slots=True)
class BackendPlan:
    backend: str
    model: str
    estimated_input_tokens: int
    estimated_output_tokens: int


@dataclass(frozen=True, slots=True)
class EvalSettings:
    repeats: int = 3
    max_cost_usd: float = 0.0
    retry: RetryPolicy = field(default_factory=RetryPolicy)


@dataclass(frozen=True, slots=True)
class ResultRow:
    backend: str
    model: str
    application_id: str
    repeat: int
    input_sha256: str
    outcome: str
    attempts: int
    latency_ms: float
    input_tokens: int
    output_tokens: int
    cost_usd: float
    correct: int
    total: int
    wrong_fields: tuple[str, ...]

    @property
    def accuracy(self) -> float:
        raise NotImplementedError

    @property
    def retries(self) -> int:
        raise NotImplementedError


def projected_cost_usd(
    plans: Sequence[BackendPlan], cases: Sequence[EvalCase], settings: EvalSettings
) -> float:
    raise NotImplementedError


def run_eval(
    plans: Sequence[BackendPlan],
    cases: Sequence[EvalCase],
    settings: EvalSettings,
    llm_for: Callable[[BackendPlan], LLMClient],
    clock: Clock,
    sleeper: Sleeper,
) -> list[ResultRow]:
    raise NotImplementedError
