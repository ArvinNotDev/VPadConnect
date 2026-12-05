"""Regression tests for the Windows source-run notification identity."""

from __future__ import annotations

import sys
from pathlib import Path

from core import windows_app_identity
from core.windows_notifications import WindowsNotificationService


def _source_checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    (root / "core").mkdir(parents=True)
    (root / "ui" / "assets").mkdir(parents=True)
    (root / "main.py").write_text("# test entry point\n", encoding="utf-8")
    (root / "ui" / "assets" / "vpadconnect-icon.ico").write_bytes(b"icon")
    module_path = root / "core" / "windows_app_identity.py"
    module_path.write_text("", encoding="utf-8")
    return module_path


def test_source_shortcut_uses_production_name_and_removes_legacy_suffix(
    monkeypatch, tmp_path
):
    module_path = _source_checkout(tmp_path)
    monkeypatch.setattr(windows_app_identity, "__file__", str(module_path))
    monkeypatch.setattr(windows_app_identity.sys, "platform", "win32")
    monkeypatch.setattr(windows_app_identity.sys, "frozen", False, raising=False)

    roaming = tmp_path / "Roaming"
    program_data = tmp_path / "ProgramData"
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("PROGRAMDATA", str(program_data))
    user_programs = (
        roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    )
    user_programs.mkdir(parents=True)
    legacy = user_programs / "VPadConnect (Development).lnk"
    legacy.write_bytes(b"old shortcut")

    captured = {}

    def fake_write_shell_link(**kwargs):
        captured.update(kwargs)
        kwargs["shortcut_path"].write_bytes(b"new shortcut")
        return True

    monkeypatch.setattr(
        windows_app_identity, "_write_shell_link", fake_write_shell_link
    )

    assert windows_app_identity.ensure_source_notification_shortcut() is True
    assert captured["shortcut_path"].name == "VPadConnect.lnk"
    assert "(Development)" not in captured["shortcut_path"].name
    assert captured["working_directory"] == module_path.parents[1]
    assert captured["target_path"] == Path(sys.executable).resolve()
    assert captured["shortcut_path"].is_file()
    assert not legacy.exists()
    assert (
        windows_app_identity.APP_USER_MODEL_ID
        == WindowsNotificationService.APP_USER_MODEL_ID
    )


def test_existing_installer_shortcut_is_reused_without_duplicate(monkeypatch, tmp_path):
    module_path = _source_checkout(tmp_path)
    monkeypatch.setattr(windows_app_identity, "__file__", str(module_path))
    monkeypatch.setattr(windows_app_identity.sys, "platform", "win32")
    monkeypatch.setattr(windows_app_identity.sys, "frozen", False, raising=False)

    roaming = tmp_path / "Roaming"
    program_data = tmp_path / "ProgramData"
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("PROGRAMDATA", str(program_data))
    common_shortcut = (
        program_data / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        / "VPadConnect.lnk"
    )
    common_shortcut.parent.mkdir(parents=True)
    common_shortcut.write_bytes(b"installer shortcut")
    legacy = (
        roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        / "VPadConnect (Development).lnk"
    )
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"legacy source shortcut")

    def unexpected_write(**_kwargs):
        raise AssertionError("An installed shortcut should be reused")

    monkeypatch.setattr(
        windows_app_identity, "_write_shell_link", unexpected_write
    )

    assert windows_app_identity.ensure_source_notification_shortcut() is True
    assert common_shortcut.is_file()
    assert not legacy.exists()
    assert not (
        roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        / "VPadConnect.lnk"
    ).exists()


def test_source_shortcut_is_not_created_for_frozen_or_non_windows_runs(monkeypatch):
    def unexpected_write(**_kwargs):
        raise AssertionError("No source shortcut should be created in this mode")

    monkeypatch.setattr(
        windows_app_identity, "_write_shell_link", unexpected_write
    )
    monkeypatch.setattr(windows_app_identity.sys, "platform", "linux")
    monkeypatch.setattr(windows_app_identity.sys, "frozen", False, raising=False)
    assert windows_app_identity.ensure_source_notification_shortcut() is False

    monkeypatch.setattr(windows_app_identity.sys, "platform", "win32")
    monkeypatch.setattr(windows_app_identity.sys, "frozen", True, raising=False)
    assert windows_app_identity.ensure_source_notification_shortcut() is False
