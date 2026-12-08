"""The recorded Sonnet 5.5 baseline agrees with the frozen input and the price table."""

import json
from pathlib import Path
from typing import Any, cast

import pytest

from tests.unit.data.test_frozen_inputs import TEST_INPUT_SHA256
from underwriting.observability.pricing import call_cost_usd

BASELINE_FILE = Path(__file__).resolve().parents[3] / "eval/baseline/app_003_anthropic.json"


def _baseline() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(BASELINE_FILE.read_text()))


def test_baseline_was_run_on_the_frozen_test_input() -> None:
    assert _baseline()["input_sha256"] == TEST_INPUT_SHA256


def test_baseline_cost_matches_the_price_table() -> None:
    baseline = _baseline()

    expected = call_cost_usd(baseline["model"], baseline["input_tokens"], baseline["output_tokens"])

    assert baseline["cost_usd"] == pytest.approx(expected)
