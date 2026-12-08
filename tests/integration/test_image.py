"""Slow twins of tests/unit/test_dockerfile.py: the same rules checked on a built image.

Needs Docker and an image name in UW_IMAGE. Run with `make image-check` (CI runs it on the
image it builds, after planting a canary .env in the build context).
"""

import os
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

import pytest

IMAGE = os.environ.get("UW_IMAGE", "")
ROOT_USERS = {"", "root", "0"}
DOCKER_TIMEOUT_SECONDS = 120

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not IMAGE, reason="UW_IMAGE not set"),
]


def _docker(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=DOCKER_TIMEOUT_SECONDS,
    )


def _image_paths(image: str, tar_path: Path) -> list[str]:
    """Every path in the image's filesystem, read from `docker export` without running it."""
    container = subprocess.run(
        ["docker", "create", image],
        capture_output=True,
        text=True,
        check=True,
        timeout=DOCKER_TIMEOUT_SECONDS,
    ).stdout.strip()
    try:
        _docker("export", "--output", str(tar_path), container).check_returncode()
    finally:
        _docker("rm", container)
    with tarfile.open(tar_path) as archive:
        return archive.getnames()


def _env_files(paths: list[str]) -> list[str]:
    return [path for path in paths if PurePosixPath(path).name == ".env"]


def _configured_user(image: str) -> str:
    """The image's default user, without any `:group`; empty means root."""
    inspected = _docker("image", "inspect", "--format", "{{.Config.User}}", image)
    inspected.check_returncode()
    return inspected.stdout.strip().partition(":")[0]


# ---------- secrets ----------
def test_image_build_excludes_env_file(tmp_path: Path) -> None:
    paths = _image_paths(IMAGE, tmp_path / "image.tar")

    assert _env_files(paths) == []


# ---------- user ----------
def test_image_default_user_is_not_root() -> None:
    assert _configured_user(IMAGE) not in ROOT_USERS


# ---------- read-only root filesystem ----------
def test_image_help_exits_zero_on_read_only_root_filesystem() -> None:
    result = _docker("run", "--rm", "--read-only", IMAGE, "--help")

    assert result.returncode == 0
