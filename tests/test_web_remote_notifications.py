"""Ensure routine Web Companion lifecycle changes never create desktop toasts."""

from __future__ import annotations

import inspect

from ui.pages.web_remote import WebRemotePage


def test_web_companion_has_no_desktop_notification_signal():
    assert not hasattr(WebRemotePage, "notification_requested")


def test_web_companion_start_stop_and_pairing_handlers_do_not_emit_toasts():
    for method_name in (
        "_toggle_server",
        "start_server",
        "_on_server_started",
        "_on_server_start_failed",
        "_on_server_stopped",
        "_on_mobile_session_added",
        "_on_mobile_session_removed",
        "shutdown",
    ):
        source = inspect.getsource(getattr(WebRemotePage, method_name))
        assert "notification_requested" not in source
        assert "_notify_server_lifecycle" not in source
        assert "_suppress_notifications" not in source
