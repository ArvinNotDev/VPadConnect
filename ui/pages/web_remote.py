"""Desktop controls for the secure, browser-based companion server."""
from __future__ import annotations

import io
import json
import threading
import time

import qrcode
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QUrl
from PySide6.QtGui import QPixmap, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.web_remote import WebRemoteServer
from core.utils.paths import data_path
from core.vigem import VIGEMBUS_RELEASES_URL, is_vigem_installed
from ui.animations import AnimatedDialog
from ui.i18n import apply_translations, current_language, tr


class _WebRemoteSignals(QObject):
    started = Signal()
    start_failed = Signal(str)
    stopped = Signal()
    mapper_added = Signal(object)
    session_added = Signal(object)
    session_removed = Signal(object)
    transfer_request_received = Signal(object)


class WebRemotePage(QWidget):
    """Start/stop the HTTPS browser companion and display short-lived pairing credentials."""

    FIXED_PORT = 8765
    vigem_recheck_requested = Signal()
    server_state_changed = Signal(bool, str)
    mobile_session_added = Signal(object)
    mobile_session_removed = Signal(str)
    transfer_request_received = Signal(object)

    def __init__(
        self, settings, controllers_page, hotkey_page, status_changed=None, *,
        vigem_available: bool | None = None, parent=None,
    ):
        super().__init__(parent)
        self._language = settings.get_ui_language() if hasattr(settings, "get_ui_language") else current_language()
        self._vigem_available = (
            is_vigem_installed() if vigem_available is None else bool(vigem_available)
        )
        self.setObjectName("webCompanionPage")
        self._status_changed = status_changed
        self._last_client_count = -1
        self._last_clients = ()
        self._server_busy = False
        self._mobile_sessions: dict[str, dict] = {}
        self._mobile_pairing_flows = 0
        self._auto_started_by_mobile = False
        self._signals = _WebRemoteSignals(self)
        self._signals.started.connect(self._on_server_started)
        self._signals.start_failed.connect(self._on_server_start_failed)
        self._signals.stopped.connect(self._on_server_stopped)
        self._signals.mapper_added.connect(self._register_mapper)
        self._signals.session_added.connect(self._on_mobile_session_added)
        self._signals.session_removed.connect(self._on_mobile_session_removed)
        self._signals.transfer_request_received.connect(self.transfer_request_received.emit)
        self.web_server = WebRemoteServer(
            settings,
            controllers_page,
            hotkey_page,
            mapper_added=self._signals.mapper_added.emit,
            session_added=self._signals.session_added.emit,
            session_removed=self._signals.session_removed.emit,
            transfer_request_received=self._signals.transfer_request_received.emit,
            port=self.FIXED_PORT,
        )
        self._build_ui()
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(700)
        self._refresh_timer.timeout.connect(self._refresh_countdown)
        self._refresh_timer.start()
        self._set_running(False)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 6, 16, 8)
        root.setSpacing(8)

        intro = QFrame()
        intro.setObjectName("webHero")
        intro_layout = QVBoxLayout(intro)
        intro_layout.setContentsMargins(16, 6, 16, 6)
        intro_layout.setSpacing(3)
        eyebrow = QLabel("VPADCONNECT")
        eyebrow.setObjectName("webEyebrow")
        title = QLabel("Web Companion")
        title.setObjectName("webTitle")
        description = QLabel("Turn a phone, tablet, or another PC into a controller.")
        description.setObjectName("webMuted")
        intro_layout.addWidget(eyebrow)
        intro_layout.addWidget(title)
        intro_layout.addWidget(description)
        root.addWidget(intro)

        # The browser gamepad needs ViGEmBus, but mouse and PC Remote do not.
        self.vigem_notice = QFrame()
        self.vigem_notice.setObjectName("webVigemNotice")
        notice_layout = QHBoxLayout(self.vigem_notice)
        notice_layout.setContentsMargins(12, 9, 12, 9)
        notice_layout.setSpacing(10)
        notice_copy = QVBoxLayout()
        notice_copy.setSpacing(3)
        self.vigem_notice_title = QLabel("Virtual gamepad unavailable")
        self.vigem_notice_title.setObjectName("webVigemNoticeTitle")
        self.vigem_notice_detail = QLabel(
            "Install ViGEmBus on this Windows PC to enable virtual Xbox/XInput output. "
            "Touch mouse and PC Remote stay available without it."
        )
        self.vigem_notice_detail.setObjectName("webVigemNoticeDetail")
        self.vigem_notice_detail.setWordWrap(True)
        notice_copy.addWidget(self.vigem_notice_title)
        notice_copy.addWidget(self.vigem_notice_detail)
        notice_layout.addLayout(notice_copy, 1)
        self.vigem_install_button = QPushButton("Install ViGEmBus ↗")
        self.vigem_install_button.setObjectName("webVigemInstall")
        self.vigem_install_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(VIGEMBUS_RELEASES_URL))
        )
        notice_layout.addWidget(self.vigem_install_button)
        self.vigem_recheck_button = QPushButton("Recheck")
        self.vigem_recheck_button.setObjectName("webVigemRecheck")
        self.vigem_recheck_button.clicked.connect(self.vigem_recheck_requested.emit)
        notice_layout.addWidget(self.vigem_recheck_button)
        root.addWidget(self.vigem_notice)

        setup = QFrame()
        setup.setObjectName("webCard")
        setup_layout = QGridLayout(setup)
        setup_layout.setContentsMargins(12, 6, 12, 6)
        setup_layout.setHorizontalSpacing(12)
        setup_layout.setVerticalSpacing(6)
        setup_layout.setColumnStretch(1, 1)

        status_caption = QLabel("STATUS")
        status_caption.setObjectName("webCaption")
        self.status_badge = QLabel("●  STOPPED")
        self.status_badge.setObjectName("webStatusStopped")
        setup_layout.addWidget(status_caption, 0, 0)
        setup_layout.addWidget(self.status_badge, 0, 1)

        url_caption = QLabel("BROWSER URL")
        url_caption.setObjectName("webCaption")
        self.url_label = QLabel("Start the server to get the URL.")
        self.url_label.setObjectName("webUrl")
        self.url_label.setWordWrap(True)
        self.url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        fingerprint_caption = QLabel("TLS FINGERPRINT")
        fingerprint_caption.setObjectName("webCaption")
        self.fingerprint_label = QLabel("—")
        self.fingerprint_label.setObjectName("webFingerprint")
        self.fingerprint_label.setWordWrap(True)
        self.fingerprint_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_button = QPushButton("Copy URL")
        self.copy_button.setObjectName("webCopyButton")
        self.copy_button.setFixedSize(96, 32)
        self.copy_button.setToolTip("Copy the pairing link")
        self.copy_button.clicked.connect(self._copy_url)
        setup_layout.addWidget(url_caption, 1, 0)
        setup_layout.addWidget(self.url_label, 1, 1)
        setup_layout.addWidget(self.copy_button, 1, 2)
        setup_layout.addWidget(fingerprint_caption, 2, 0)
        setup_layout.addWidget(self.fingerprint_label, 2, 1, 1, 2)

        self.start_button = QPushButton("Start Web Server")
        self.start_button.setObjectName("webStartButton")
        self.start_button.setMinimumHeight(36)
        self.start_button.clicked.connect(self._toggle_server)
        setup_layout.addWidget(self.start_button, 3, 0, 1, 3)

        self.transfer_folder_button = QPushButton("Open PC-to-phone transfer folder")
        self.transfer_folder_button.setObjectName("webCopyButton")
        self.transfer_folder_button.setMinimumHeight(32)
        self.transfer_folder_button.setToolTip(
            "Place files here to make them available in the Android companion."
        )
        self.transfer_folder_button.clicked.connect(self._open_transfer_folder)
        setup_layout.addWidget(self.transfer_folder_button, 4, 0, 1, 3)
        root.addWidget(setup)

        pairing = QFrame()
        pairing.setObjectName("webPairingCard")
        self.pairing_card = pairing
        pairing_layout = QHBoxLayout(pairing)
        pairing_layout.setContentsMargins(12, 6, 12, 6)
        pairing_layout.setSpacing(14)

        qr_column = QVBoxLayout()
        qr_column.setSpacing(6)
        qr_title = QLabel("Scan to connect")
        qr_title.setObjectName("webSectionTitle")
        self.qr_image = QLabel("QR appears after startup")
        self.qr_image.setObjectName("webQrImage")
        self.qr_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_image.setFixedSize(160, 160)
        qr_column.addWidget(qr_title)
        qr_column.addWidget(self.qr_image, 0, Qt.AlignmentFlag.AlignLeft)
        pairing_layout.addLayout(qr_column, 0)

        code_column = QVBoxLayout()
        code_column.setSpacing(6)
        code_title = QLabel("Pairing code")
        code_title.setObjectName("webSectionTitle")
        self.code_label = QLabel("— — — — — —")
        self.code_label.setObjectName("webPairCode")
        self.code_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.expiry_label = QLabel("Start the server to create a code.")
        self.expiry_label.setObjectName("webMuted")
        self.rotate_button = QPushButton("New code")
        self.rotate_button.setMinimumHeight(34)
        self.rotate_button.clicked.connect(self._rotate_code)
        clients_title = QLabel("CONNECTED BROWSERS · 0")
        clients_title.setObjectName("webCaption")
        self.client_list_header = clients_title
        self.client_list = QListWidget()
        self.client_list.setObjectName("webClientsList")
        self.client_list.setMinimumHeight(48)
        self.client_list.setMaximumHeight(60)
        self.client_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.trusted_devices_button = QPushButton("Manage trusted mobile devices")
        self.trusted_devices_button.clicked.connect(self._manage_trusted_devices)
        code_column.addWidget(code_title)
        code_column.addWidget(self.code_label)
        code_column.addWidget(self.expiry_label)
        code_column.addWidget(self.rotate_button)
        code_column.addSpacing(2)
        code_column.addWidget(clients_title)
        code_column.addWidget(self.client_list, 1)
        code_column.addWidget(self.trusted_devices_button)
        pairing_layout.addLayout(code_column, 1)
        root.addWidget(pairing)


        self.apply_theme()

        self._set_vigem_available(self._vigem_available)

    def apply_theme(self, theme_name: str | None = None) -> None:
        app = QApplication.instance()
        theme = theme_name or (
            app.property("vpadTheme") if app is not None else "dark"
        )
        light = theme == "light"
        border = "#d4dfed" if light else "#2b3b53"
        card = "#ffffff" if light else "#121c2b"
        text = "#263650" if light else "#eaf1ff"
        muted = "#64758f" if light else "#a5b4cb"
        caption = "#536985" if light else "#8296b4"
        section = "#344b68" if light else "#f0f4ff"
        eyebrow = "#315f9b" if light else "#91b3ff"
        url = "#245f9d" if light else "#85bcff"
        fingerprint = "#526782" if light else "#879ab7"
        code = "#285f9e" if light else "#8ab8ff"
        list_bg = "#f1f5fb" if light else "#0d1623"
        list_text = "#3e5574" if light else "#c9d6e9"
        button_bg = "#e7eef8" if light else "#1a2940"
        button_text = "#344c6b" if light else "#eef4ff"
        button_border = "#cbd8e8" if light else "#354964"
        button_hover = "#dbe9f8" if light else "#263d5e"
        disabled_bg = "#edf1f6" if light else "#202633"
        disabled_text = "#8795a9" if light else "#667790"
        vigem_bg = "#fff5e6" if light else "#2a2119"
        vigem_border = "#e7c991" if light else "#806239"
        vigem_title = "#86531b" if light else "#ffd49a"
        vigem_detail = "#715c3d" if light else "#d8c5aa"
        vigem_button_bg = "#865819" if light else "#77501e"
        vigem_button_border = "#bc8c43" if light else "#ae7a37"
        vigem_recheck_bg = "#f1e7d5" if light else "#1b283a"
        self.setStyleSheet(f"""
            QWidget#webCompanionPage {{ background:transparent; }}
            QFrame#webHero {{
                border:1px solid {border}; border-radius:15px;
                background:{'#e9f1fc' if light else 'qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #172841,stop:1 #211a3b)'};
            }}
            QFrame#webCard, QFrame#webPairingCard {{
                border:1px solid {border}; border-radius:13px; background:{card};
            }}
            QFrame#webPairingCard:disabled {{
                border-color:{'#e1e7f0' if light else '#292f3a'};
                background:{'#f2f5fa' if light else '#1a202b'};
            }}
            QLabel {{ background:transparent; color:{text}; }}
            QLabel#webEyebrow {{ color:{eyebrow}; font-size:9px; font-weight:800; letter-spacing:2px; }}
            QLabel#webTitle {{ color:{text}; font-size:21px; font-weight:800; }}
            QLabel#webMuted {{ color:{muted}; font-size:11px; }}
            QLabel#webCaption {{ color:{caption}; font-size:9px; font-weight:800; }}
            QLabel#webSectionTitle {{ color:{section}; font-size:14px; font-weight:750; }}
            QLabel#webUrl {{ color:{url}; font-size:12px; font-weight:700; }}
            QLabel#webFingerprint {{ color:{fingerprint}; font-family:Consolas; font-size:9px; }}
            QLabel#webStatusStopped {{ color:#b43a4c; font-size:11px; font-weight:800; }}
            QLabel#webStatusRunning {{ color:#16835d; font-size:11px; font-weight:800; }}
            QLabel#webPairCode {{ color:{code}; font-family:Consolas; font-size:23px; font-weight:900; letter-spacing:3px; }}
            QLabel#webQrImage {{ padding:6px; color:#637996; background:#ffffff; border-radius:10px; }}
            QListWidget#webClientsList {{
                background:{list_bg}; border:1px solid {border};
                border-radius:8px; padding:3px; color:{list_text};
            }}
            QListWidget#webClientsList::item {{ padding:4px 6px; border-radius:5px; }}
            QListWidget#webClientsList::item:selected {{ background:{'#d6e6fa' if light else '#2a4165'}; color:{text}; }}
            QWidget:disabled {{ color:{disabled_text}; }}
            QPushButton {{
                border:1px solid {button_border}; border-radius:8px; padding:7px 11px;
                color:{button_text}; background:{button_bg}; font-weight:650;
            }}
            QPushButton:hover:enabled {{ background:{button_hover}; }}
            QPushButton:disabled {{
                color:{disabled_text}; background:{disabled_bg}; border-color:{border};
            }}
            QPushButton#webStartButton {{ background:#17845d; border-color:#35b987; color:white; font-weight:800; }}
            QPushButton#webStartButton:hover:enabled {{ background:#1ca370; }}
            QPushButton#webStartButton[running="true"] {{ background:#bd394b; border-color:#e65a6a; }}
            QPushButton#webStartButton[running="true"]:hover:enabled {{ background:#d34859; }}
            QPushButton#webCopyButton {{ padding:4px 8px; font-size:11px; }}
            QFrame#webVigemNotice {{
                border:1px solid {vigem_border}; border-radius:12px; background:{vigem_bg};
            }}
            QLabel#webVigemNoticeTitle {{ color:{vigem_title}; font-size:12px; font-weight:800; }}
            QLabel#webVigemNoticeDetail {{ color:{vigem_detail}; font-size:11px; }}
            QPushButton#webVigemInstall {{
                background:{vigem_button_bg}; border-color:{vigem_button_border};
                color:#fff3df; font-weight:800;
            }}
            QPushButton#webVigemInstall:hover:enabled {{ background:{'#9a6927' if light else '#8b612a'}; }}
            QPushButton#webVigemRecheck {{ background:{vigem_recheck_bg}; }}
        """)

    def set_vigem_available(self, available: bool) -> None:
        self._vigem_available = bool(available)
        self._set_vigem_available(self._vigem_available)

    def _set_vigem_available(self, available: bool) -> None:
        self.vigem_notice.setVisible(not bool(available))

    def _manage_trusted_devices(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Trusted mobile devices")
        dialog.setMinimumWidth(440)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(
            "These devices can reconnect to this PC. Revoking a device also disconnects any active session."
        ))
        devices = QListWidget(dialog)
        status = QLabel()
        revoke_button = QPushButton("Revoke selected device")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(devices, 1)
        layout.addWidget(status)
        layout.addWidget(revoke_button)
        layout.addWidget(buttons)

        def refresh() -> None:
            devices.clear()
            for item in self.web_server.trusted_devices_snapshot():
                state = "Connected" if item["connected"] else "Not connected"
                row = QListWidgetItem(
                    f"{item['name']} · {state} · ID {item['device_id'][:8]}"
                )
                row.setData(Qt.ItemDataRole.UserRole, item["device_id"])
                devices.addItem(row)
            revoke_button.setEnabled(devices.count() > 0)
            if devices.count() == 0:
                status.setText(tr("No trusted mobile devices are saved on this PC.", self._language))

        def revoke() -> None:
            row = devices.currentItem()
            if row is None:
                return
            device_id = row.data(Qt.ItemDataRole.UserRole)
            answer = QMessageBox.question(
                dialog,
                tr("Revoke mobile device", self._language),
                tr("Revoke trust for {device}? Any active session will be disconnected.", self._language).format(device=row.text()),
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                removed = self.web_server.revoke_trusted_device(device_id)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(dialog, tr("Could not revoke device", self._language), str(exc))
                return
            if not removed:
                status.setText(tr("That trust entry no longer exists.", self._language))
            else:
                status.setText(tr("Device trust was revoked on this PC.", self._language))
            refresh()

        devices.currentRowChanged.connect(
            lambda _row: revoke_button.setEnabled(devices.currentItem() is not None)
        )
        revoke_button.clicked.connect(revoke)
        refresh()
        dialog.exec()

    def apply_language(self, language: str | None = None) -> None:
        """Refresh static and live Web Companion labels after a language change."""
        self._language = language or current_language()
        apply_translations(self, self._language)
        self._set_running(self.web_server.running)
        if self.web_server.running:
            self._refresh_countdown()

    def _toggle_server(self) -> None:
        if self._server_busy:
            return
        if self.web_server.running:
            self._server_busy = True
            self.start_button.setEnabled(False)
            self.start_button.setText(tr("Stopping…", self._language))
            target = self._stop_server_worker
        else:
            self.start_server(request_firewall_consent=True)
            return
        self._server_worker = threading.Thread(target=target, name="VPadConnectWebSetup", daemon=True)
        self._server_worker.start()

    def start_server(self, *, request_firewall_consent: bool = False) -> None:
        """Start the existing HTTPS control server, including for app startup."""
        if self._server_busy or self.web_server.running:
            return
        self._server_busy = True
        self.start_button.setEnabled(False)
        self.start_button.setText(tr("Starting…", self._language))
        self._server_worker = threading.Thread(
            target=self._start_server_worker,
            kwargs={"request_firewall_consent": request_firewall_consent},
            name="VPadConnectWebSetup",
            daemon=True,
        )
        self._server_worker.start()

    def _start_server_worker(self, *, request_firewall_consent: bool = False) -> None:
        try:
            self.web_server.start(
                request_firewall_consent=request_firewall_consent,
            )
        except Exception as exc:
            self._signals.start_failed.emit(str(exc))
        else:
            self._signals.started.emit()

    def _stop_server_worker(self) -> None:
        try:
            self.web_server.stop()
        finally:
            self._signals.stopped.emit()

    def _on_server_started(self) -> None:
        self._server_busy = False
        self._set_running(True)
        self._render_qr()
        self._refresh_countdown()
        self.server_state_changed.emit(True, "")
        self._notify_status_changed()
        self._maybe_stop_auto_server()

    def _on_server_start_failed(self, message: str) -> None:
        self._server_busy = False
        self._auto_started_by_mobile = False
        self._set_running(False)
        self.server_state_changed.emit(False, message)
        if self.isVisible():
            QMessageBox.critical(
                self, tr("Could not start Web Companion", self._language),
                tr("Could not start the local server on port {port}.\n\n{message}", self._language).format(port=self.FIXED_PORT, message=message),
            )

    def _on_server_stopped(self) -> None:
        self._server_busy = False
        self._set_running(False)
        self.server_state_changed.emit(False, "")
        self._notify_status_changed()

    def _set_running(self, running: bool) -> None:
        self.status_badge.setText(tr("●  RUNNING" if running else "●  STOPPED", self._language))
        self.status_badge.setObjectName("webStatusRunning" if running else "webStatusStopped")
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)
        self.start_button.setText(tr("Stop Web Server" if running else "Start Web Server", self._language))
        self.start_button.setProperty("running", running)
        self.start_button.setEnabled(not self._server_busy)
        self.start_button.style().unpolish(self.start_button)
        self.start_button.style().polish(self.start_button)
        self.pairing_card.setEnabled(running)
        self.copy_button.setEnabled(running)
        self.client_list.setEnabled(running)
        if running:
            self.url_label.setText(self.web_server.local_url)
            self.fingerprint_label.setText(self.web_server.fingerprint)
        else:
            self.url_label.setText(tr("Start the server to get the URL.", self._language))
            self.fingerprint_label.setText("—")
            self.client_list_header.setText(tr("CONNECTED BROWSERS · 0", self._language))
            self.qr_image.clear()
            self.qr_image.setText(tr("QR appears after startup", self._language))
            self.code_label.setText("— — — — — —")
            self.expiry_label.setText(tr("Start the server to create a code.", self._language))
            self.client_list.clear()
            self._last_clients = ()
            self._last_client_count = 0

    def _render_qr(self) -> None:
        if not self.web_server.running:
            return
        try:
            qr = qrcode.QRCode(
                version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=7, border=3,
            )
            qr.add_data(self.web_server.pairing_url())
            qr.make(fit=True)
            image = qr.make_image(fill_color="#07111f", back_color="#ffffff")
            stream = io.BytesIO()
            image.save(stream, format="PNG")
            pixmap = QPixmap()
            pixmap.loadFromData(stream.getvalue(), "PNG")
            if pixmap.isNull():
                raise RuntimeError("Could not render the QR image.")
            self.qr_image.setPixmap(pixmap.scaled(
                self.qr_image.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
            self.qr_image.setText("")
            self.code_label.setText(self.web_server.pairing_code)
            self.url_label.setText(self.web_server.local_url)
        except Exception as exc:
            self.qr_image.setText(tr("QR unavailable", self._language))
            QMessageBox.warning(self, "Pairing QR", str(exc))

    def _rotate_code(self) -> None:
        if not self.web_server.running:
            return
        self.web_server.rotate_pairing_code()
        self._render_qr()
        self._refresh_countdown()

    def _refresh_countdown(self) -> None:
        if not self.web_server.running:
            return
        import time
        sessions = self.web_server.sessions_snapshot()
        names = tuple(sorted(
            (
                f"{item.get('name', 'Mobile Device')} · {item['phone_battery_percent']}%"
                f"{' ⚡' if item.get('phone_charging') else ''}"
                if type(item.get("phone_battery_percent")) is int
                else str(item.get("name") or "Mobile Device")
            )
            for item in sessions
        ))
        count = len(names)
        self.client_list_header.setText(tr("CONNECTED BROWSERS · {count}", self._language).format(count=count))
        if names != self._last_clients:
            self._last_clients = names
            self.client_list.clear()
            for name in names:
                QListWidgetItem(name, self.client_list)
        if count != self._last_client_count:
            self._last_client_count = count
            self._notify_status_changed()
        remaining = max(0, int(self.web_server.pairing_deadline - time.monotonic()))
        self.expiry_label.setText(
            tr("Expires in {time}", self._language).format(time=f"{remaining // 60}:{remaining % 60:02d}")
            if remaining else tr("Code expired — generate a new one", self._language)
        )

    def _open_transfer_folder(self) -> None:
        folder = data_path("remote_transfers", "shared")
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            QMessageBox.warning(
                self,
                "Transfer folder unavailable",
                "VPadConnect could not create the shared transfer folder.",
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve()))):
            QMessageBox.warning(
                self,
                "Could not open folder",
                "Windows could not open the shared transfer folder.",
            )

    def _copy_url(self) -> None:
        if not self.web_server.running:
            return
        QApplication.clipboard().setText(self.web_server.pairing_url())
        self.copy_button.setText(tr("Copied", self._language))
        QTimer.singleShot(
            1400,
            lambda: self.copy_button.setText(tr("Copy URL", self._language)) if self.web_server.running else None,
        )

    def _edit_permissions(self, session_id: str, parent=None) -> None:
        session_id = str(session_id or "")
        current = self.web_server.get_session_permissions(session_id)
        if current is None:
            QMessageBox.information(
                parent or self,
                tr("Device disconnected", self._language),
                tr("This remote companion is no longer connected.", self._language),
            )
            return

        session = self._mobile_sessions.get(session_id, {})
        device_name = str(session.get("name") or "Mobile Companion")
        dialog = AnimatedDialog(parent or self)
        dialog.setObjectName("remotePermissionsDialog")
        dialog.setWindowTitle(tr("Remote permissions · {device_name}", self._language).format(device_name=device_name))
        dialog.setModal(True)
        dialog.setMinimumWidth(360)
        app = QApplication.instance()
        light = bool(app is not None and app.property("vpadTheme") == "light")
        dialog_text = "#263650" if light else "#eaf1ff"
        dialog_muted = "#64758b" if light else "#91a2bc"
        dialog.setStyleSheet(f"""
            QDialog#remotePermissionsDialog {{ background:{'#f3f6fc' if light else '#111c2c'}; }}
            QLabel {{ color:{dialog_text}; background:transparent; }}
            QCheckBox {{ color:{dialog_text}; spacing:8px; padding:4px; }}
            QPushButton {{
                color:{'#344c6b' if light else '#eaf1ff'};
                background:{'#e7eef8' if light else '#1b2b42'};
                border:1px solid {'#cbd8e8' if light else '#354964'};
                border-radius:8px; padding:7px 12px;
            }}
            QPushButton:hover:enabled {{
                background:{'#dbe9f8' if light else '#263d5e'};
            }}
        """)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(9)

        title = QLabel(f"Permissions for {device_name}")
        title.setStyleSheet(f"font-size:16px; font-weight:750; color:{dialog_text};")
        title.setWordWrap(True)
        layout.addWidget(title)
        description = QLabel(
            "These permissions apply only to this connected device. "
            "Other mobile companions keep their own settings."
        )
        description.setWordWrap(True)
        description.setStyleSheet(f"color:{dialog_muted}; font-size:11px;")
        layout.addWidget(description)

        checks = {}
        for key, label in (
            ("keyboard", "Keyboard and text"),
            ("media", "Media and volume"),
            ("clipboard", "Clipboard"),
            ("app_launch", "Approved app shortcuts"),
            ("presentation", "Presentation controls"),
            ("power", "Power actions"),
            ("clipboard_sync", "Automatic clipboard synchronization"),
            ("notifications", "Phone notification mirroring"),
            ("phone_status", "Phone battery status"),
            ("file_transfer", "Secure file transfer"),
        ):
            check = QCheckBox(label)
            check.setChecked(bool(current.get(key, False)))
            checks[key] = check
            layout.addWidget(check)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        device_id = str(session.get("device_id") or "")
        if len(device_id) == 32 and all(char in "0123456789abcdef" for char in device_id):
            incoming_folder = data_path("remote_transfers", device_id)
            incoming_folder.mkdir(parents=True, exist_ok=True)
            open_received_button = buttons.addButton(
                "Open phone uploads folder",
                QDialogButtonBox.ButtonRole.ActionRole,
            )
            open_received_button.clicked.connect(
                lambda: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(incoming_folder.resolve()))
                )
            )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = {key: check.isChecked() for key, check in checks.items()}
        if not self.web_server.set_session_permissions(session_id, updated):
            QMessageBox.warning(
                parent or self,
                "Device disconnected",
                "Could not save these permissions. Confirm the device is still connected and try again.",
            )

    def open_session_permissions_dialog(self, session_id: str, parent=None) -> None:
        """Open the permission editor for exactly one connected mobile companion."""
        self._edit_permissions(session_id, parent)

    def _register_mapper(self, instance) -> None:
        self.web_server.controllers_page.add_x360_instance(instance)
        self.web_server.hotkey_page.add_x360_instance(instance)

    def _on_mobile_session_added(self, session: dict) -> None:
        session_id = str(session.get("session_id") or "")
        if not session_id:
            return
        self._mobile_sessions[session_id] = dict(session)
        self.mobile_session_added.emit(dict(session))
        self._notify_status_changed()

    def _on_mobile_session_removed(self, session: dict) -> None:
        session_id = str(session.get("session_id") or "")
        if session_id:
            self._mobile_sessions.pop(session_id, None)
            self.mobile_session_removed.emit(session_id)
        try:
            self.web_server.controllers_page.refresh_list()
        except Exception:
            pass
        try:
            self.web_server.hotkey_page.refresh_list()
        except Exception:
            pass
        self._notify_status_changed()
        self._maybe_stop_auto_server()

    def sessions_snapshot(self) -> list[dict]:
        try:
            return self.web_server.sessions_snapshot()
        except Exception:
            return [dict(session) for session in self._mobile_sessions.values()]

    def begin_mobile_pairing_flow(self) -> bool:
        """Register an active pairing dialog and ensure the HTTPS server is running."""
        self._mobile_pairing_flows += 1
        if self.web_server.running:
            if (
                not self.web_server.pairing_code
                or time.monotonic() >= self.web_server.pairing_deadline
            ):
                self.web_server.rotate_pairing_code()
            return True
        if not self._server_busy:
            self._auto_started_by_mobile = True
        self.ensure_server_running()
        return False

    def ensure_server_running(self) -> bool:
        """Start the embedded server if needed; return whether it is ready now."""
        if self.web_server.running:
            return True
        if not self._server_busy:
            if self._mobile_pairing_flows:
                self._auto_started_by_mobile = True
            self._toggle_server()
        return False

    def end_mobile_pairing_flow(self) -> None:
        self._mobile_pairing_flows = max(0, self._mobile_pairing_flows - 1)
        self._maybe_stop_auto_server()

    def rotate_mobile_pairing_code(self) -> str:
        return self.web_server.rotate_pairing_code()

    def disconnect_mobile_session(self, session_id: str) -> None:
        """Disconnect one mobile session without blocking the Qt event loop."""
        def disconnect() -> None:
            try:
                removed = self.web_server.disconnect_session(session_id)
                if not removed:
                    self._mobile_sessions.pop(session_id, None)
                    self.mobile_session_removed.emit(session_id)
            except Exception:
                logger.exception("Could not disconnect mobile session %s", session_id)

        threading.Thread(
            target=disconnect,
            name="VPadConnectMobileDisconnect",
            daemon=True,
        ).start()

    def _maybe_stop_auto_server(self) -> None:
        if (
            self._auto_started_by_mobile
            and self._mobile_pairing_flows == 0
            and self.web_server.running
            and self.web_server.client_count == 0
            and not self._server_busy
        ):
            self._auto_started_by_mobile = False
            self._toggle_server()

    def shutdown(self) -> None:
        self._refresh_timer.stop()
        self.web_server.stop()


    def _notify_status_changed(self) -> None:
        if self._status_changed is not None:
            try:
                self._status_changed()
            except Exception:
                # Tray UI should never prevent the browser server from starting.
                pass
