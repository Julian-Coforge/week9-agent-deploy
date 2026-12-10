"""Scores one intake profile against its hand-labelled expected profile (WEE-14).

Both profiles are plain JSON-shaped mappings (``ApplicantProfile.model_dump(mode="json")``
and the files in ``eval/expected/``), so a failed run scores as an empty mapping.

- Structured fields match exactly: date of birth, coverage, sum insured, each claim's year
  and amount. ``310000 == 310000.0`` is a match.
- Name and postcode match after lower-casing and collapsing spaces.
- The national ID matches on its last four characters: the expected files store it masked,
  and intake copies the full value from the form (PLAN.md §8).
- The claim description is free text that varies between runs, so it is not scored.
- The application ID is set from the input by the agent, never by the model, so it is not
  scored either.
- What must not appear counts as an extra wrong item: a field the expected profile does not
  have, a claim it does not list, a national ID copied into any other field.

``accuracy`` is ``correct / total``. Extra wrong items add to ``total``, so inventing data
always lowers the score.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from underwriting.observability.masking import VISIBLE_CHARACTERS

NOT_SCORED = frozenset({"application_id"})
NORMALISED_FIELDS = frozenset({"full_name", "property_postcode"})
NATIONAL_ID_FIELD = "national_id"
CLAIMS_FIELD = "declared_prior_claims"
# Each claim's checked values. ``description`` is free text and left out on purpose.
CLAIM_CHECKED_KEYS = ("year", "amount_usd")
# A US SSN with or without dashes: the only national ID format in the sample applications.
NATIONAL_ID_PATTERN = re.compile(r"\b\d{3}-?\d{2}-?\d{4}\b")


@dataclass(frozen=True, slots=True)
class Score:
    """How many checks passed, out of how many, and which ones failed (by name only)."""

    correct: int
    total: int
    wrong_fields: tuple[str, ...]

    @property
    def accuracy(self) -> float:
        return self.correct / self.total


def score_profile(expected: Mapping[str, object], actual: Mapping[str, object]) -> Score:
    """Score ``actual`` against ``expected``. Raises ``ValueError`` if nothing can be scored."""
    checks = [
        check
        for field, value in expected.items()
        if field not in NOT_SCORED
        for check in _field_checks(field, value, actual.get(field))
    ]
    if not checks:
        raise ValueError("expected profile has no scored fields")
    checks += [(field, False) for field in actual if field not in expected]
    checks += [
        (f"{field}:national_id_copied", False)
        for field, value in actual.items()
        if field != NATIONAL_ID_FIELD and any(NATIONAL_ID_PATTERN.search(t) for t in _texts(value))
    ]
    wrong = tuple(name for name, passed in checks if not passed)
    return Score(correct=len(checks) - len(wrong), total=len(checks), wrong_fields=wrong)


def _field_checks(field: str, expected: object, actual: object) -> list[tuple[str, bool]]:
    if field == CLAIMS_FIELD:
        return _claim_checks(_claims(expected), _claims(actual))
    return [(field, _matches(field, expected, actual))]


def _matches(field: str, expected: object, actual: object) -> bool:
    if field == NATIONAL_ID_FIELD:
        return _last_four(expected) == _last_four(actual)
    if field in NORMALISED_FIELDS:
        return _normalised(expected) == _normalised(actual)
    return expected == actual


def _claim_checks(
    expected: Sequence[Mapping[str, object]], actual: Sequence[Mapping[str, object]]
) -> list[tuple[str, bool]]:
    """Pairs claims by position. A missing claim fails its checks; an extra one is wrong."""
    checks = [
        (f"{CLAIMS_FIELD}[{index}].{key}", _claim_value_matches(claim, actual, index, key))
        for index, claim in enumerate(expected)
        for key in CLAIM_CHECKED_KEYS
    ]
    checks += [(f"{CLAIMS_FIELD}[{index}]", False) for index in range(len(expected), len(actual))]
    return checks


def _claim_value_matches(
    claim: Mapping[str, object], actual: Sequence[Mapping[str, object]], index: int, key: str
) -> bool:
    if index >= len(actual) or key not in actual[index]:
        return False
    return actual[index][key] == claim.get(key)


def _claims(value: object) -> list[Mapping[str, object]]:
    items = cast(list[object], value) if isinstance(value, list) else []
    return [cast(Mapping[str, object], item) for item in items if isinstance(item, Mapping)]


def _normalised(value: object) -> str | None:
    return " ".join(value.split()).casefold() if isinstance(value, str) else None


def _last_four(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    alphanumeric = "".join(character for character in value if character.isalnum())
    return alphanumeric[-VISIBLE_CHARACTERS:]


def _texts(value: object) -> Iterator[str]:
    """Every string inside ``value``, however deeply nested in lists and mappings."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in cast(Mapping[str, object], value).values():
            yield from _texts(item)
    elif isinstance(value, list | tuple):
        for item in cast(Sequence[object], value):
            yield from _texts(item)
