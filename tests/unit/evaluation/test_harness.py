"""The eval harness: every case, every repeat, every backend, with a cost guard (WEE-14).

The harness calls ``intake_agent`` in-process with a scripted model, so it scores the real
profile rather than the redacted ``uw run`` stdout. No network, no clock, no sleeping.
"""

import json

import pytest

from tests.fakes import FAKE_MODEL, ExplodingLLM, FakeClock, ScriptedLLM
from underwriting.domain.errors import ProviderUnavailableError, TransientError
from underwriting.domain.models import RawApplication
from underwriting.evaluation.harness import (
    BackendPlan,
    CostLimitError,
    EvalCase,
    EvalSettings,
    ResultRow,
    projected_cost_usd,
    run_eval,
)
from underwriting.pipeline.retry import RetryPolicy
from underwriting.ports import LLMClient

APPLICATION = RawApplication(
    application_id="APP-001",
    submitted_text="I'm Priya Raman, born 12 April 1986, home cover $420,000, Cambridge MA 02139.",
    form_fields={"national_id": "123-45-6789", "coverage_requested": "Home"},
)
EXPECTED: dict[str, object] = {
    "application_id": "APP-001",
    "full_name": "Priya Raman",
    "date_of_birth": "1986-04-12",
    "national_id": "***-**-6789",
    "coverage_type": "home",
    "sum_insured_usd": 420000,
    "property_postcode": "02139",
    "declared_prior_claims": [],
}
EXTRACTION = json.dumps({**EXPECTED, "national_id": "123-45-6789", "missing_fields": []})
WRONG_BIRTH_DATE = json.dumps({**json.loads(EXTRACTION), "date_of_birth": "1986-12-04"})
CASE = EvalCase(application=APPLICATION, expected=EXPECTED, input_sha256="ab" * 32)
# FAKE_MODEL is priced at $4 / $20 per million tokens: 1,000 in + 500 out = $0.014 a call.
PLAN = BackendPlan(
    backend="fake", model=FAKE_MODEL, estimated_input_tokens=1000, estimated_output_tokens=500
)
ONE_RUN = EvalSettings(repeats=1, max_cost_usd=1.0, retry=RetryPolicy(max_attempts=3))
TICK_MS = 250.0


class _NoSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.delays.append(seconds)


def _exploding_factory(plan: BackendPlan) -> LLMClient:
    return ExplodingLLM()  # raises if the harness makes any model call


class _RecordingFactory:
    """Builds a scripted client per backend and records which backends it built."""

    def __init__(self, script: list[str | Exception]) -> None:
        self._script = script
        self.built: list[str] = []

    def __call__(self, plan: BackendPlan) -> LLMClient:
        self.built.append(plan.backend)
        return ScriptedLLM(self._script, input_tokens=1000, output_tokens=500)


def _first_row(script: list[str | Exception]) -> ResultRow:
    llm = ScriptedLLM(script, input_tokens=1000, output_tokens=500)
    rows = run_eval(
        [PLAN], [CASE], ONE_RUN, lambda _plan: llm, FakeClock(tick_ms=TICK_MS), _NoSleep()
    )
    return rows[0]


# ---------- cost guard ----------
def test_projected_cost_counts_every_backend_case_repeat_and_attempt() -> None:
    settings = EvalSettings(repeats=3, max_cost_usd=1.0, retry=RetryPolicy(max_attempts=3))

    projected = projected_cost_usd([PLAN, PLAN], [CASE, CASE], settings)

    # 2 backends x 2 cases x 3 repeats x 3 attempts x $0.014 a call
    assert projected == pytest.approx(36 * 0.014)


def test_eval_with_projected_cost_over_limit_refuses_to_start() -> None:
    settings = EvalSettings(repeats=3, max_cost_usd=0.01, retry=RetryPolicy(max_attempts=3))

    with pytest.raises(CostLimitError, match=r"over the \$0.01 limit"):
        run_eval([PLAN], [CASE], settings, _exploding_factory, FakeClock(), _NoSleep())


def test_eval_with_projected_cost_equal_to_limit_runs() -> None:
    settings = EvalSettings(repeats=1, max_cost_usd=0.014, retry=RetryPolicy(max_attempts=1))
    llm = ScriptedLLM([EXTRACTION], input_tokens=1000, output_tokens=500)

    rows = run_eval([PLAN], [CASE], settings, lambda _plan: llm, FakeClock(), _NoSleep())

    assert len(rows) == 1


def test_eval_settings_default_max_cost_is_one_dollar() -> None:
    assert EvalSettings().max_cost_usd == 1.0


# ---------- one row per backend, case and repeat ----------
def test_eval_runs_each_case_repeats_times_per_backend() -> None:
    settings = EvalSettings(repeats=3, max_cost_usd=1.0, retry=RetryPolicy(max_attempts=1))
    llm = ScriptedLLM([EXTRACTION] * 6, input_tokens=1000, output_tokens=500)

    rows = run_eval([PLAN, PLAN], [CASE], settings, lambda _plan: llm, FakeClock(), _NoSleep())

    assert [(row.backend, row.repeat) for row in rows] == [("fake", n) for n in (1, 2, 3) * 2]


def test_eval_builds_one_client_per_backend() -> None:
    factory = _RecordingFactory([EXTRACTION] * 2)
    settings = EvalSettings(repeats=2, max_cost_usd=1.0, retry=RetryPolicy(max_attempts=1))

    run_eval([PLAN], [CASE], settings, factory, FakeClock(), _NoSleep())

    assert factory.built == ["fake"]


def test_eval_results_row_contains_input_sha256() -> None:
    assert _first_row([EXTRACTION]).input_sha256 == "ab" * 32


def test_eval_row_names_the_application() -> None:
    assert _first_row([EXTRACTION]).application_id == "APP-001"


# ---------- score, retries, latency, cost ----------
def test_eval_row_with_correct_profile_scores_full_accuracy() -> None:
    assert _first_row([EXTRACTION]).accuracy == 1.0


def test_eval_row_with_wrong_birth_date_names_the_wrong_field() -> None:
    assert _first_row([WRONG_BIRTH_DATE]).wrong_fields == ("date_of_birth",)


def test_eval_row_with_first_attempt_ok_records_one_attempt() -> None:
    assert _first_row([EXTRACTION]).attempts == 1


def test_eval_row_after_transient_failure_records_the_retry() -> None:
    row = _first_row([TransientError("rate limited"), EXTRACTION])

    assert (row.attempts, row.outcome) == (2, "ok")


def test_eval_row_after_all_attempts_fail_marks_escalated() -> None:
    row = _first_row([TransientError("timeout")] * 3)

    assert (row.attempts, row.outcome) == (3, "escalated")


def test_eval_row_after_all_attempts_fail_scores_zero() -> None:
    assert _first_row([TransientError("timeout")] * 3).accuracy == 0.0


# ---------- why a run failed: the error type only, never its message (no PII) ----------
def test_eval_row_after_permanent_failure_records_the_error_type() -> None:
    row = _first_row([ProviderUnavailableError("401 for Priya Raman")])

    assert (row.attempts, row.error) == (1, "ProviderUnavailableError")


def test_eval_row_after_unclassified_failure_records_its_type() -> None:
    assert _first_row([RuntimeError("boom")]).error == "RuntimeError"


def test_eval_row_after_transient_failures_records_the_last_error_type() -> None:
    assert _first_row([TransientError("timeout")] * 3).error == "TransientError"


def test_eval_row_that_succeeded_records_no_error() -> None:
    assert _first_row([TransientError("busy"), EXTRACTION]).error == ""


def test_eval_row_records_latency_from_the_clock() -> None:
    # FakeClock advances TICK_MS per reading: one reading before the run, one after.
    assert _first_row([EXTRACTION]).latency_ms == TICK_MS


def test_eval_row_records_tokens_of_every_successful_call() -> None:
    row = _first_row([EXTRACTION])

    assert (row.input_tokens, row.output_tokens) == (1000, 500)


def test_eval_row_records_cost_from_the_price_table() -> None:
    assert _first_row([EXTRACTION]).cost_usd == pytest.approx(0.014)


def test_eval_row_records_the_model_that_answered() -> None:
    assert _first_row([EXTRACTION]).model == FAKE_MODEL


def test_eval_row_with_no_answer_records_the_planned_model() -> None:
    assert _first_row([TransientError("timeout")] * 3).model == FAKE_MODEL


def test_eval_backoff_waits_between_attempts() -> None:
    sleeper = _NoSleep()
    llm = ScriptedLLM([TransientError("busy"), EXTRACTION])

    run_eval([PLAN], [CASE], ONE_RUN, lambda _plan: llm, FakeClock(), sleeper)

    assert sleeper.delays == [0.5]
