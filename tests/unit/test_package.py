"""The package installs and imports, which is what the `uw` entry point and the image rely on."""

import importlib


def test_underwriting_package_when_installed_is_importable() -> None:
    module = importlib.import_module("underwriting")

    assert module.__name__ == "underwriting"
