"""Scores one intake profile against its hand-labelled expected profile (WEE-14)."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Score:
    correct: int
    total: int
    wrong_fields: tuple[str, ...]

    @property
    def accuracy(self) -> float:
        raise NotImplementedError


def score_profile(expected: Mapping[str, object], actual: Mapping[str, object]) -> Score:
    raise NotImplementedError
