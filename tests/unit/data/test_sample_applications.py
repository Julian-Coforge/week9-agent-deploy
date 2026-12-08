"""The three sample applications load as valid ``RawApplication`` input for intake.

APP-001 is a clean application, APP-002 a high-risk one, APP-003 borderline with one
declared fire claim (the PDF's test input, PLAN.md D6).
"""

from pathlib import Path

import pytest

from underwriting.cli import load_application

APPLICATIONS_DIR = Path(__file__).resolve().parents[3] / "data" / "applications"
APPLICATION_FILES = sorted(APPLICATIONS_DIR.glob("*.json"))
FILE_IDS = [path.stem for path in APPLICATION_FILES]


def test_there_are_three_sample_applications() -> None:
    assert FILE_IDS == ["app_001_low_risk", "app_002_high_risk", "app_003_borderline"]


@pytest.mark.parametrize("path", APPLICATION_FILES, ids=FILE_IDS)
def test_sample_application_id_matches_file_number(path: Path) -> None:
    assert load_application(path).application_id == f"APP-{path.stem.split('_')[1]}"
