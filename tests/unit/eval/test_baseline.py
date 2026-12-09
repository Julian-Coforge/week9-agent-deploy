"""Each recorded baseline agrees with the frozen input and the price table."""

import json
from pathlib import Path
from typing import Any, cast

import pytest

from tests.unit.data.test_frozen_inputs import TEST_INPUT_SHA256
from underwriting.observability.pricing import call_cost_usd

BASELINE_DIR = Path(__file__).resolve().parents[3] / "eval/baseline"
# Sonnet 5.5 (M0), llama3.2:3b on Ollama, run natively on the Mac (M3, WEE-8), and
# GPT-6.2 Sol through the Foundry deployment (M1b), the run the other backends are compared with.
BASELINE_FILES = ["app_003_anthropic.json", "app_003_ollama.json", "app_003_openai.json"]


def _baseline(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((BASELINE_DIR / name).read_text()))


@pytest.mark.parametrize("name", BASELINE_FILES, ids=str)
def test_baseline_was_run_on_the_frozen_test_input(name: str) -> None:
    assert _baseline(name)["input_sha256"] == TEST_INPUT_SHA256


@pytest.mark.parametrize("name", BASELINE_FILES, ids=str)
def test_baseline_cost_matches_the_price_table(name: str) -> None:
    baseline = _baseline(name)

    expected = call_cost_usd(baseline["model"], baseline["input_tokens"], baseline["output_tokens"])

    assert baseline["cost_usd"] == pytest.approx(expected)
