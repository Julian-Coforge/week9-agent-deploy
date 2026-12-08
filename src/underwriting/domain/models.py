"""Typed messages in and out of the intake agent.

Week 9 keeps only the intake messages of the Week 8 four-agent pipeline (WEE-5).
ADR-0001 chose explicit message passing: each agent receives one frozen message
and returns the next. Freezing (``frozen=True``) means no agent can mutate what it
was handed, and ``extra="forbid"`` means a message cannot silently carry fields its
type does not declare. Together they prevent two memory failures between agents:
stale data and context bleed.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class _Message(BaseModel):
    """Base for every handoff: immutable and closed to undeclared fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class CoverageType(StrEnum):
    HOME = "home"
    AUTO = "auto"
    LIFE = "life"


# ---------- limits on untrusted input ----------
# The application ID names the trace file (``<trace_dir>/<id>.jsonl``), so it may hold
# only characters that cannot form a path.
APPLICATION_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
# Free text is copied into later prompts. Caps keep a hostile or broken input from
# filling the context window; each is far above any real application.
MAX_SUBMITTED_TEXT_CHARS = 20_000
MAX_FULL_NAME_CHARS = 200
MAX_CLAIM_DESCRIPTION_CHARS = 500


# ---------- intake ----------
class RawApplication(_Message):
    """What the applicant submitted, before any interpretation."""

    application_id: str = Field(pattern=APPLICATION_ID_PATTERN)
    submitted_text: str = Field(min_length=1, max_length=MAX_SUBMITTED_TEXT_CHARS)
    form_fields: dict[str, str] = Field(default_factory=dict)


class DeclaredClaim(_Message):
    year: int = Field(ge=1900, le=2100)
    amount_usd: float = Field(ge=0)
    description: str = Field(min_length=1, max_length=MAX_CLAIM_DESCRIPTION_CHARS)


class ApplicantProfile(_Message):
    """Intake output: normalised, validated applicant data."""

    application_id: str = Field(min_length=1)
    full_name: str = Field(min_length=1, max_length=MAX_FULL_NAME_CHARS)
    date_of_birth: date
    national_id: str = Field(min_length=4)
    coverage_type: CoverageType
    sum_insured_usd: float = Field(gt=0)
    property_postcode: str | None = None
    declared_prior_claims: tuple[DeclaredClaim, ...] = ()
