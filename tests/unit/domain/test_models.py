"""Contract tests for the intake messages (ADR-0001)."""

from datetime import date

import pytest
from pydantic import ValidationError

from underwriting.domain.models import (
    ApplicantProfile,
    CoverageType,
    DeclaredClaim,
    RawApplication,
)

PROFILE = ApplicantProfile(
    application_id="APP-001",
    full_name="Dana Example",
    date_of_birth=date(1985, 4, 12),
    national_id="123-45-6789",
    coverage_type=CoverageType.HOME,
    sum_insured_usd=350_000.0,
    property_postcode="02139",
)


# ---------- immutability and closed shape ----------
def test_applicant_profile_is_frozen() -> None:
    with pytest.raises(ValidationError):
        PROFILE.full_name = "Someone Else"  # type: ignore[misc]


def test_raw_application_rejects_undeclared_field() -> None:
    with pytest.raises(ValidationError):
        RawApplication(application_id="APP-001", submitted_text="hi", ssn="1")  # type: ignore[call-arg]


def test_raw_application_form_fields_default_to_empty() -> None:
    assert RawApplication(application_id="APP-001", submitted_text="hi").form_fields == {}


# ---------- field validation ----------
def test_raw_application_empty_text_raises() -> None:
    with pytest.raises(ValidationError):
        RawApplication(application_id="APP-001", submitted_text="")


def test_applicant_profile_zero_sum_insured_raises() -> None:
    with pytest.raises(ValidationError):
        ApplicantProfile.model_validate({**PROFILE.model_dump(), "sum_insured_usd": 0})


# ---------- untrusted input: application ID ----------
# The application ID names the trace file, so it must never carry a path.
@pytest.mark.parametrize(
    "application_id",
    ["../../escaped", "APP/001", "APP\\001", "APP 001", "APP-001.jsonl", "A" * 65],
    ids=["parent-dirs", "slash", "backslash", "space", "dot", "too-long"],
)
def test_raw_application_id_outside_safe_format_raises(application_id: str) -> None:
    with pytest.raises(ValidationError):
        RawApplication(application_id=application_id, submitted_text="hi")


@pytest.mark.parametrize(
    "application_id",
    ["APP-001", "app_2", "A" * 64],
    ids=["dash", "underscore", "max-length"],
)
def test_raw_application_id_in_safe_format_is_accepted(application_id: str) -> None:
    assert (
        RawApplication(application_id=application_id, submitted_text="hi").application_id
        == application_id
    )


# ---------- untrusted input: length limits ----------
# Free text flows into later prompts, so its size is capped at the boundary.
def test_raw_application_text_over_20000_characters_raises() -> None:
    with pytest.raises(ValidationError):
        RawApplication(application_id="APP-001", submitted_text="a" * 20_001)


def test_raw_application_text_of_20000_characters_is_accepted() -> None:
    text = "a" * 20_000

    assert RawApplication(application_id="APP-001", submitted_text=text).submitted_text == text


def test_applicant_profile_full_name_over_200_characters_raises() -> None:
    with pytest.raises(ValidationError):
        ApplicantProfile.model_validate({**PROFILE.model_dump(), "full_name": "a" * 201})


def test_applicant_profile_full_name_of_200_characters_is_accepted() -> None:
    profile = ApplicantProfile.model_validate({**PROFILE.model_dump(), "full_name": "a" * 200})

    assert profile.full_name == "a" * 200


def test_declared_claim_description_over_500_characters_raises() -> None:
    with pytest.raises(ValidationError):
        DeclaredClaim(year=2020, amount_usd=1_000, description="a" * 501)


def test_declared_claim_description_of_500_characters_is_accepted() -> None:
    claim = DeclaredClaim(year=2020, amount_usd=1_000, description="a" * 500)

    assert claim.description == "a" * 500
