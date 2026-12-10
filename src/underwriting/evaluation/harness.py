"""Runs the intake agent over every case, repeat and backend, with a cost guard (WEE-14).

The harness calls ``intake_agent`` in-process. Since M2 (WEE-7) ``uw run`` prints personal
fields as ``[REDACTED]``, so parsing its stdout could not score them. Each run goes through
the pipeline's own retry policy, so the results show how often a backend needed a retry.

Nothing here touches the network, the clock or the filesystem: the model client, clock and
sleeper are injected, and ``report`` turns the rows into text for the CLI to write.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from underwriting.agents.intake import AGENT, intake_agent
from underwriting.domain.models import ApplicantProfile, RawApplication
from underwriting.evaluation.scorer import score_profile
from underwriting.observability.pricing import call_cost_usd
from underwriting.observability.usage import UsageRecorder
from underwriting.pipeline.retry import RetryPolicy, StepEscalatedError, call_with_retry
from underwriting.ports import Clock, LLMClient, Sleeper

OUTCOME_OK = "ok"
OUTCOME_ESCALATED = "escalated"
DEFAULT_MAX_COST_USD = 1.0


class CostLimitError(ValueError):
    """The projected cost of an eval is over its limit, so it did not start."""


@dataclass(frozen=True, slots=True)
class EvalCase:
    """One application, its answer key, and the SHA-256 of the input file."""

    application: RawApplication
    expected: Mapping[str, object]
    input_sha256: str


@dataclass(frozen=True, slots=True)
class BackendPlan:
    """A backend to evaluate, with the token counts its cost is projected from."""

    backend: str
    model: str
    estimated_input_tokens: int
    estimated_output_tokens: int


@dataclass(frozen=True, slots=True)
class EvalSettings:
    repeats: int = 3
    max_cost_usd: float = DEFAULT_MAX_COST_USD
    retry: RetryPolicy = field(default_factory=RetryPolicy)


@dataclass(frozen=True, slots=True)
class ResultRow:
    """One run. Holds field names and numbers only, never a profile value (no PII).

    ``error`` is the type of the error that ended a failed run, such as
    ``ProviderUnavailableError``, and empty for a run that succeeded. Only the type: an
    error message can quote the application or the model's output.
    """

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
    error: str

    @property
    def accuracy(self) -> float:
        return self.correct / self.total

    @property
    def retries(self) -> int:
        return self.attempts - 1


def projected_cost_usd(
    plans: Sequence[BackendPlan], cases: Sequence[EvalCase], settings: EvalSettings
) -> float:
    """The worst case: every run of every case uses every retry attempt."""
    calls_per_backend = len(cases) * settings.repeats * settings.retry.max_attempts
    return sum(
        call_cost_usd(plan.model, plan.estimated_input_tokens, plan.estimated_output_tokens)
        * calls_per_backend
        for plan in plans
    )


def run_eval(
    plans: Sequence[BackendPlan],
    cases: Sequence[EvalCase],
    settings: EvalSettings,
    llm_for: Callable[[BackendPlan], LLMClient],
    clock: Clock,
    sleeper: Sleeper,
) -> list[ResultRow]:
    """One row per backend, case and repeat. Raises ``CostLimitError`` before any call."""
    projected = projected_cost_usd(plans, cases, settings)
    if projected > settings.max_cost_usd:
        raise CostLimitError(
            f"projected cost ${projected:.4f} is over the ${settings.max_cost_usd:.2f} limit"
        )
    rows: list[ResultRow] = []
    for plan in plans:
        llm = llm_for(plan)
        rows += [
            _run_once(plan, llm, case, repeat, settings.retry, clock, sleeper)
            for case in cases
            for repeat in range(1, settings.repeats + 1)
        ]
    return rows


def _run_once(
    plan: BackendPlan,
    llm: LLMClient,
    case: EvalCase,
    repeat: int,
    policy: RetryPolicy,
    clock: Clock,
    sleeper: Sleeper,
) -> ResultRow:
    """Run intake once with retries, and score the result. Latency includes any backoff."""
    recorder = UsageRecorder(llm)

    def attempt(_attempt: int, _retry_follows: bool) -> ApplicantProfile:
        return intake_agent(case.application, recorder)

    started_ms = clock.monotonic_ms()
    try:
        actual: Mapping[str, object] = call_with_retry(attempt, AGENT, policy, sleeper).model_dump(
            mode="json"
        )
        outcome, error = OUTCOME_OK, ""
    except StepEscalatedError as escalated:
        actual, outcome = {}, OUTCOME_ESCALATED
        # The error that ended the last attempt; call_with_retry chains it as the cause.
        error = type(escalated.__cause__).__name__
    latency_ms = clock.monotonic_ms() - started_ms

    score = score_profile(case.expected, actual)
    responses = recorder.responses
    return ResultRow(
        backend=plan.backend,
        model=responses[-1].model if responses else plan.model,
        application_id=case.application.application_id,
        repeat=repeat,
        input_sha256=case.input_sha256,
        outcome=outcome,
        # intake makes exactly one model request per attempt, failed ones included.
        attempts=len(recorder.requests),
        latency_ms=latency_ms,
        input_tokens=sum(response.input_tokens for response in responses),
        output_tokens=sum(response.output_tokens for response in responses),
        cost_usd=sum(
            call_cost_usd(response.model, response.input_tokens, response.output_tokens)
            for response in responses
        ),
        correct=score.correct,
        total=score.total,
        wrong_fields=score.wrong_fields,
        error=error,
    )
