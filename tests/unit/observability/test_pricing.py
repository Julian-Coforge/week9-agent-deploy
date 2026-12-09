import pytest

from underwriting.observability.pricing import ModelPrice, call_cost_usd, is_priced


def test_call_cost_usd_opus_matches_published_rates() -> None:
    # 712 x $4/1M + 214 x $20/1M = 0.002848 + 0.00428
    assert call_cost_usd("claude-opus-5-5", 712, 214) == pytest.approx(0.007128)


def test_call_cost_usd_haiku_matches_published_rates() -> None:
    # 800 x $0.10/1M + 300 x $0.50/1M = 0.00008 + 0.00015
    assert call_cost_usd("claude-haiku-5-5", 800, 300) == pytest.approx(0.00023)


def test_pricing_for_gpt_6_2_sol_returns_configured_price() -> None:
    # The Week 9 default model (PLAN.md D15). 712 x $2/1M + 214 x $10/1M = 0.001424 + 0.00214
    assert call_cost_usd("gpt-6.2-sol", 712, 214) == pytest.approx(0.003564)


def test_pricing_for_bedrock_profile_id_returns_configured_price() -> None:
    # The id the Bedrock adapter sends and reports (PLAN.md D12, §4).
    # 712 x $2.20/1M + 214 x $11/1M = 0.0015664 + 0.002354
    assert call_cost_usd("us.openai.gpt-6.2-sol", 712, 214) == pytest.approx(0.0039204)


def test_pricing_for_ollama_model_returns_zero_cost() -> None:
    # Runs on our own hardware: no per-token charge (PLAN.md §4). The M0 baseline token counts.
    assert call_cost_usd("llama3.2:3b", 1220, 145) == 0.0


def test_call_cost_usd_dated_gpt_6_2_sol_id_uses_base_price() -> None:
    # The API echoes a dated snapshot id; an unpriced id would fail the run.
    assert call_cost_usd("gpt-6.2-sol-2026-11-20", 712, 214) == pytest.approx(0.003564)


def test_call_cost_usd_sonnet_matches_published_rates() -> None:
    # Kept for the M0 baseline record. 712 x $2/1M + 214 x $10/1M = 0.001424 + 0.00214
    assert call_cost_usd("claude-sonnet-5-5", 712, 214) == pytest.approx(0.003564)


def test_call_cost_usd_zero_tokens_costs_nothing() -> None:
    assert call_cost_usd("claude-opus-5-5", 0, 0) == 0.0


def test_call_cost_usd_uses_injected_price_table() -> None:
    prices = {"test-model": ModelPrice(input_usd_per_million=1.0, output_usd_per_million=2.0)}

    assert call_cost_usd("test-model", 1_000_000, 1_000_000, prices) == pytest.approx(3.0)


def test_call_cost_usd_suffixed_model_id_uses_base_price() -> None:
    assert call_cost_usd("claude-opus-5-5-20261101", 712, 214) == pytest.approx(0.007128)


def test_call_cost_usd_unpriced_model_raises() -> None:
    with pytest.raises(ValueError, match="no price configured"):
        call_cost_usd("unknown-model", 1, 1)


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        # 1M input + 1M output tokens: the input and output prices added
        ("gpt-4o-mini", 0.75),
        ("gpt-4.1-mini", 2.00),
        ("gpt-4.1-nano", 0.50),
        ("gpt-5-mini", 2.25),
        ("gpt-5-nano", 0.45),
        ("gpt-6.1-sol", 12.00),
    ],
    ids=str,
)
def test_call_cost_usd_azure_openai_fallback_models_are_priced(model: str, expected: float) -> None:
    assert call_cost_usd(model, 1_000_000, 1_000_000) == pytest.approx(expected)


# ---------- is_priced ----------
def test_is_priced_known_model_is_true() -> None:
    assert is_priced("claude-haiku-5-5") is True


def test_is_priced_suffixed_model_id_is_true() -> None:
    assert is_priced("claude-opus-5-5-20261101") is True


def test_is_priced_unknown_model_is_false() -> None:
    assert is_priced("claude-unknown-1") is False
