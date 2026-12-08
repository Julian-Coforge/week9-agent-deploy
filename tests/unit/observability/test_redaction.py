"""PII redaction for log lines (WEE-7, PLAN.md §5): field names, free-text patterns, fail closed."""

import io
import logging
import sys
from collections.abc import Iterator
from types import TracebackType
from typing import cast

import pytest

from underwriting.domain.models import ApplicantProfile, CoverageType
from underwriting.observability.redaction import (
    PII_FIELDS,
    REDACTED,
    PiiRedactionFilter,
    install_redaction,
    redact,
    redact_record,
    redact_text,
)

SSN = "123-45-6789"
EMAIL = "priya.raman@example.com"
PROFILE = ApplicantProfile(
    application_id="APP-001",
    full_name="Priya Raman",
    date_of_birth="1986-04-12",  # type: ignore[arg-type]  # pydantic parses the ISO string
    national_id=SSN,
    coverage_type=CoverageType.HOME,
    sum_insured_usd=420000,
    property_postcode="02139",
)
LISTED_FIELDS = (
    "submitted_text",
    "national_id",
    "email",
    "full_name",
    "date_of_birth",
    "property_postcode",
)


def _record(msg: object, args: object = None, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("uw.test", logging.INFO, __file__, 1, msg, None, None)
    record.args = args  # type: ignore[assignment]  # LogRecord unpacks a lone mapping
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def _exc_info(error: Exception) -> tuple[type[BaseException], BaseException, TracebackType]:
    """The ``sys.exc_info()`` triple for ``error``, as a logger captures it."""
    try:
        raise error
    except Exception:
        return cast(tuple[type[BaseException], BaseException, TracebackType], sys.exc_info())


def _raise(record: logging.LogRecord) -> logging.LogRecord:
    raise RuntimeError("redaction broke")


@pytest.fixture
def child_logger_stream() -> Iterator[tuple[logging.Logger, io.StringIO]]:
    """A private root-like parent with one handler, and a child that propagates to it."""
    parent = logging.getLogger("uw_redaction_test_root")
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    parent.addHandler(handler)
    parent.setLevel(logging.INFO)
    yield logging.getLogger("uw_redaction_test_root.anthropic"), stream
    parent.removeHandler(handler)
    handler.filters.clear()


# ---------- the list Julian decided ----------
def test_pii_fields_match_the_list_in_plan() -> None:
    assert frozenset(LISTED_FIELDS) == PII_FIELDS


# ---------- redact: field-based ----------
def test_redact_with_national_id_field_replaces_value() -> None:
    assert redact({"national_id": SSN}) == {"national_id": REDACTED}


@pytest.mark.parametrize("field", LISTED_FIELDS, ids=LISTED_FIELDS)
def test_redact_with_each_listed_pii_field_replaces_value(field: str) -> None:
    assert redact({field: "not a pattern"}) == {field: REDACTED}


def test_redact_with_pii_field_nested_in_form_fields_replaces_value() -> None:
    record = {"form_fields": {"email": "plain", "coverage_requested": "Home"}}

    assert redact(record) == {"form_fields": {"email": REDACTED, "coverage_requested": "Home"}}


def test_redact_with_pii_field_inside_list_replaces_value() -> None:
    assert redact([{"full_name": "Priya Raman"}]) == [{"full_name": REDACTED}]


def test_redact_with_pydantic_model_replaces_listed_fields() -> None:
    redacted = redact(PROFILE)

    assert isinstance(redacted, dict)
    assert {redacted[field] for field in ("full_name", "date_of_birth", "national_id")} == {
        REDACTED
    }
    assert redacted["property_postcode"] == REDACTED


def test_redact_with_unlisted_field_keeps_value() -> None:
    assert redact({"coverage_type": "home", "sum_insured_usd": 420000}) == {
        "coverage_type": "home",
        "sum_insured_usd": 420000,
    }


def test_redact_does_not_mutate_input_mapping() -> None:
    record = {"form_fields": {"national_id": SSN}}

    redact(record)

    assert record == {"form_fields": {"national_id": SSN}}


# ---------- redact_text: pattern-based ----------
def test_redact_with_national_id_in_free_text_masks_pattern() -> None:
    assert redact_text(f"applicant id {SSN} on file") == f"applicant id {REDACTED} on file"


def test_redact_with_email_in_free_text_masks_pattern() -> None:
    assert redact_text(f"contact {EMAIL}.") == f"contact {REDACTED}."


def test_redact_with_no_pii_returns_line_unchanged() -> None:
    line = "llm_response tokens in 1220 out 145 cost_usd 0.003890 on 2026-12-08"

    assert redact_text(line) == line


def test_redact_with_empty_message_returns_empty() -> None:
    assert redact_text("") == ""


def test_redact_with_pattern_in_unlisted_field_masks_value() -> None:
    assert redact({"note": f"id {SSN}"}) == {"note": f"id {REDACTED}"}


# ---------- redact_record ----------
def test_redact_record_with_pattern_in_args_masks_message() -> None:
    record = _record("applicant %s", (SSN,))

    assert redact_record(record).getMessage() == f"applicant {REDACTED}"


def test_redact_record_with_mapping_args_redacts_listed_field() -> None:
    record = _record("name=%(full_name)s", {"full_name": "Priya Raman"})

    assert redact_record(record).getMessage() == f"name={REDACTED}"


def test_redact_record_with_model_in_args_hides_name() -> None:
    record = _record("profile %s", (PROFILE,))

    assert "Priya" not in redact_record(record).getMessage()


def test_redact_record_with_listed_extra_attribute_replaces_value() -> None:
    record = _record("intake done", full_name="Priya Raman")

    assert vars(redact_record(record))["full_name"] == REDACTED


def test_redact_record_with_exception_masks_traceback_text() -> None:
    record = _record("failed", exc_info=_exc_info(ValueError(f"bad id {SSN}")))

    assert SSN not in (redact_record(record).exc_text or "")


def test_redact_record_with_exception_clears_raw_exc_info() -> None:
    record = _record("failed", exc_info=_exc_info(ValueError(f"bad id {SSN}")))

    assert redact_record(record).exc_info is None


def test_redact_record_with_cached_exc_text_masks_it() -> None:
    record = _record("failed", exc_text=f"ValueError: bad id {SSN}")

    assert redact_record(record).exc_text == f"ValueError: bad id {REDACTED}"


def test_redact_record_with_stack_info_masks_it() -> None:
    record = _record("here", stack_info=f"frame with {EMAIL}")

    assert redact_record(record).stack_info == f"frame with {REDACTED}"


def test_redact_does_not_mutate_input_record() -> None:
    record = _record("applicant %s", (SSN,), email=EMAIL)

    redact_record(record)

    assert (record.getMessage(), vars(record)["email"]) == (f"applicant {SSN}", EMAIL)


# ---------- PiiRedactionFilter ----------
def test_filter_with_pii_returns_redacted_record() -> None:
    result = PiiRedactionFilter().filter(_record(f"id {SSN}"))

    assert isinstance(result, logging.LogRecord)
    assert result.getMessage() == f"id {REDACTED}"


def test_filter_when_redaction_raises_drops_line() -> None:
    assert PiiRedactionFilter(redact_record=_raise).filter(_record(f"id {SSN}")) is False


def test_filter_when_redaction_raises_counts_drop() -> None:
    log_filter = PiiRedactionFilter(redact_record=_raise)

    log_filter.filter(_record("one"))
    log_filter.filter(_record("two"))

    assert log_filter.dropped == 2


# ---------- install_redaction ----------
def test_install_redaction_covers_records_from_child_loggers(
    child_logger_stream: tuple[logging.Logger, io.StringIO],
) -> None:
    child, stream = child_logger_stream
    install_redaction(logging.getLogger("uw_redaction_test_root"))

    child.info("retrying for %s", EMAIL)

    assert stream.getvalue() == f"retrying for {REDACTED}\n"


def test_install_redaction_with_failing_redactor_writes_nothing(
    child_logger_stream: tuple[logging.Logger, io.StringIO],
) -> None:
    child, stream = child_logger_stream
    install_redaction(logging.getLogger("uw_redaction_test_root"), PiiRedactionFilter(_raise))

    child.info("national id %s", SSN)

    assert stream.getvalue() == ""
