"""Redacts PII from every log line before any handler writes it (WEE-7, PLAN.md §5).

Two layers, because each misses what the other catches:

1. Field-based: values under the keys in ``PII_FIELDS`` become ``"[REDACTED]"``
   wherever they appear: nested mappings, lists, pydantic models, log-record extras.
2. Pattern-based: SSN-style national IDs and email addresses inside free text.

``PiiRedactionFilter`` fails closed: if redaction raises, the line is dropped and
counted, never emitted raw.

Python runs a logger's filters only for records logged on that logger, not for records
that propagate up from child loggers (``anthropic``, ``httpx``). So ``install_redaction``
attaches the filter to each of the root logger's handlers, which every record reaches.
"""

import copy
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Final, cast

from pydantic import BaseModel

REDACTED: Final = "[REDACTED]"

# Julian decided 2026-12-08: everything personal, postcode included.
# RawApplication: submitted_text, form_fields national_id and email.
# ApplicantProfile: full_name, date_of_birth, national_id, property_postcode.
PII_FIELDS: Final = frozenset(
    {
        "submitted_text",
        "national_id",
        "email",
        "full_name",
        "date_of_birth",
        "property_postcode",
    }
)

SSN_PATTERN: Final = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
EMAIL_PATTERN: Final = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

# Attributes every LogRecord has; anything else on a record came from ``extra=``.
_STANDARD_ATTRIBUTES: Final = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime"}

_traceback_formatter = logging.Formatter()


def redact_text(text: str) -> str:
    """Mask SSN-style IDs and email addresses in free text."""
    return EMAIL_PATTERN.sub(REDACTED, SSN_PATTERN.sub(REDACTED, text))


def redact(value: object) -> object:
    """A redacted copy of ``value``; the input is never changed.

    Mappings lose the values of listed keys, at any depth. Models are dumped first,
    so their listed fields go too. Strings are pattern-masked. Other values pass through.
    """
    if isinstance(value, BaseModel):
        return redact(value.model_dump(mode="json"))
    if isinstance(value, Mapping):
        mapping = cast(Mapping[object, object], value)
        return {
            key: REDACTED if key in PII_FIELDS else redact(item) for key, item in mapping.items()
        }
    if isinstance(value, list | tuple):
        redacted = [redact(item) for item in cast(Sequence[object], value)]
        return tuple(redacted) if isinstance(value, tuple) else redacted
    if isinstance(value, str):
        return redact_text(value)
    return value


def redact_record(record: logging.LogRecord) -> logging.LogRecord:
    """A redacted copy of ``record`` with its message, extras and traceback rendered.

    The message is formatted from redacted arguments and then pattern-masked, so the
    copy carries no arguments left to expand later. A traceback is rendered to text
    here, because exception messages often quote input values.
    """
    redacted = copy.copy(record)
    if isinstance(record.args, Mapping):
        redacted.args = redact(record.args)  # type: ignore[assignment]
    elif record.args:
        redacted.args = tuple(redact(argument) for argument in record.args)
    redacted.msg = redact_text(redacted.getMessage())
    redacted.args = None
    for key, value in vars(record).items():
        if key not in _STANDARD_ATTRIBUTES:
            setattr(redacted, key, REDACTED if key in PII_FIELDS else redact(value))
    if record.exc_info:
        redacted.exc_text = redact_text(_traceback_formatter.formatException(record.exc_info))
        redacted.exc_info = None
    elif record.exc_text:
        redacted.exc_text = redact_text(record.exc_text)
    if record.stack_info:
        redacted.stack_info = redact_text(record.stack_info)
    return redacted


class PiiRedactionFilter(logging.Filter):
    """Hands each handler a redacted copy of the record, or drops the line."""

    def __init__(
        self, redact_record: Callable[[logging.LogRecord], logging.LogRecord] = redact_record
    ) -> None:
        super().__init__()
        self._redact_record = redact_record
        self.dropped = 0

    def filter(self, record: logging.LogRecord) -> bool | logging.LogRecord:
        try:
            return self._redact_record(record)
        except Exception:
            # Fail closed: a line we could not redact is never written.
            self.dropped += 1
            return False


def install_redaction(
    logger: logging.Logger, log_filter: PiiRedactionFilter | None = None
) -> PiiRedactionFilter:
    """Attach one redaction filter to every handler on ``logger`` (the root logger in the CLI)."""
    chosen = log_filter or PiiRedactionFilter()
    for handler in logger.handlers:
        handler.addFilter(chosen)
    return chosen
