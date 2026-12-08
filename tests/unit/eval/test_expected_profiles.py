"""Each hand-labelled expected profile is valid and belongs to its sample application.

These check the answer key's shape, not its values: the values are a human judgement.
"""

from pathlib import Path

import pytest

from underwriting.cli import load_application
from underwriting.domain.models import ApplicantProfile
from underwriting.observability.masking import mask_identifier

ROOT = Path(__file__).resolve().parents[3]
APPLICATION_FILES = sorted((ROOT / "data" / "applications").glob("*.json"))
FILE_IDS = [path.stem for path in APPLICATION_FILES]


def _expected(application_file: Path) -> ApplicantProfile:
    path = ROOT / "eval" / "expected" / application_file.name
    return ApplicantProfile.model_validate_json(path.read_text())


@pytest.mark.parametrize("application_file", APPLICATION_FILES, ids=FILE_IDS)
def test_expected_profile_has_the_application_id_of_its_application(
    application_file: Path,
) -> None:
    application = load_application(application_file)

    assert _expected(application_file).application_id == application.application_id


@pytest.mark.parametrize("application_file", APPLICATION_FILES, ids=FILE_IDS)
def test_expected_profile_national_id_is_the_masked_form_value(application_file: Path) -> None:
    form_national_id = load_application(application_file).form_fields["national_id"]

    assert _expected(application_file).national_id == mask_identifier(form_national_id)
