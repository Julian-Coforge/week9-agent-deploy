"""The test input and the three sample applications are frozen (PLAN.md §3, S3).

Every backend must run on byte-identical input, so the eval and the PDF can show the same
SHA-256 for each run. An edit to any of these files fails here, in the fast run.
"""

import hashlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
# Recorded 2026-12-08 when the files were copied from the Week 8 project (WEE-5).
SAMPLE_APPLICATION_SHA256 = {
    "app_001_low_risk.json": "e9581a8a1618ec84c47ed2da9080d310a203d9b54e8d0559f04dd5d31c61c603",
    "app_002_high_risk.json": "a7b4a43197a539f7327b3ee24fa360db2ba6c2b9c31c4c061bd2c7b4736acd34",
    "app_003_borderline.json": "c78972ce7e1c0473af673dcfd537b4f46be12a60dbbda4f7da27e272be84a73f",
}
# D6: the PDF's test input is the borderline application.
TEST_INPUT_SHA256 = SAMPLE_APPLICATION_SHA256["app_003_borderline.json"]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_input_file_sha256_matches_recorded_value() -> None:
    assert _sha256(REPO_ROOT / "docs" / "test_input.json") == TEST_INPUT_SHA256


@pytest.mark.parametrize(
    ("name", "expected"),
    list(SAMPLE_APPLICATION_SHA256.items()),
    ids=list(SAMPLE_APPLICATION_SHA256),
)
def test_sample_applications_match_recorded_sha256(name: str, expected: str) -> None:
    assert _sha256(REPO_ROOT / "data" / "applications" / name) == expected
