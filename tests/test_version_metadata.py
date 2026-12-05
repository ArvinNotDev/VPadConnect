"""Keep desktop, Android, and Vita candidate version metadata aligned."""

from __future__ import annotations

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_desktop_and_windows_installer_versions_match():
    desktop = _read("core/version.py")
    installer = _read("installer/VPadConnect.iss")

    assert re.search(r'^VERSION = "0\.3\.0"$', desktop, re.MULTILINE)
    assert '#define ProductVersion "0.3.0"' in installer
    assert '#define ProductFileVersion "0.3.0.0"' in installer


def test_android_version_and_monotonic_build_number():
    pubspec = _read("mobile_app/pubspec.yaml")
    assert re.search(r"^version: 0\.3\.0\+8$", pubspec, re.MULTILINE)


def test_vita_displays_semver_and_uses_supported_package_app_version():
    cmake = _read("vita_client/CMakeLists.txt")
    source = _read("vita_client/src/main.cpp")
    livearea = _read("vita_client/sce_sys/livearea/contents/template.xml")

    assert 'set(VPADCONNECT_VERSION "0.3.0")' in cmake
    assert 'set(VITA_VERSION "00.30")' in cmake
    assert r'\${VPADCONNECT_VERSION}' not in cmake
    assert '${VPADCONNECT_VERSION}' in cmake
    assert 'VPADCONNECT_VERSION' in source
    assert 'VPadConnect Vita v0.3.0 - native controller and touchpad' in livearea


def test_candidate_changelog_is_explicitly_unreleased():
    changelog = _read("CHANGELOG.md")
    assert "## [0.3.0] — Candidate build (unreleased)" in changelog
    assert "not a published release" in " ".join(changelog.split())
