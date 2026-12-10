"""The M8 report (docs/report/main.tex) follows the lab brief and leaks nothing (WEE-15).

The brief asks for one PDF with deliverables 1 to 8 in a fixed order. Screenshots 1 to 6 are
images, plus code listings for the modified agent code in deliverable 5. Deliverables 7 and 8
are docs/DEPLOYMENT.md itself, converted by pandoc at build time and split at section E. These
tests read the LaTeX and Markdown sources, so they need no TeX install.
"""

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = REPO_ROOT / "docs" / "report"
MAIN_TEX = REPORT_DIR / "main.tex"
DEPLOYMENT_MD = REPO_ROOT / "docs" / "DEPLOYMENT.md"

BRIEF_ORDER = ["1", "2", "3", "4", "5", "6", "7", "8"]
SCREENSHOT_DELIVERABLES = ["1", "2", "3", "4", "5", "6"]
# The build splits DEPLOYMENT.md at this heading: everything before it is deliverable 7, the
# rest is deliverable 8.
SECTION_E_HEADING = "## E. Comparison and recommendation"
# Each listing is (file, its first line, its last line), both stripped. If the code moves, the
# line numbers in main.tex go stale and the listing shows the wrong lines, so these fail.
EXPECTED_LISTINGS = [
    ("src/underwriting/adapters/ollama_llm.py", "class OllamaLLM:", ").encode()"),
    (
        "src/underwriting/adapters/ollama_llm.py",
        "def complete(self, request: LLMRequest) -> LLMResponse:",
        ")",
    ),
    (
        "src/underwriting/cli.py",
        "def _ollama_backend(model: str, timeout_seconds: float, env: Mapping[str, str])"
        " -> LLMClient:",
        "return build_ollama_llm(env, timeout_seconds)",
    ),
    ("src/underwriting/cli.py", "BACKENDS: Mapping[str, LLMBuilder] = {", "}"),
]
SCANNED_SOURCES = [MAIN_TEX, DEPLOYMENT_MD]
# The Bedrock image digest from DEPLOYMENT.md section C: it holds a run of 12 digits.
DIGEST_WITH_TWELVE_DIGIT_RUN = (
    "sha256:493339a400e2aa7b6b49a071aa24c9e0cdfcb7464dc9ba8449e378667023272b"
)

DELIVERABLE_LABEL = re.compile(r"\\label\{deliverable:(\d+)\}")
INCLUDED_IMAGE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
LISTING = re.compile(r"\\lstinputlisting\[([^\]]*)\]\{([^}]+)\}")
EVIDENCE = re.compile(r"\\includegraphics|\\lstinputlisting")
# An AWS account id is 12 digits standing alone. The word boundaries skip digit runs inside
# image digests and hashes, which are hex and so have letters on either side.
ACCOUNT_ID = re.compile(r"\b\d{12}\b")
NATIONAL_ID = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
SECRET_KEY = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b")


def _labels(tex: str) -> list[str]:
    return DELIVERABLE_LABEL.findall(tex)


def _deliverable_body(tex: str, number: str) -> str:
    """The text from deliverable ``number``'s label up to the next deliverable label."""
    parts = DELIVERABLE_LABEL.split(tex)
    numbers = parts[1::2]
    return parts[2::2][numbers.index(number)]


def _listings(tex: str) -> list[tuple[str, str, str]]:
    """(file, first line, last line) of every ``\\lstinputlisting`` with firstline/lastline."""
    found: list[tuple[str, str, str]] = []
    for options, path in LISTING.findall(tex):
        settings = dict(item.split("=") for item in options.replace(" ", "").split(","))
        lines = (REPO_ROOT / path).read_text().splitlines()
        first, last = int(settings["firstline"]), int(settings["lastline"])
        found.append((path, lines[first - 1].strip(), lines[last - 1].strip()))
    return found


def _account_ids(text: str) -> list[str]:
    return ACCOUNT_ID.findall(text)


def _national_ids(text: str) -> list[str]:
    return NATIONAL_ID.findall(text)


def _secret_keys(text: str) -> list[str]:
    return SECRET_KEY.findall(text)


# ---------- deliverable order ----------
def test_report_numbers_deliverables_one_to_eight_in_brief_order() -> None:
    assert _labels(MAIN_TEX.read_text()) == BRIEF_ORDER


@pytest.mark.parametrize("number", SCREENSHOT_DELIVERABLES, ids=SCREENSHOT_DELIVERABLES)
def test_report_screenshot_deliverable_has_an_image_or_listing(number: str) -> None:
    body = _deliverable_body(MAIN_TEX.read_text(), number)

    assert EVIDENCE.search(body) is not None


def test_report_every_included_image_exists() -> None:
    images = INCLUDED_IMAGE.findall(MAIN_TEX.read_text())

    missing = [image for image in images if not (REPORT_DIR / image).is_file()]

    assert images != []
    assert missing == []


# ---------- code listings ----------
@pytest.mark.parametrize(
    "listing",
    EXPECTED_LISTINGS,
    ids=["ollama-adapter-payload", "ollama-adapter-complete", "cli-ollama-builder", "cli-backends"],
)
def test_report_code_listing_shows_the_intended_lines(listing: tuple[str, str, str]) -> None:
    assert listing in _listings(MAIN_TEX.read_text())


# ---------- deployment doc ----------
def test_deployment_doc_has_no_todo_left() -> None:
    assert "TODO" not in DEPLOYMENT_MD.read_text()


def test_deployment_doc_has_exactly_one_section_e_heading_to_split_at() -> None:
    lines = DEPLOYMENT_MD.read_text().splitlines()

    assert lines.count(SECTION_E_HEADING) == 1


# ---------- leak scanners ----------
def test_account_id_scanner_finds_an_account_id_in_an_arn() -> None:
    assert _account_ids("arn:aws:iam::123456789012:role/x") == ["123456789012"]


def test_account_id_scanner_ignores_digits_inside_a_hex_digest() -> None:
    assert _account_ids(DIGEST_WITH_TWELVE_DIGIT_RUN) == []


def test_national_id_scanner_finds_an_unmasked_national_id() -> None:
    assert _national_ids("national_id 123-45-6789") == ["123-45-6789"]


def test_secret_key_scanner_finds_an_api_key_and_an_access_key_id() -> None:
    text = "sk-proj-abcdefghijklmnopqrstuvwx and AKIAABCDEFGHIJKLMNOP"

    assert _secret_keys(text) == ["sk-proj-abcdefghijklmnopqrstuvwx", "AKIAABCDEFGHIJKLMNOP"]


# ---------- leaks in the report sources ----------
@pytest.mark.parametrize("source", SCANNED_SOURCES, ids=["main-tex", "deployment-md"])
def test_report_source_has_no_aws_account_id(source: Path) -> None:
    assert _account_ids(source.read_text()) == []


@pytest.mark.parametrize("source", SCANNED_SOURCES, ids=["main-tex", "deployment-md"])
def test_report_source_has_no_national_id(source: Path) -> None:
    assert _national_ids(source.read_text()) == []


@pytest.mark.parametrize("source", SCANNED_SOURCES, ids=["main-tex", "deployment-md"])
def test_report_source_has_no_secret_key(source: Path) -> None:
    assert _secret_keys(source.read_text()) == []
