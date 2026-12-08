"""Known intake messages shared by tests: one low-risk home applicant (APP-001)."""

import json

from underwriting.domain.models import RawApplication

NATIONAL_ID = "123-45-6789"

RAW_APPLICATION = RawApplication(
    application_id="APP-001",
    submitted_text="I'm Priya Raman, born 12 April 1986. Home cover of $420,000 for 02139.",
    form_fields={"national_id": NATIONAL_ID},
)

# A reply a scripted LLM can return for RAW_APPLICATION.
INTAKE_REPLY = json.dumps(
    {
        "full_name": "Priya Raman",
        "date_of_birth": "1986-04-12",
        "national_id": NATIONAL_ID,
        "coverage_type": "home",
        "sum_insured_usd": 420000,
        "property_postcode": "02139",
        "declared_prior_claims": [],
        "missing_fields": [],
    }
)
