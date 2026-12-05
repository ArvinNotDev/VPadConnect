"""Regression tests for Web Companion lifecycle and pairing notifications."""

from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from ui.pages.web_remote import WebRemotePage


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _bare_page():
    page = WebRemotePage.__new__(WebRemotePage)
    QWidget.__init__(page)
    page._server_busy = True
    page._notify_server_lifecycle = False
    page._suppress_notifications = False
    page._auto_started_by_mobile = False
    page._mobile_sessions = {}
    page._status_changed = None
    page._set_running = lambda _running: None
    page._render_qr = lambda: None
    page._refresh_countdown = lambda: None
    page._notify_status_changed = lambda: None
    page._maybe_stop_auto_server = lambda: None
    return page


def test_manual_server_start_and_stop_emit_one_notification_each(qapp):
    page = _bare_page()
    received = []
    page.notification_requested.connect(lambda *payload: received.append(payload))

    page._notify_server_lifecycle = True
    page._on_server_started()
    assert received == [(
        "Web Companion is ready",
        "Secure Web Companion is running on port 8765.",
        "success",
    )]

    page._notify_server_lifecycle = True
    page._on_server_stopped()
    assert received[-1] == (
        "Web Companion stopped",
        "The secure Web Companion server has stopped accepting connections.",
        "info",
    )
    assert len(received) == 2
    page.close()


def test_automatic_server_lifecycle_stays_quiet(qapp):
    page = _bare_page()
    received = []
    page.notification_requested.connect(lambda *payload: received.append(payload))

    page._notify_server_lifecycle = False
    page._on_server_started()
    page._on_server_stopped()

    assert received == []
    page.close()


def test_mobile_pair_and_disconnect_emit_notifications_once(qapp):
    page = _bare_page()
    received = []
    page.notification_requested.connect(lambda *payload: received.append(payload))
    page.mobile_session_added.connect(lambda _session: None)
    page.mobile_session_removed.connect(lambda _session_id: None)

    session = {"session_id": "session-1", "name": "Android phone"}
    page._on_mobile_session_added(session)
    assert received == [(
        "Mobile companion connected",
        "Android phone is connected and ready to use.",
        "success",
    )]

    page.web_server = SimpleNamespace(
        controllers_page=SimpleNamespace(refresh_list=lambda: None),
        hotkey_page=SimpleNamespace(refresh_list=lambda: None),
    )
    page._on_mobile_session_removed(session)
    assert received[-1] == (
        "Mobile companion disconnected",
        "Android phone has disconnected.",
        "info",
    )
    assert len(received) == 2
    page.close()


def test_shutdown_suppresses_disconnect_notifications(qapp):
    page = _bare_page()
    received = []
    page.notification_requested.connect(lambda *payload: received.append(payload))
    page._suppress_notifications = True
    page._mobile_sessions = {
        "session-1": {"session_id": "session-1", "name": "Android phone"}
    }
    page.mobile_session_removed.connect(lambda _session_id: None)
    page.web_server = SimpleNamespace(
        controllers_page=SimpleNamespace(refresh_list=lambda: None),
        hotkey_page=SimpleNamespace(refresh_list=lambda: None),
    )

    page._on_mobile_session_removed(
        {"session_id": "session-1", "name": "Android phone"}
    )

    assert received == []
    page.close()
