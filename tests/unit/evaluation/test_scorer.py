"""The eval scorer: one profile against its hand-labelled expected profile (WEE-14).

Structured fields must match exactly. Name and postcode match after normalising case and
spacing. The national ID matches on its last four characters, because expected files store
it masked. The claim description is free text that varies between runs, so it is not
scored. Anything the expected profile does not have counts as an extra wrong item.
"""

import pytest

from underwriting.evaluation.scorer import score_profile

EXPECTED: dict[str, object] = {
    "application_id": "APP-003",
    "full_name": "Marcus Okafor",
    "date_of_birth": "1979-03-02",
    "national_id": "***-**-3456",
    "coverage_type": "home",
    "sum_insured_usd": 310000,
    "property_postcode": "60614",
    "declared_prior_claims": [
        {
            "year": 2022,
            "amount_usd": 18500,
            "description": "Kitchen fire. Kitchen fully rewired and refitted since.",
        }
    ],
}
ACTUAL_CLAIM = {
    "year": 2022,
    "amount_usd": 18500.0,
    "description": "Kitchen fire; the kitchen has since been fully rewired and refitted.",
}
# What intake returns for APP-003: the national ID comes from the form unmasked, numbers are
# floats, and the claim description is worded differently from the label.
ACTUAL: dict[str, object] = {
    "application_id": "APP-003",
    "full_name": "Marcus Okafor",
    "date_of_birth": "1979-03-02",
    "national_id": "555-12-3456",
    "coverage_type": "home",
    "sum_insured_usd": 310000.0,
    "property_postcode": "60614",
    "declared_prior_claims": [ACTUAL_CLAIM],
}
# APP-003 has eight checks: name, date of birth, national ID, coverage, sum insured,
# postcode, and the one claim's year and amount.
APP_003_CHECKS = 8
SECOND_CLAIM = {"year": 2019, "amount_usd": 900.0, "description": "Burst pipe."}


def _actual(**changes: object) -> dict[str, object]:
    return {**ACTUAL, **changes}


def _with_claim_description(description: str) -> dict[str, object]:
    claim = {"year": 2022, "amount_usd": 18500.0, "description": description}
    return _actual(declared_prior_claims=[claim])


# ---------- full and partial accuracy ----------
def test_score_with_identical_profiles_returns_full_accuracy() -> None:
    assert score_profile(EXPECTED, EXPECTED).accuracy == 1.0


def test_score_with_intake_style_profile_returns_full_accuracy() -> None:
    assert score_profile(EXPECTED, ACTUAL).accuracy == 1.0


def test_score_counts_one_check_per_scored_field_and_claim_value() -> None:
    assert score_profile(EXPECTED, ACTUAL).total == APP_003_CHECKS


def test_score_with_one_wrong_field_returns_fraction() -> None:
    score = score_profile(EXPECTED, _actual(date_of_birth="1979-02-03"))

    assert (score.correct, score.total) == (APP_003_CHECKS - 1, APP_003_CHECKS)


def test_score_with_one_wrong_field_names_only_that_field() -> None:
    score = score_profile(EXPECTED, _actual(date_of_birth="1979-02-03"))

    assert score.wrong_fields == ("date_of_birth",)


def test_score_with_wrong_claim_amount_names_the_claim_value() -> None:
    claim = {"year": 2022, "amount_usd": 1850.0, "description": "Kitchen fire."}

    score = score_profile(EXPECTED, _actual(declared_prior_claims=[claim]))

    assert score.wrong_fields == ("declared_prior_claims[0].amount_usd",)


# ---------- normalised and masked comparisons ----------
def test_score_with_name_in_other_case_and_spacing_counts_as_match() -> None:
    score = score_profile(EXPECTED, _actual(full_name="  marcus   OKAFOR "))

    assert score.wrong_fields == ()


def test_score_with_unmasked_national_id_matching_last_four_counts_as_match() -> None:
    assert score_profile(EXPECTED, _actual(national_id="555123456")).wrong_fields == ()


def test_score_with_national_id_ending_in_other_digits_counts_as_error() -> None:
    score = score_profile(EXPECTED, _actual(national_id="555-12-3465"))

    assert score.wrong_fields == ("national_id",)


@pytest.mark.parametrize(
    "description",
    ["Kitchen fire", "Fire in the kitchen, rewired since.", "x"],
    ids=["shorter", "reworded", "one_character"],
)
def test_score_with_different_claim_description_keeps_full_accuracy(description: str) -> None:
    assert score_profile(EXPECTED, _with_claim_description(description)).accuracy == 1.0


# ---------- what must not appear ----------
def test_score_with_hallucinated_extra_field_counts_as_error() -> None:
    score = score_profile(EXPECTED, _actual(email="someone@example.com"))

    assert (score.correct, score.total) == (APP_003_CHECKS, APP_003_CHECKS + 1)


def test_score_with_hallucinated_extra_field_names_it() -> None:
    assert score_profile(EXPECTED, _actual(email="a@b.c")).wrong_fields == ("email",)


def test_score_with_postcode_when_expected_has_none_counts_as_error() -> None:
    expected = {**EXPECTED, "property_postcode": None}

    assert score_profile(expected, ACTUAL).wrong_fields == ("property_postcode",)


def test_score_with_invented_claim_counts_as_extra_wrong_item() -> None:
    score = score_profile(EXPECTED, _actual(declared_prior_claims=[ACTUAL_CLAIM, SECOND_CLAIM]))

    assert (score.correct, score.total) == (APP_003_CHECKS, APP_003_CHECKS + 1)


def test_score_with_invented_claim_names_its_position() -> None:
    score = score_profile(EXPECTED, _actual(declared_prior_claims=[ACTUAL_CLAIM, SECOND_CLAIM]))

    assert score.wrong_fields == ("declared_prior_claims[1]",)


def test_score_with_missing_claim_counts_its_year_and_amount_as_errors() -> None:
    score = score_profile(EXPECTED, _actual(declared_prior_claims=[]))

    assert score.wrong_fields == (
        "declared_prior_claims[0].year",
        "declared_prior_claims[0].amount_usd",
    )


def test_score_with_national_id_copied_into_claim_description_counts_as_error() -> None:
    actual = _with_claim_description("Fire. Policy holder 555-12-3456.")

    score = score_profile(EXPECTED, actual)

    assert score.wrong_fields == ("declared_prior_claims:national_id_copied",)


# ---------- a failed run and a broken answer key ----------
def test_score_with_no_profile_counts_every_check_wrong() -> None:
    score = score_profile(EXPECTED, {})

    assert (score.correct, score.total) == (0, APP_003_CHECKS)


def test_score_with_no_profile_returns_zero_accuracy() -> None:
    assert score_profile(EXPECTED, {}).accuracy == 0.0


def test_score_with_empty_expected_raises_value_error() -> None:
    with pytest.raises(ValueError, match="no scored fields"):
        score_profile({}, ACTUAL)


def test_score_with_only_unscored_expected_fields_raises_value_error() -> None:
    with pytest.raises(ValueError, match="no scored fields"):
        score_profile({"application_id": "APP-003"}, ACTUAL)
