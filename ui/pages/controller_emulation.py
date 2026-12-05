import logging
import threading
import time
from typing import Optional, Tuple

from PySide6.QtWidgets import (
    QApplication, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QListWidget, QPushButton,
    QDialog, QListWidgetItem, QSizePolicy, QMessageBox, QFrame, QCheckBox,
    QColorDialog, QDialogButtonBox, QSplitter, QDoubleSpinBox, QSpinBox
)
from PySide6.QtCore import (
    Qt, Signal, Slot, QTimer, QThread, QObject, QUrl, QEasingCurve, QSize,
    QPropertyAnimation, QVariantAnimation,
)
from PySide6.QtGui import QDesktopServices, QColor, QPainter

from ui.pages.modal.add_controller import AddControllerDialog
from ui.pages.modal.controller_layout import ControllerLayoutDialog
from ui.pages.modal.mobile_pairing import MobilePairingDialog, MobileConnectedDialog
from core.mapper import Mapper
from core.input_layout import merge_legacy_joystick_inversion
from core.settings import SettingsManager
from core.hid import HIDManager
from core import hid
from core.controller import stable_controller_id, is_preferred_sony_gamepad_interface
from core.wiimote import is_wiimote_device
from ui.pages.modal.wiimote_settings import WiiRemoteSettingsDialog
from core.dualsense_lightbar import (
    DEFAULT_LIGHTBAR_COLOR,
    DualSenseLightbar,
    is_dualsense_device,
    resolve_lightbar_color,
)
from ui.i18n import current_language, tr
from ui.desktop_palette import desktop_palette
from core.vigem import is_vigem_installed
from ui.vigem_gate import VigemGate
from ui.animations import animations_enabled
from ui.animations import AnimatedDialog
from ui.icons import ICON_SIZE, SMALL_ICON_SIZE, battery_icon_name, icon

from core.hidhide import HIDHIDE_RELEASES_URL, HidHideError, HidHideManager

logger = logging.getLogger("vpadconnect.controller_emulation")
BATTERY_ICON_SIZE = QSize(22, 22)


class HidHideWorker(QObject):
    finished = Signal(object)

    def __init__(self, manager: HidHideManager, action: str, devices: list[dict] | None = None):
        super().__init__()
        self.manager = manager
        self.action = action
        self.devices = devices or []

    def run(self):
        try:
            if self.action == "detect":
                result = ("detect", self.manager.detect())
            elif self.action == "states":
                result = ("states", self.manager.controller_states(self.devices))
            elif self.action == "hide":
                device = self.devices[0]
                target, added = self.manager.hide_hid_device(device)
                result = ("device", {
                    "operation": "hide",
                    "hid": device,
                    "target": target,
                    "added": added,
                    "hidden": True,
                    "cloak_enabled": self.manager.cloak_state(),
                })
            elif self.action == "unhide":
                device = self.devices[0]
                target, removed = self.manager.unhide_hid_device(device)
                result = ("device", {
                    "operation": "unhide",
                    "hid": device,
                    "target": target,
                    "removed": removed,
                    "hidden": False,
                    "cloak_enabled": self.manager.cloak_state(),
                })
            elif self.action == "unhide_all":
                removed = self.manager.unhide_all_hid_devices(self.devices)
                result = ("unhide_all", {
                    "removed": removed,
                    "cloak_enabled": self.manager.cloak_state(),
                })
            elif self.action == "cleanup":
                removed = self.manager.unhide_our_devices()
                result = ("cleanup", {"removed": removed})
            else:
                result = ("error", "Unknown HidHide operation.")
        except HidHideError as exc:
            result = ("error", str(exc))
        except Exception as exc:
            result = ("error", f"Unexpected HidHide error: {exc}")
        self.finished.emit(result)


class HidHideDeviceRow(QFrame):
    toggle_requested = Signal(object)

    def __init__(self, state: dict, parent=None):
        super().__init__(parent)
        self.state = state
        self.hid_device = state["hid"]
        self.hidden = bool(state.get("hidden", False))

        self.setObjectName("hidhideDeviceRow")
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 8, 22, 8)
        root.setSpacing(10)

        text_box = QVBoxLayout()
        text_box.setSpacing(2)

        self.name = QLabel(str(state.get("label") or "Controller"))
        self.name.setObjectName("hidhideDeviceName")
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setProperty("_i18n_dynamic", True)
        self.name.setWordWrap(True)
        text_box.addWidget(self.name)

        vendor = self.hid_device.get("manufacturer_string") or "Unknown"
        vid = self.hid_device.get("vendor_id")
        pid = self.hid_device.get("product_id")
        try:
            identity = f"{vendor} • VID {int(vid):04X} / PID {int(pid):04X}"
        except (TypeError, ValueError):
            identity = str(vendor)
        self.meta = QLabel(identity)
        self.meta.setObjectName("hidhideDeviceMeta")
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        self.meta.setProperty("_i18n_dynamic", True)
        self.meta.setWordWrap(True)
        text_box.addWidget(self.meta)
        root.addLayout(text_box, 1)

        self.state_label = QLabel()
        self.state_label.setObjectName("hidhideDeviceState")
        self.state_label.setProperty("_i18n_dynamic", True)
        root.addWidget(self.state_label)

        self.button = QPushButton()
        self.button.setObjectName("hidhideDeviceButton")
        self.button.setProperty("_i18n_dynamic", True)
        self.button.setMinimumHeight(32)
        self.button.setIconSize(SMALL_ICON_SIZE)
        self.button.clicked.connect(self._request_toggle)
        root.addWidget(self.button)

        self.set_state(self.hidden)

    def apply_language(self, language: str) -> None:
        self._language = language
        self.set_state(self.hidden)

    def apply_theme(self, theme_name: str) -> None:
        self.button.setIcon(icon("eye" if self.hidden else "eye-slash", desktop_palette(theme_name).accent_text))

    def set_state(self, hidden: bool):
        self.hidden = bool(hidden)
        language = getattr(self, "_language", "eng")
        self.state_label.setText(tr("Hidden" if self.hidden else "Visible", language))
        self.state_label.setProperty("state", "hidden" if self.hidden else "visible")
        self.button.setText(tr("Unhide" if self.hidden else "Hide", language))
        self.button.setToolTip(tr(
            "Remove this controller from the HidHide blacklist" if self.hidden
            else "Hide this controller from other applications", language,
        ))
        self.apply_theme(None)
        self.state_label.style().unpolish(self.state_label)
        self.state_label.style().polish(self.state_label)

    def set_busy(self, busy: bool):
        self.button.setEnabled(not busy)

    def _request_toggle(self):
        self.set_busy(True)
        self.toggle_requested.emit(self.hid_device)


class _HidHideHeader(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._left_pressed = False

    def mousePressEvent(self, event):
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self._left_pressed = True
            event.accept()
            return
        self._left_pressed = False
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        is_click = (
            event.button() == Qt.MouseButton.LeftButton
            and self._left_pressed
            and self.rect().contains(event.position().toPoint())
        )
        if event.button() == Qt.MouseButton.LeftButton:
            self._left_pressed = False

        if is_click:
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _HidHideToggle(QPushButton):
    """Keyboard-accessible disclosure button with a short chevron rotation."""

    def __init__(self):
        super().__init__()
        self._angle = 0.0
        self._glyph = icon("chevron-right", desktop_palette().accent_text)
        self._motion = QVariantAnimation(self)
        self._motion.setDuration(170)
        self._motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._motion.valueChanged.connect(self._set_angle)

    def _set_angle(self, angle: float) -> None:
        self._angle = angle
        self.update()

    def set_expanded(self, expanded: bool) -> None:
        self.setChecked(expanded)
        target = 90.0 if expanded else 0.0
        self._motion.stop()
        if animations_enabled() and self.isVisible():
            self._motion.setStartValue(self._angle)
            self._motion.setEndValue(target)
            self._motion.start()
        else:
            self._set_angle(target)

    def set_tint(self, tint: str) -> None:
        self._glyph = icon("chevron-right", tint)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate(self._angle)
        painter.drawPixmap(-7, -7, self._glyph.pixmap(QSize(14, 14), self.devicePixelRatioF()))
        painter.end()


class HidHideCard(QFrame):
    """Professional HidHide control with per-controller hide/unhide state."""

    def __init__(self, parent: "ControllerEmulation"):
        super().__init__(parent)
        self.page = parent
        self.manager = HidHideManager()
        self._thread: QThread | None = None
        self._worker: HidHideWorker | None = None
        self._loader_timer = QTimer(self)
        self._loader_timer.setInterval(180)
        self._loader_timer.timeout.connect(self._animate_loader)
        self._loader_index = 0
        self._busy = False
        self._rows: dict[str, HidHideDeviceRow] = {}
        self._states: list[dict] = []
        self._auto_detection_started = False

        self.setObjectName("hidhideCard")
        self.setFrameShape(QFrame.NoFrame)
        self.setMinimumHeight(0)
        self._expanded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(13, 8, 13, 8)
        root.setSpacing(7)

        header_widget = _HidHideHeader(self)
        self.header_widget = header_widget
        header_widget.setObjectName("hidhideHeader")
        header_widget.setMinimumHeight(40)
        header_widget.setCursor(Qt.CursorShape.PointingHandCursor)
        header_widget.setProperty("expanded", False)
        header_widget.clicked.connect(self._toggle_expanded)
        header = QHBoxLayout(header_widget)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(11)

        self.hidhide_icon = QLabel()
        self.hidhide_icon.setObjectName("hidhideIcon")
        self.hidhide_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hidhide_icon.setFixedSize(36, 36)
        self.hidhide_icon.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        header.addWidget(self.hidhide_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(1)
        title = QLabel("HidHide controls")
        title.setObjectName("hidhideTitle")
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_column.addWidget(title)

        self.status = QLabel()
        self.status.setObjectName("hidhideStatus")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setProperty("_i18n_dynamic", True)
        self.status.setWordWrap(True)
        self.status.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_column.addWidget(self.status)
        header.addLayout(text_column, 1)

        self.install_status = QLabel()
        self.install_status.setObjectName("hidhideInstallStatus")
        self.install_status.setProperty("_i18n_dynamic", True)
        self.install_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.install_status.setWordWrap(False)
        self.install_status.setMaximumWidth(280)
        self.install_status.setMinimumHeight(25)
        self.install_status.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        header.addWidget(self.install_status, 0, Qt.AlignmentFlag.AlignVCenter)

        self.toggle_button = _HidHideToggle()
        self.toggle_button.setObjectName("hidhideToggle")
        self.toggle_button.setFixedSize(30, 30)
        self.toggle_button.setIconSize(SMALL_ICON_SIZE)
        self.toggle_button.setCheckable(True)
        self.toggle_button.clicked.connect(self._toggle_expanded)
        header.addWidget(self.toggle_button)
        root.addWidget(header_widget)

        self._divider = QFrame(self)
        self._divider.setObjectName("hidhideDivider")
        self._divider.setFixedHeight(1)
        self._divider.setVisible(False)
        root.addWidget(self._divider)

        self._content = QWidget(self)
        self._content.setObjectName("hidhideContent")
        self._content_animation: QPropertyAnimation | None = None
        content_layout = QVBoxLayout(self._content)
        content_layout.setContentsMargins(2, 2, 2, 1)
        content_layout.setSpacing(10)

        self.detail = QLabel()
        self.detail.setObjectName("hidhideDetail")
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setProperty("_i18n_dynamic", True)
        self.detail.setWordWrap(True)
        content_layout.addWidget(self.detail)

        actions = QHBoxLayout()
        actions.setSpacing(8)

        self.detect_button = QPushButton()
        self.detect_button.setObjectName("hidhidePrimary")
        self.detect_button.setProperty("uiRole", "primary")
        self.detect_button.setProperty("_i18n_dynamic", True)
        self.detect_button.setMinimumHeight(36)
        self.detect_button.setIcon(icon("shield-halved", "#ffffff"))
        self.detect_button.setIconSize(SMALL_ICON_SIZE)
        self.detect_button.clicked.connect(self.start_detection)
        actions.addWidget(self.detect_button)

        self.unhide_all_button = QPushButton("Unhide All")
        self.unhide_all_button.setObjectName("hidhideSecondary")
        self.unhide_all_button.setMinimumHeight(36)
        self.unhide_all_button.setIcon(icon("eye", "#85c1ff"))
        self.unhide_all_button.setIconSize(SMALL_ICON_SIZE)
        self.unhide_all_button.setVisible(False)
        self.unhide_all_button.clicked.connect(self._unhide_all)
        actions.addWidget(self.unhide_all_button)

        self.open_link_button = QPushButton("Open HidHide releases")
        self.open_link_button.setObjectName("hidhideSecondary")
        self.open_link_button.setMinimumHeight(36)
        self.open_link_button.setIcon(icon("arrow-up-right-from-square", "#85c1ff"))
        self.open_link_button.setIconSize(SMALL_ICON_SIZE)
        self.open_link_button.setVisible(False)
        self.open_link_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(HIDHIDE_RELEASES_URL))
        )
        actions.addWidget(self.open_link_button)
        actions.addStretch(1)
        content_layout.addLayout(actions)

        self.devices_container = QWidget(self)
        self.devices_layout = QVBoxLayout(self.devices_container)
        self.devices_layout.setContentsMargins(0, 2, 0, 0)
        self.devices_layout.setSpacing(6)
        content_layout.addWidget(self.devices_container)
        root.addWidget(self._content)
        self._content.setVisible(False)

        self._language = "eng"
        self._set_install_status("Not checked yet", "unknown")
        self._set_status("Not checked yet")
        self._set_detail(
            "Check HidHide to verify the configuration tool and read the current cloak state."
        )
        self._set_detect_text("Check for HidHide")
        self._sync_toggle()
        self.apply_theme()
        # Keep the collapsed card sized to its header so the vertical splitter
        # can reclaim the space instead of leaving hidden content underneath.
        self.setMaximumHeight(self._collapsed_card_height())

    def apply_theme(self, theme_name: str | None = None) -> None:
        tint = desktop_palette(theme_name).accent_text
        self.toggle_button.set_tint(tint)
        self.unhide_all_button.setIcon(icon("eye", tint))
        self.open_link_button.setIcon(icon("arrow-up-right-from-square", tint))
        self._sync_status_icon(tint)

    def _sync_status_icon(self, _tint: str | None = None) -> None:
        palette = desktop_palette()
        state = getattr(self, "_install_status_state", "unknown")
        color = {
            "enabled": palette.success,
            "inactive": palette.muted,
            "missing": palette.danger,
            "warning": palette.danger,
        }.get(state, palette.accent_text)
        # shield-halved is part of the Font Awesome 6 solid set used by ui.icons.
        self.hidhide_icon.setPixmap(
            icon("shield-halved", color).pixmap(QSize(19, 19), self.devicePixelRatioF())
        )

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._auto_detection_started:
            return
        self._auto_detection_started = True
        QTimer.singleShot(350, self._run_initial_detection)

    def _run_initial_detection(self) -> None:
        if not self.isVisible():
            self._auto_detection_started = False
            return
        self.start_detection()

    def _sync_toggle(self) -> None:
        text = tr("Collapse HidHide controls" if self._expanded else "Expand HidHide controls", self._language)
        self.toggle_button.setToolTip(text)
        self.toggle_button.setAccessibleName(text)

    def apply_language(self, language: str) -> None:
        self._language = language
        self._set_status(self._status_source, **self._status_args)
        self._set_detail(self._detail_source)
        self._set_detect_text(self._detect_source)
        self._set_install_status(self._install_status_source, self._install_status_state)
        self._sync_toggle()
        for row in self._rows.values():
            row.apply_language(language)
        if not self._expanded and self._content_animation is None:
            self.setMaximumHeight(self._collapsed_card_height())

    def _set_install_status(self, source: str, state: str) -> None:
        self._install_status_source = source
        self._install_status_state = state
        self.install_status.setProperty("state", state)
        full_text = tr(source, self._language)
        self.install_status.setText(
            self.install_status.fontMetrics().elidedText(
                full_text, Qt.TextElideMode.ElideRight, self.install_status.maximumWidth() - 24
            )
        )
        self.install_status.setToolTip(full_text)
        self.install_status.style().unpolish(self.install_status)
        self.install_status.style().polish(self.install_status)
        self._sync_status_icon()

    def set_expanded(self, expanded: bool) -> None:
        """Set the disclosure state without creating another HidHide manager."""
        expanded = bool(expanded)
        if expanded == self._expanded:
            return
        if not self.isVisible():
            self._expanded = expanded
            self.header_widget.setProperty("expanded", expanded)
            self.header_widget.style().unpolish(self.header_widget)
            self.header_widget.style().polish(self.header_widget)
            self.toggle_button.set_expanded(expanded)
            self._sync_toggle()
            self._content.setVisible(expanded)
            self._divider.setVisible(expanded)
            self.setMaximumHeight(
                16777215 if expanded else self._collapsed_card_height()
            )
            self._refresh_splitter_layout()
            return
        self._toggle_expanded()

    def _collapsed_card_height(self) -> int:
        margins = self.layout().contentsMargins()
        header = self.header_widget
        width = max(1, self.width() - margins.left() - margins.right())
        return max(38, header.sizeHint().height(), header.layout().heightForWidth(width)) + margins.top() + margins.bottom()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._expanded and self._content_animation is None:
            self.setMaximumHeight(self._collapsed_card_height())

    def _toggle_expanded(self) -> None:
        self._expanded = not self._expanded
        self.header_widget.setProperty("expanded", self._expanded)
        self.header_widget.style().unpolish(self.header_widget)
        self.header_widget.style().polish(self.header_widget)
        self.header_widget.update()
        self.toggle_button.set_expanded(self._expanded)
        self._sync_toggle()

        if self._content_animation is not None:
            self._content_animation.stop()
            self._content_animation.deleteLater()
            self._content_animation = None

        collapsed_height = self._collapsed_card_height()
        if not animations_enabled():
            self._content.setVisible(self._expanded)
            self._divider.setVisible(self._expanded)
            self.setMaximumHeight(16777215 if self._expanded else collapsed_height)
            self._refresh_splitter_layout()
            return

        current_height = max(self.height(), collapsed_height)
        self.setMaximumHeight(current_height)
        self._divider.setVisible(self._expanded)
        if self._expanded:
            self._content.setVisible(True)
            target_height = max(current_height, self.sizeHint().height())
        else:
            target_height = collapsed_height
        self._animate_card_height(current_height, target_height)

    def _animate_card_height(self, start: int, end: int) -> None:
        animation = QPropertyAnimation(self, b"maximumHeight", self)
        animation.setDuration(170)
        animation.setStartValue(max(1, start))
        animation.setEndValue(max(1, end))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(
            lambda active=animation: self._finish_card_animation(active)
        )
        self._content_animation = animation
        animation.start()

    def _finish_card_animation(self, animation) -> None:
        if self._content_animation is not animation:
            return
        self._content_animation = None
        animation.deleteLater()
        if self._expanded:
            self._content.setVisible(True)
            self.setMaximumHeight(16777215)
        else:
            self._content.setVisible(False)
            self._divider.setVisible(False)
            self.setMaximumHeight(self._collapsed_card_height())
        self._refresh_splitter_layout()

    def _refresh_splitter_layout(self) -> None:
        self.updateGeometry()
        parent = self.parentWidget()
        if isinstance(parent, QSplitter):
            parent.updateGeometry()
            parent.update()
            grandparent = parent.parentWidget()
            if grandparent is not None:
                grandparent.updateGeometry()

    def _set_status(self, source: str, **values):
        self._status_source, self._status_args = source, values
        text = tr(source, self._language)
        self.status.setText(text.format(**values) if values else text)
        if not self._expanded and self._content_animation is None:
            self.setMaximumHeight(self._collapsed_card_height())

    def _set_detail(self, source: str):
        self._detail_source = source
        self.detail.setText(tr(source, self._language))

    def _set_detect_text(self, source: str):
        self._detect_source = source
        self.detect_button.setText(tr(source, self._language))

    def _animate_loader(self):
        spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        glyph = spinner[self._loader_index % len(spinner)]
        self.detect_button.setText(f"{tr(self._detect_source, self._language)} {glyph}")
        self._loader_index += 1

    def _clear_rows(self):
        self._rows.clear()
        while self.devices_layout.count():
            item = self.devices_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    @staticmethod
    def _device_key(device: dict) -> str:
        path = device.get("path")
        if isinstance(path, bytes):
            path = path.decode("utf-8", errors="ignore")
        return str(path or id(device)).strip().lower()

    def _populate_devices(self, states: list[dict]):
        self._clear_rows()
        self._states = states

        for state in states:
            key = self._device_key(state["hid"])
            row = HidHideDeviceRow(state, self)
            row.apply_language(self._language)
            row.toggle_requested.connect(self._toggle_device)
            self.devices_layout.addWidget(row)
            self._rows[key] = row

        self.page._disable_page_focus()
        self.unhide_all_button.setVisible(bool(states))
        if states:
            hidden = sum(bool(state.get("hidden")) for state in states)
            self._set_status(
                "{count} connected · {hidden} hidden", count=len(states), hidden=hidden,
            )
            self._set_detail(
                "Hide or unhide each controller individually. Unhide All applies only to currently connected controllers."
            )
        else:
            self._show_no_devices()

    def _start_worker(self, action: str, devices: list[dict] | None = None):
        if self._busy:
            return
        self._busy = True
        self._active_action = action
        self.open_link_button.setVisible(False)
        self.detect_button.setEnabled(False)
        self.unhide_all_button.setEnabled(False)
        self._loader_index = 0
        self._set_detect_text("Working…")
        if animations_enabled():
            self._loader_timer.start()

        self._thread = QThread(self)
        self._worker = HidHideWorker(self.manager, action, devices or [])
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._worker.deleteLater)
        thread = self._thread
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.finished.connect(lambda t=thread: self._clear_thread_refs(t))
        self._thread.start()

    def _clear_thread_refs(self, thread):
        if self._thread is thread:
            self._worker = None
            self._thread = None

    def _finish_busy(self):
        self._busy = False
        self._loader_timer.stop()
        self.detect_button.setEnabled(True)
        self._set_detect_text("Check for HidHide")
        self.unhide_all_button.setEnabled(bool(self._states))
        for row in self._rows.values():
            row.set_busy(False)

    def _toggle_device(self, device: dict):
        if self._busy:
            return
        key = self._device_key(device)
        row = self._rows.get(key)
        if row:
            row.set_busy(True)
        action = "unhide" if row and row.hidden else "hide"
        self._start_worker(action, [device])

    def _unhide_all(self):
        if self._busy:
            return
        devices = self.page._get_hidhide_devices()
        if not devices:
            self._refresh_states()
            return

        answer = QMessageBox.question(
            self,
            tr("Unhide all connected controllers?", self._language),
            tr(
                "This removes HidHide blacklist entries for every currently connected "
                "supported controller. Those devices will become visible to games and "
                "other applications. Continue?",
                self._language,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_worker("unhide_all", devices)

    def _refresh_states(self):
        devices = self.page._get_hidhide_devices()
        if not devices:
            self._clear_rows()
            self._states = []
            self.unhide_all_button.setVisible(False)
            self._show_no_devices()
            return
        self._start_worker("states", devices)

    def _show_no_devices(self):
        self._set_status("No supported controllers connected.")
        self._set_detail("Connect a DualShock 4, DualSense, or UnoJoy controller, then check again.")

    def _on_worker_finished(self, result):
        self._finish_busy()
        action, payload = result

        if action == "detect":
            detection = payload
            if not detection.installed:
                self._clear_rows()
                self.unhide_all_button.setVisible(False)
                self._set_install_status("HidHide CLI not found", "missing")
                self._set_status("HidHide not found on this PC.")
                self._set_detail("Install HidHide from Nefarius, then check again.")
                self.open_link_button.setVisible(True)
                return

            self.open_link_button.setVisible(False)
            if detection.message and detection.message != "HidHide detected.":
                self._set_install_status(
                    "HidHide CLI found · configuration unavailable", "warning"
                )
                self._set_status("HidHide is installed, but its configuration interface is unavailable.")
                self._set_detail(detection.message)
                return

            self._set_install_status(
                "HidHide CLI detected · cloaking enabled"
                if detection.cloak_enabled
                else "HidHide CLI detected · cloaking disabled",
                "enabled" if detection.cloak_enabled else "inactive",
            )
            version = f" • {detection.version}" if detection.version else ""
            self._set_status("Reading connected controllers…{version}", version=version)
            self._set_detail("Reading the HidHide blacklist for connected controllers.")
            self._refresh_states()
            return

        if action == "states":
            states = payload if isinstance(payload, list) else []
            self._populate_devices(states)
            self._set_detect_text("Refresh HidHide")
            return

        if action == "device":
            if not isinstance(payload, dict):
                self._set_status("HidHide finished, but the device state could not be refreshed.")
                return
            operation = payload.get("operation")
            target = payload.get("target") or {}
            label = str(target.get("friendlyName") or target.get("product") or "Controller")
            cloak_enabled = payload.get("cloak_enabled")
            if isinstance(cloak_enabled, bool):
                self._set_install_status(
                    "HidHide CLI detected · cloaking enabled"
                    if cloak_enabled
                    else "HidHide CLI detected · cloaking disabled",
                    "enabled" if cloak_enabled else "inactive",
                )
            if operation == "hide":
                self._set_status("Hidden · {device}", device=label)
                self._set_detail("VPadConnect can still read this controller.")
            else:
                self._set_status("Visible · {device}", device=label)
                self._set_detail("This controller is no longer on the HidHide blacklist.")
            self._refresh_states()
            return

        if action == "unhide_all":
            removed = payload.get("removed", []) if isinstance(payload, dict) else []
            cloak_enabled = payload.get("cloak_enabled") if isinstance(payload, dict) else None
            if isinstance(cloak_enabled, bool):
                self._set_install_status(
                    "HidHide CLI detected · cloaking enabled"
                    if cloak_enabled
                    else "HidHide CLI detected · cloaking disabled",
                    "enabled" if cloak_enabled else "inactive",
                )
            self._set_status("Removed rules: {count}", count=len(removed))
            self._set_detail("HidHide rules for currently connected controllers were removed.")
            self._refresh_states()
            return

        if action == "cleanup":
            return

        if action == "error":
            if getattr(self, "_active_action", None) == "detect":
                self._set_install_status("HidHide detection failed", "warning")
            self._set_status("HidHide configuration failed.")
            self._set_detail(str(payload))

    def start_detection(self):
        self._auto_detection_started = True
        if self._busy:
            return
        self._set_install_status("Checking HidHide…", "unknown")
        self._set_status("Detecting HidHide…")
        self._set_detail("Checking the HidHide driver and configuration interface.")
        self._start_worker("detect")

    def shutdown(self):
        """Remove only the device rules created by this VPadConnect session."""
        self._loader_timer.stop()
        try:
            self.manager.unhide_our_devices()
        except HidHideError as exc:
            logger.exception("HidHide cleanup failed")
        except Exception as exc:
            logger.exception("Unexpected HidHide cleanup error")


class DualSenseLightbarDialog(AnimatedDialog):
    """Compact per-controller Lightbar settings using the app's active theme."""

    def __init__(self, controller_name: str, settings: dict, language="eng", parent=None):
        super().__init__(parent)
        self._language = language
        self._color = settings.get("color", DEFAULT_LIGHTBAR_COLOR)
        self.setWindowTitle(tr("Lightbar settings", language))
        self.setMinimumWidth(360)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        identity = QLabel(f"{tr('Controller', language)}: {controller_name}")
        identity.setWordWrap(True)
        identity.setProperty("_i18n_dynamic", True)
        root.addWidget(identity)

        self.enabled = QCheckBox(tr("Lightbar On", language))
        self.enabled.setChecked(bool(settings.get("enabled", False)))
        root.addWidget(self.enabled)

        color_row = QHBoxLayout()
        self.choose_color = QPushButton(tr("Choose color…", language))
        self.choose_color.clicked.connect(self._choose_color)
        color_row.addWidget(self.choose_color)
        self.preview = QFrame()
        self.preview.setObjectName("lightbar_preview")
        self.preview.setFixedSize(48, 26)
        color_row.addWidget(self.preview)
        color_row.addWidget(QLabel(tr("HEX", language)))
        self.hex_value = QLabel()
        self.hex_value.setMinimumWidth(82)
        self.hex_value.setProperty("_i18n_dynamic", True)
        color_row.addWidget(self.hex_value)
        color_row.addStretch(1)
        root.addLayout(color_row)

        self.battery_mode = QCheckBox(tr("Battery Lightbar", language))
        self.battery_mode.setChecked(bool(settings.get("battery_mode", False)))
        root.addWidget(self.battery_mode)

        self.charging_indication = QCheckBox(
            tr("Charging indication", language)
        )
        self.charging_indication.setChecked(
            bool(settings.get("charging_indication", False))
        )
        root.addWidget(self.charging_indication)

        self.enabled.toggled.connect(self._update_dependent_controls)
        self._update_dependent_controls(self.enabled.isChecked())
        self._update_color_preview()

        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel,
            orientation=Qt.Horizontal,
        )
        buttons.button(QDialogButtonBox.Save).setText(tr("Save", language))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("Cancel", language))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _choose_color(self):
        chosen = QColorDialog.getColor(QColor(self._color), self)
        if chosen.isValid():
            self._color = chosen.name().upper()
            self._update_color_preview()

    def _update_color_preview(self):
        self.preview.setStyleSheet(
            f"background-color: {self._color};"
        )
        self.hex_value.setText(self._color.upper())

    def _update_dependent_controls(self, enabled: bool):
        self.battery_mode.setEnabled(enabled)
        self.charging_indication.setEnabled(enabled)

    def get_settings(self) -> dict:
        return {
            "enabled": self.enabled.isChecked(),
            "color": self._color.upper(),
            "battery_mode": self.battery_mode.isChecked(),
            "charging_indication": self.charging_indication.isChecked(),
        }


class DualSenseTouchpadDialog(AnimatedDialog):
    """Per-controller settings for the DualSense touchpad mouse."""

    def __init__(self, controller_name: str, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("DualSense Touchpad Mouse")
        self.setMinimumWidth(390)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        identity = QLabel(f"Controller: {controller_name}")
        identity.setWordWrap(True)
        root.addWidget(identity)

        description = QLabel(
            "Use the DualSense touch surface as a desktop trackpad. "
            "It works independently from stick mouse mode and XInput output."
        )
        description.setWordWrap(True)
        description.setStyleSheet("color:#91a2bc; font-size:11px;")
        root.addWidget(description)

        self.enabled = QCheckBox("Enable touchpad as mouse")
        self.enabled.setChecked(bool(settings.get("enabled", True)))
        root.addWidget(self.enabled)

        self.tap_to_click = QCheckBox("Tap to left-click")
        self.tap_to_click.setChecked(bool(settings.get("tap_to_click", True)))
        root.addWidget(self.tap_to_click)

        self.reverse_scroll = QCheckBox("Reverse two-finger scrolling")
        self.reverse_scroll.setChecked(bool(settings.get("reverse_scroll", False)))
        root.addWidget(self.reverse_scroll)

        def add_spin_row(label: str, control: QWidget) -> None:
            row = QHBoxLayout()
            row.addWidget(QLabel(label), 1)
            row.addWidget(control)
            root.addLayout(row)

        self.sensitivity = QDoubleSpinBox()
        self.sensitivity.setRange(0.25, 4.0)
        self.sensitivity.setSingleStep(0.10)
        self.sensitivity.setDecimals(2)
        self.sensitivity.setValue(float(settings.get("sensitivity", 0.4)))
        add_spin_row("Pointer sensitivity", self.sensitivity)

        self.scroll_sensitivity = QDoubleSpinBox()
        self.scroll_sensitivity.setRange(0.25, 20.0)
        self.scroll_sensitivity.setSingleStep(0.25)
        self.scroll_sensitivity.setDecimals(2)
        self.scroll_sensitivity.setValue(
            float(settings.get("scroll_sensitivity", 9.0))
        )
        add_spin_row("Scroll sensitivity", self.scroll_sensitivity)

        self.tap_delay = QSpinBox()
        self.tap_delay.setRange(100, 500)
        self.tap_delay.setSingleStep(25)
        self.tap_delay.setSuffix(" ms")
        self.tap_delay.setValue(int(settings.get("tap_delay_ms", 100)))
        add_spin_row("Tap / double-tap delay", self.tap_delay)

        self.enabled.toggled.connect(self._set_controls_enabled)
        self._set_controls_enabled(self.enabled.isChecked())

        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel,
            orientation=Qt.Horizontal,
        )
        buttons.button(QDialogButtonBox.Save).setText("Save")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _set_controls_enabled(self, enabled: bool) -> None:
        for control in (
            self.tap_to_click,
            self.reverse_scroll,
            self.sensitivity,
            self.scroll_sensitivity,
            self.tap_delay,
        ):
            control.setEnabled(bool(enabled))

    def get_settings(self) -> dict:
        return {
            "enabled": self.enabled.isChecked(),
            "sensitivity": self.sensitivity.value(),
            "scroll_sensitivity": self.scroll_sensitivity.value(),
            "reverse_scroll": self.reverse_scroll.isChecked(),
            "tap_to_click": self.tap_to_click.isChecked(),
            "tap_delay_ms": self.tap_delay.value(),
        }


class EmuListItemWidget(QWidget):
    emulate_requested = Signal(str, str, object)
    delete_requested = Signal(object)
    lightbar_requested = Signal(object)
    touchpad_requested = Signal(object)
    layout_requested = Signal(object)
    wiimote_requested = Signal(object)

    def __init__(self, hid: str, emu: str, device=None, parent=None):
        super().__init__(parent)
        self.hid = hid
        self.emu = emu
        self._running = False
        self._battery = None
        self.device = device

        self.setObjectName("physicalControllerRow")
        self.setMinimumHeight(62)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("""
            QWidget#physicalControllerRow {
                background: #172338;
                border: 1px solid #30435f;
                border-radius: 10px;
            }
            QWidget#physicalControllerRow QLabel {
                color: #eaf1ff;
                background: transparent;
                border: none;
            }
            QWidget#physicalControllerRow QPushButton {
                color: #dceaff;
                background: #22344c;
                border: 1px solid #405976;
                border-radius: 8px;
                padding: 6px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QWidget#physicalControllerRow QPushButton:hover:enabled {
                background: #2c4665;
                border-color: #6e91bb;
            }
        """)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        self.device_icon = QLabel()
        self.device_icon.setFixedSize(QSize(26, 26))
        self.device_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.device_icon)

        self.lbl_text = QLabel(f"{hid} → {emu}")
        self.lbl_text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout.addWidget(self.lbl_text)

        self.battery_info = QWidget(self)
        battery_layout = QHBoxLayout(self.battery_info)
        battery_layout.setContentsMargins(2, 0, 2, 0)
        battery_layout.setSpacing(3)
        self.battery_icon = QLabel()
        self.battery_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.battery_icon.setFixedSize(BATTERY_ICON_SIZE)
        battery_layout.addWidget(self.battery_icon)
        self.lbl_battery = QLabel("Battery: --")
        self.lbl_battery.setMinimumWidth(0)
        self.lbl_battery.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        battery_layout.addWidget(self.lbl_battery)
        layout.addWidget(self.battery_info)

        self.btn_lightbar = QPushButton("Lightbar")
        self.btn_lightbar.setToolTip("Configure this controller's Lightbar")
        self.btn_lightbar.clicked.connect(lambda: self.lightbar_requested.emit(self))
        layout.addWidget(self.btn_lightbar)

        self.btn_touchpad = QPushButton("Touchpad")
        self.btn_touchpad.setToolTip(
            "Configure the DualSense touchpad as a desktop mouse"
        )
        self.btn_touchpad.clicked.connect(
            lambda: self.touchpad_requested.emit(self)
        )
        layout.addWidget(self.btn_touchpad)

        self.btn_layout = QPushButton("Edit Layout")
        self.btn_layout.setToolTip(
            "Configure where each physical button is routed for this controller"
        )
        self.btn_layout.clicked.connect(lambda: self.layout_requested.emit(self))
        layout.addWidget(self.btn_layout)

        self.btn_wiimote = QPushButton("Wii Setup")
        self.btn_wiimote.setToolTip("View live Wii Remote buttons, accelerometer, battery, Nunchuk and IR controls")
        self.btn_wiimote.clicked.connect(lambda: self.wiimote_requested.emit(self))
        layout.addWidget(self.btn_wiimote)
        self.set_device(device)

        self.btn_emulate = QPushButton("Emulate")
        self.btn_emulate.setToolTip("Start/stop emulation for this mapping")
        self.btn_emulate.clicked.connect(self._on_emulate_clicked)
        layout.addWidget(self.btn_emulate)

        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setToolTip("Remove this mapping")
        self.btn_delete.clicked.connect(self._on_delete_clicked)
        layout.addWidget(self.btn_delete)

        self.status = QLabel()
        self.status.setFixedSize(12, 12)
        self.status.setToolTip("Running status")
        self._connected = True
        self._theme = "dark"
        self._update_status_style(False)
        layout.addWidget(self.status, alignment=Qt.AlignRight)
        self.apply_theme()

    def apply_theme(self, theme_name: str | None = None) -> None:
        app = QApplication.instance()
        self._theme = theme_name or (
            app.property("vpadTheme") if app is not None else "dark"
        )
        dark = self._theme != "light"
        background = "#172338" if dark else "#f7faff"
        border = "#30435f" if dark else "#d5e1f0"
        text = "#eaf1ff" if dark else "#263650"
        muted = "#aabbd2" if dark else "#61728d"
        button_bg = "#22344c" if dark else "#e8eff9"
        button_text = "#dceaff" if dark else "#31557e"
        button_border = "#405976" if dark else "#cbd8e9"
        hover_bg = "#2c4665" if dark else "#dce9f8"
        self.setStyleSheet(f"""
            QWidget#physicalControllerRow {{
                background: {background};
                border: 1px solid {border};
                border-radius: 10px;
            }}
            QWidget#physicalControllerRow QLabel {{
                color: {text}; background: transparent; border: none;
            }}
            QWidget#physicalControllerRow QPushButton {{
                color: {button_text}; background: {button_bg};
                border: 1px solid {button_border}; border-radius: 8px;
                padding: 6px 10px; font-size: 11px; font-weight: 700;
            }}
            QWidget#physicalControllerRow QPushButton:hover:enabled {{
                background: {hover_bg}; border-color: #80a5d4;
            }}
        """)
        self.lbl_battery.setStyleSheet(f"color: {muted};")
        self._update_device_icon()
        self._update_status_style(self._running)

    def _update_device_icon(self) -> None:
        device_name = (
            self.hid or (self.device or {}).get("product_string") or ""
        ).lower()
        glyph = "gamepad"
        tint = "#8bdcff" if getattr(self, "_theme", "dark") != "light" else "#246fae"
        self.device_icon.setPixmap(icon(glyph, tint).pixmap(QSize(26, 26)))

    def _update_status_style(self, running: bool):
        if running:
            color = "#2ecc71"
        elif not self._connected:
            color = "#f59e0b"
        else:
            color = "#9aa0a6" if self._theme != "light" else "#9ba9bd"
        self.status.setStyleSheet(
            f"border-radius: 6px; background-color: {color};"
        )

    def set_running(self, running: bool):
        self._running = bool(running)
        self._update_status_style(self._running)
        self.btn_emulate.setText(tr("Stop" if self._running else "Emulate", current_language()))

    def set_device(self, device):
        self.device = device
        supported = bool(
            device
            and is_dualsense_device(device.get("vendor_id"), device.get("product_id"))
        )
        self.btn_lightbar.setVisible(supported)
        self.btn_touchpad.setVisible(supported)
        self.btn_wiimote.setVisible(bool(device and is_wiimote_device(device)))
        self._update_device_icon()

    def set_battery(self, percent: int | None, charging: bool = False):
        if percent is None:
            self._battery = None
            self.lbl_battery.setText(tr("Battery: --", current_language()))
            self.battery_icon.setPixmap(
                icon(battery_icon_name(None), "#536b86" if getattr(self, "_theme", "dark") == "light" else "#91a2bc").pixmap(BATTERY_ICON_SIZE)
            )
            return
        self._battery = (int(percent), bool(charging))
        self.battery_icon.setPixmap(
            icon(
                battery_icon_name(int(percent), charging),
                "#16835d" if getattr(self, "_theme", "dark") == "light" and charging else "#4ade80" if charging else "#536b86" if getattr(self, "_theme", "dark") == "light" else "#aabbd2",
            ).pixmap(BATTERY_ICON_SIZE)
        )
        self.lbl_battery.setText(
            tr("Battery: {percent}% · Charging", current_language()).format(percent=int(percent))
            if charging else tr("Battery: {percent}%", current_language()).format(percent=int(percent))
        )

    def set_connection_state(self, connected: bool):
        self._connected = bool(connected)
        if connected:
            self._update_status_style(self._running)
            return

        self._update_status_style(False)
        # Connection-state refreshes can run while a page is hidden or a HID
        # worker is being re-registered. Preserve a valid reading here; the
        # confirmed disconnect handler explicitly clears it.
        if self._battery is None:
            self.battery_icon.setPixmap(
                icon(battery_icon_name(None), "#536b86" if getattr(self, "_theme", "dark") == "light" else "#91a2bc").pixmap(BATTERY_ICON_SIZE)
            )
            self.lbl_battery.setText(tr("Waiting for reconnect…", current_language()))

    def is_running(self) -> bool:
        return self._running

    def _on_emulate_clicked(self):
        self.set_running(not self._running)
        self.emulate_requested.emit(self.hid, self.emu, self)

    def _on_delete_clicked(self):
        self.delete_requested.emit(self)


class RemoteDeviceRow(QWidget):
    """Controller-list row for one independently managed browser session."""

    disconnect_requested = Signal(str)
    permissions_requested = Signal(str)

    def __init__(self, session: dict, parent=None):
        super().__init__(parent)
        self.session_id = str(session.get("session_id") or "")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)

        identity = QVBoxLayout()
        identity.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(7)
        self.device_icon = QLabel()
        self.device_icon.setFixedSize(QSize(24, 24))
        identity_text = " ".join(
            str(value)
            for value in (
                session.get("name", ""),
                session.get("platform", ""),
                session.get("device_type", ""),
                *(session.get("capabilities") or []),
            )
        ).lower()
        self._is_vita = "vita" in identity_text
        self.device_icon.setPixmap(
            icon(
                "gamepad" if self._is_vita else "mobile-screen-button",
                "#8bdcff",
            ).pixmap(QSize(24, 24))
        )
        name_row.addWidget(self.device_icon)
        self.name_label = QLabel(str(session.get("name") or "Mobile Device"))
        self.name_label.setStyleSheet("font-weight:750;")
        name_row.addWidget(self.name_label, 1)
        identity.addLayout(name_row)

        capabilities = session.get("capabilities") or ["Touch mouse", "Keyboard / PC Remote"]
        self.capabilities_label = QLabel(" · ".join(str(item) for item in capabilities))
        self.capabilities_label.setStyleSheet("font-size:10px;")
        self.capabilities_label.setWordWrap(True)
        identity.addWidget(self.capabilities_label)
        layout.addLayout(identity, 1)

        self.state_label = QLabel(tr("●  Connected", current_language()))
        self.state_label.setStyleSheet(
            "color:#39d98a; font-size:11px; font-weight:800; padding:4px 8px; "
            "background:rgba(39,190,125,24%); border-radius:8px;"
        )
        layout.addWidget(self.state_label)

        self.permissions_button = QPushButton(tr("Permissions", current_language()))
        self.permissions_button.setObjectName("remotePermissionsButton")
        self.permissions_button.setToolTip(
            tr("Configure PC actions allowed for this remote companion only", current_language())
        )
        self.permissions_button.setMinimumWidth(94)
        self.permissions_button.clicked.connect(
            lambda: self.permissions_requested.emit(self.session_id)
        )
        layout.addWidget(self.permissions_button)

        self.delete_button = QPushButton(tr("Disconnect", current_language()))
        self.delete_button.setObjectName("remoteDisconnectButton")
        self.delete_button.setToolTip(tr("Disconnect this phone and remove its virtual controller", current_language()))
        self.delete_button.clicked.connect(
            lambda: self.disconnect_requested.emit(self.session_id)
        )
        layout.addWidget(self.delete_button)

        self.setObjectName("remoteDeviceRow")
        self.setMinimumHeight(62)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.apply_theme()

    def apply_theme(self, theme_name: str | None = None) -> None:
        app = QApplication.instance()
        theme = theme_name or (
            app.property("vpadTheme") if app is not None else "dark"
        )
        dark = theme != "light"
        background = "#172338" if dark else "#f7faff"
        border = "#30435f" if dark else "#d5e1f0"
        text = "#eaf1ff" if dark else "#263650"
        muted = "#91a2bc" if dark else "#64748b"
        button_bg = "#22344c" if dark else "#e8eff9"
        button_text = "#dceaff" if dark else "#31557e"
        button_border = "#405976" if dark else "#cbd8e9"
        hover_bg = "#2c4665" if dark else "#dce9f8"
        self.setStyleSheet(f"""
            QWidget#remoteDeviceRow {{
                background: {background};
                border: 1px solid {border};
                border-radius: 10px;
            }}
            QWidget#remoteDeviceRow QLabel {{
                background: transparent; border: none; color: {text};
            }}
            QWidget#remoteDeviceRow QPushButton {{
                color: {button_text}; background: {button_bg};
                border: 1px solid {button_border}; border-radius: 8px;
                padding: 6px 10px; font-size: 11px; font-weight: 700;
            }}
            QWidget#remoteDeviceRow QPushButton:hover:enabled {{
                background: {hover_bg}; border-color: #80a5d4;
            }}
            QWidget#remoteDeviceRow QPushButton#remotePermissionsButton {{
                color: #ffffff; background: #236b9c; border-color: #4b91bd;
            }}
            QWidget#remoteDeviceRow QPushButton#remotePermissionsButton:hover:enabled {{
                background: #2b7db3; border-color: #78b6de;
            }}
            QWidget#remoteDeviceRow QPushButton#remoteDisconnectButton {{
                color: #ffffff; background: #ad4858; border-color: #c66a79;
            }}
            QWidget#remoteDeviceRow QPushButton#remoteDisconnectButton:hover:enabled {{
                background: #c25465; border-color: #d88692;
            }}
        """)
        self.name_label.setStyleSheet(f"font-weight:750; color:{text};")
        self.capabilities_label.setStyleSheet(f"font-size:10px; color:{muted};")
        self.state_label.setStyleSheet(
            "color:#167b55; font-size:11px; font-weight:800; padding:4px 8px; "
            "background:#d8f3e7; border-radius:8px;"
        )

    def set_busy(self, busy: bool) -> None:
        self.delete_button.setEnabled(not bool(busy))
        self.permissions_button.setEnabled(not bool(busy))
        self.delete_button.setText(tr("Disconnecting…" if busy else "Disconnect", current_language()))


class ControllerEmulation(QWidget):
    vigem_recheck_requested = Signal()
    raw_hid_report = Signal(str, bytes)
    notification_requested = Signal(str, str, str)

    def __init__(
        self, settings, controllers_page, hotkey_page, *,
        vigem_available: bool | None = None,
        theme_switch: QWidget | None = None,
    ):
        super().__init__()
        self.setObjectName("controllerEmulationPage")
        self._raw_hid_report_lock = threading.Lock()
        self._last_raw_hid_emit_at = 0.0
        self._raw_hid_monitor_active = False
        layout_dashboard = QVBoxLayout(self)
        layout_dashboard.setContentsMargins(16, 14, 16, 14)
        layout_dashboard.setSpacing(0)
        self.controllers_page = controllers_page
        hid.hid_manager = HIDManager(settings.get_poll_interval_ms() / 1000.0)
        self.hotkey_page = hotkey_page
        self.mappers: dict = {}
        self._battery_monitors: dict[object, Mapper] = {}
        self._mapping_records: dict[int, dict] = {}
        self._path_records: dict[object, int] = {}
        self._lightbar_outputs: dict[object, DualSenseLightbar] = {}
        self._remote_device_items: dict[str, QListWidgetItem] = {}
        self._remote_device_widgets: dict[str, RemoteDeviceRow] = {}
        self.web_remote_service = None
        self.settings = settings
        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.setInterval(1000)
        self._reconnect_timer.timeout.connect(self._try_reconnect)
        self._reconnect_timer_active = False
        self._mapping_state_timer = QTimer(self)
        self._mapping_state_timer.setInterval(750)
        self._mapping_state_timer.timeout.connect(self._sync_mapping_states)
        self._mapping_state_timer.start()
        self.controllers_page.battery_updated.connect(self._on_battery_updated)
        hid.hid_manager.device_error.connect(self._on_device_error)
        gamepad_content = QWidget(self)
        gamepad_layout = QVBoxLayout(gamepad_content)
        gamepad_layout.setContentsMargins(0, 0, 0, 0)
        gamepad_layout.setSpacing(8)

        lbl_dashboard = QLabel("Controller Emulation")
        lbl_dashboard.setProperty("uiRole", "pageTitle")
        lbl_dashboard.setAlignment(Qt.AlignLeft)

        page_subtitle = QLabel(
            "Manage physical controllers and mobile devices from one place."
        )
        page_subtitle.setProperty("uiRole", "muted")
        page_subtitle.setWordWrap(True)

        emu_label = QLabel("Connected and configured devices")
        emu_label.setProperty("uiRole", "sectionTitle")
        emu_label.setAlignment(Qt.AlignLeft)

        self.emu_list = QListWidget()
        self.emu_list.setObjectName("controllerMappingsList")
        self.emu_list.setSpacing(7)

        self.hidhide_card = HidHideCard(self)

        add_btn = QPushButton("Add Controller")
        add_btn.setObjectName("addControllerAction")
        add_btn.setIcon(icon("plus", "#ffffff"))
        add_btn.setIconSize(ICON_SIZE)
        add_btn.setToolTip("Add a physical HID controller and configure its virtual output.")
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setProperty("uiRole", "primary")
        add_btn.setMinimumHeight(62)
        add_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        add_btn.clicked.connect(self.open_add_controller_dialog)
        add_btn.setStyleSheet("""
            QPushButton#addControllerAction {
                background: #286fc5;
                color: #ffffff;
                border: 1px solid #70b0ff;
                border-radius: 12px;
                padding: 10px 20px;
                font-size: 15px;
                font-weight: 800;
                text-align: left;
            }
            QPushButton#addControllerAction:hover {
                background: #347dd4;
                border-color: #9acaff;
            }
            QPushButton#addControllerAction:pressed {
                background: #205cae;
            }
        """)

        mobile_btn = QPushButton("Remote Companion")
        mobile_btn.setObjectName("mobileCompanionAction")
        mobile_btn.setIcon(icon("mobile-screen-button", "#eaffff"))
        mobile_btn.setIconSize(ICON_SIZE)
        mobile_btn.setToolTip(
            "Connect a phone or tablet using a secure QR-code pairing session."
        )
        mobile_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        mobile_btn.setMinimumHeight(62)
        mobile_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        mobile_btn.clicked.connect(self._start_mobile_pairing)
        self._mobile_button = mobile_btn
        mobile_btn.setStyleSheet("""
            QPushButton#mobileCompanionAction {
                background: #176461;
                color: #eaffff;
                border: 1px solid #50aaa8;
                border-radius: 12px;
                padding: 10px 20px;
                font-size: 15px;
                font-weight: 800;
                text-align: left;
            }
            QPushButton#mobileCompanionAction:hover {
                background: #20756e;
                border-color: #7bd0ca;
            }
            QPushButton#mobileCompanionAction:pressed {
                background: #123d43;
            }
        """)

        page_heading = QHBoxLayout()
        page_heading.setContentsMargins(0, 0, 0, 0)
        page_heading.setSpacing(12)
        page_heading.addWidget(lbl_dashboard)
        page_heading.addStretch(1)
        if theme_switch is not None:
            page_heading.addWidget(
                theme_switch, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        gamepad_layout.addLayout(page_heading)
        gamepad_layout.addWidget(page_subtitle)
        gamepad_layout.addSpacing(8)

        controller_actions = QHBoxLayout()
        controller_actions.setSpacing(12)
        controller_actions.addWidget(add_btn, 1)
        controller_actions.addWidget(mobile_btn, 1)
        gamepad_layout.addLayout(controller_actions)

        gamepad_layout.addWidget(emu_label)
        self.emu_list.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        gamepad_layout.addWidget(self.emu_list, 1)

        self.vigem_gate = VigemGate(gamepad_content)
        self.vigem_gate.recheck_requested.connect(self.vigem_recheck_requested.emit)
        self.vigem_gate.set_vigem_available(
            is_vigem_installed() if vigem_available is None else vigem_available
        )
        # Keep HidHide below the emulation controls in the same resizable page.
        self.content_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.content_splitter.setObjectName("controllerContentSplitter")
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.setHandleWidth(7)
        self.content_splitter.addWidget(self.vigem_gate)
        self.content_splitter.addWidget(self.hidhide_card)
        self.content_splitter.setCollapsible(0, False)
        self.content_splitter.setCollapsible(1, False)
        self.content_splitter.setStretchFactor(0, 5)
        self.content_splitter.setStretchFactor(1, 1)
        self.content_splitter.setSizes([520, 64])
        layout_dashboard.addWidget(self.content_splitter, 1)
        self._disable_page_focus()

    @staticmethod
    def _disable_widget_focus(root: QWidget) -> None:
        """Disable keyboard focus while preserving normal mouse interaction."""
        root.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for child in root.findChildren(QWidget):
            child.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _disable_page_focus(self) -> None:
        self._disable_widget_focus(self)

    def apply_theme(self, theme_name: str | None = None) -> None:
        # Keep the icon color consistent with the button's fixed teal surface.
        self._mobile_button.setIcon(icon("mobile-screen-button", "#eaffff"))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._restore_battery_indicators()

    def _restore_battery_indicators(self) -> None:
        """Reapply cached HID battery telemetry whenever this page is shown."""
        cached_states = getattr(self.controllers_page, "battery_states", {})
        for record in self._mapping_records.values():
            if record.get("waiting"):
                continue

            path = record.get("path")
            widget = record.get("widget")
            if path is None or widget is None:
                continue

            battery = cached_states.get(path)
            if battery is None:
                mapper = self.mappers.get(path) or self._battery_monitors.get(path)
                battery = getattr(mapper, "_last_battery", None)

            if battery is None:
                continue

            try:
                percent, charging = int(battery[0]), bool(battery[1])
            except (TypeError, ValueError, IndexError):
                continue

            controller_type = self._controller_type(record.get("last_device") or {})
            if controller_type in {"Dualsense", "Dualshock4"} and not 1 <= percent <= 100:
                continue

            widget.set_battery(percent, charging)

    def set_vigem_available(self, available: bool) -> None:
        self.vigem_gate.set_vigem_available(available)

    def _get_hidhide_devices(self) -> list[dict]:
        """Return supported connected HID devices for HidHide integration."""
        devices = hid.hid_manager.scan_devices() or []
        supported = []
        seen_paths = set()

        for device in devices:
            vid = self._device_id(device.get("vendor_id"))
            pid = self._device_id(device.get("product_id"))
            is_supported = (
                (vid == 0x054C and pid in (0x05C4, 0x09CC, 0x0CE6, 0x0DF2))
                or (vid == 0x10C4 and pid == 0x82C0)
            )
            if not is_supported:
                continue
            path = str(device.get("path") or "")
            if path and path not in seen_paths:
                seen_paths.add(path)
                supported.append(device)

        return supported

    def _scan_addable_hid_devices(self) -> tuple[list[str], list[dict]]:
        """Return supported connected HID controllers and their matching device records."""
        labels: list[str] = []
        paths: list[dict] = []
        devices = hid.hid_manager.scan_devices() or []
        name_counts: dict[str, int] = {}

        def as_int(value):
            try:
                return int(value) if isinstance(value, int) else int(str(value), 0)
            except (TypeError, ValueError):
                try:
                    return int(value)
                except (TypeError, ValueError):
                    return None

        for device in devices:
            if not is_preferred_sony_gamepad_interface(device):
                logger.debug(
                    "Skipping non-gamepad Sony USB HID collection: "
                    "usage_page=%s usage=%s interface=%s",
                    device.get("usage_page"),
                    device.get("usage"),
                    device.get("interface_number"),
                )
                continue

            vendor_id = as_int(device.get("vendor_id"))
            product_id = as_int(device.get("product_id"))
            if vendor_id == 0x054C and product_id in (0x05C4, 0x09CC):
                name = "Dualshock4 (PS4 Controller)"
            elif vendor_id == 0x054C and product_id == 0x0CE6:
                name = "Dualsense (PS5 Controller)"
            elif vendor_id == 0x054C and product_id == 0x0DF2:
                name = "DualSense Edge (PS5 Controller)"
            elif vendor_id == 0x10C4 and product_id == 0x82C0:
                name = "UnoJoy Controller (Arduino)"
            elif is_wiimote_device(device):
                name = device.get("product_string") or "Nintendo Wii Remote"
            else:
                continue

            count = name_counts.get(name, 0)
            name_counts[name] = count + 1
            labels.append(name if count == 0 else f"{name} ({count})")
            paths.append(device)

        return list(reversed(labels)), list(reversed(paths))

    def open_add_controller_dialog(self):
        dialog = AddControllerDialog(self, language=self.settings.get_ui_language())
        dialog.add_output("Emulate Xbox")
        dialog.emu_list.setCurrentRow(0)
        hid_path_list: list[dict] = []

        def refresh_hid_devices() -> None:
            nonlocal hid_path_list
            labels, hid_path_list = self._scan_addable_hid_devices()
            dialog.set_hid_devices(labels)

        dialog.refresh_requested.connect(refresh_hid_devices)
        refresh_hid_devices()

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        hid_choice, emu_choice = dialog.get_selections()
        if not (hid_choice and emu_choice):
            return

        selected_index = dialog.hid_list.currentRow()
        device = (
            hid_path_list[selected_index]
            if 0 <= selected_index < len(hid_path_list)
            else None
        )
        added = self.add_emulated_mapping(hid_choice, emu_choice, device)
        if not added:
            return

        if not device:
            logger.warning("Selected HID could not be mapped to a device entry")

    def set_web_remote_service(self, service) -> None:
        """Attach the embedded Web Companion service to the unified device list."""
        if self.web_remote_service is service:
            return
        if self.web_remote_service is not None:
            try:
                self.web_remote_service.mobile_session_added.disconnect(self._add_remote_device_row)
                self.web_remote_service.mobile_session_removed.disconnect(self._remove_remote_device_row)
            except (RuntimeError, TypeError):
                pass
        self.web_remote_service = service
        if service is None:
            return
        service.mobile_session_added.connect(self._add_remote_device_row)
        service.mobile_session_removed.connect(self._remove_remote_device_row)
        for session in service.sessions_snapshot():
            self._add_remote_device_row(session)

    def _open_remote_permissions(self, session_id: str) -> None:
        if self.web_remote_service is not None:
            self.web_remote_service.open_session_permissions_dialog(session_id, self)

    def _start_mobile_pairing(self) -> None:
        if self.web_remote_service is None:
            QMessageBox.warning(
                self, "Mobile connection unavailable",
                "The integrated Web Companion service is not available.",
            )
            return

        dialog = MobilePairingDialog(self.web_remote_service, self)
        result = dialog.exec()
        session = dialog.connected_session
        if result == QDialog.DialogCode.Accepted and session:
            self._add_remote_device_row(session)
            MobileConnectedDialog(
                str(session.get("name") or "Mobile Device"), self
            ).exec()

    def _add_remote_device_row(self, session: dict) -> None:
        session_id = str(session.get("session_id") or "")
        if not session_id or session_id in self._remote_device_items:
            return

        item = QListWidgetItem()
        widget = RemoteDeviceRow(session, self.emu_list)
        widget.disconnect_requested.connect(self._disconnect_remote_device)
        widget.permissions_requested.connect(self._open_remote_permissions)
        item.setSizeHint(widget.sizeHint())
        item.setData(
            Qt.ItemDataRole.UserRole,
            {"source": "remote", "session_id": session_id},
        )
        self.emu_list.addItem(item)
        self.emu_list.setItemWidget(item, widget)
        self._remote_device_items[session_id] = item
        self._remote_device_widgets[session_id] = widget
        self._disable_page_focus()

    def _remove_remote_device_row(self, session_id: str) -> None:
        session_id = str(session_id)
        item = self._remote_device_items.pop(session_id, None)
        self._remote_device_widgets.pop(session_id, None)
        if item is None:
            return
        for index in range(self.emu_list.count()):
            if self.emu_list.item(index) is item:
                self.emu_list.takeItem(index)
                break

    def _disconnect_remote_device(self, session_id: str) -> None:
        widget = self._remote_device_widgets.get(session_id)
        if widget is not None:
            widget.set_busy(True)
        if self.web_remote_service is None:
            self._remove_remote_device_row(session_id)
            return
        self.web_remote_service.disconnect_mobile_session(session_id)

    def add_emulated_mapping(self, hid_choice: str, emu: str, device: Optional[dict] = None) -> bool:
        new_path = device.get("path") if device else None

        for i in range(self.emu_list.count()):
            existing_item = self.emu_list.item(i)
            existing_data = existing_item.data(Qt.UserRole)
            # Remote companion rows store a dict in UserRole; physical HID
            # mappings store a tuple. They share the list but not this schema.
            if not isinstance(existing_data, (tuple, list)) or len(existing_data) < 2:
                continue
            existing_device = existing_data[0]
            existing_display = existing_data[1]

            if new_path and existing_device and existing_device.get("path") == new_path:
                self.emu_list.setCurrentItem(existing_item)
                QMessageBox.information(self, "Already added",
                                        f"Device '{hid_choice}' is already in the emulated devices list.")
                return False

            if not new_path and existing_display == hid_choice:
                self.emu_list.setCurrentItem(existing_item)
                QMessageBox.information(self, "Already added",
                                        f"HID '{hid_choice}' is already in the emulated devices list.")
                return False

        item = QListWidgetItem()
        widget = EmuListItemWidget(hid_choice, emu, device=device)

        item.setSizeHint(widget.sizeHint())
        item.setData(Qt.UserRole, (device, hid_choice, emu))

        self.emu_list.addItem(item)
        self.emu_list.setItemWidget(item, widget)
        self._disable_page_focus()

        widget.emulate_requested.connect(self._on_emulate_requested)
        widget.delete_requested.connect(lambda w=widget, i=item: self._on_delete_requested(w, i))
        widget.lightbar_requested.connect(self._on_lightbar_requested)
        touchpad_handler = getattr(self, "_on_touchpad_requested", None)
        if callable(touchpad_handler):
            widget.touchpad_requested.connect(touchpad_handler)
        layout_handler = getattr(self, "_on_layout_requested", None)
        if callable(layout_handler):
            widget.layout_requested.connect(layout_handler)
        wiimote_handler = getattr(self, "_on_wiimote_requested", None)
        if callable(wiimote_handler):
            widget.wiimote_requested.connect(wiimote_handler)

        # A newly configured, already-detected controller is immediately ready
        # for use. The same button then becomes Stop if the user wants to pause it.
        self.emu_list.setCurrentItem(item)
        widget.set_running(True)
        self._on_emulate_requested(hid_choice, emu, widget)

        return True

    def _find_item_by_widget(self, widget: EmuListItemWidget) -> Optional[QListWidgetItem]:
        for i in range(self.emu_list.count()):
            it = self.emu_list.item(i)
            if self.emu_list.itemWidget(it) is widget:
                return it
        return None

    def _find_device_by_display_name(self, display_name: str) -> Optional[dict]:
        devices = getattr(hid.hid_manager, "devices", None) or hid.hid_manager.scan_devices() or []
        base_name = display_name.split(" (")[0]
        for dev in devices:
            if not is_preferred_sony_gamepad_interface(dev):
                continue
            name = dev.get("product_string") or f"VID_{dev.get('vendor_id')}_PID_{dev.get('product_id')}"
            if base_name == name:
                return dev
        return None

    @staticmethod
    def _device_id(value) -> Optional[int]:
        try:
            return int(value) if isinstance(value, int) else int(str(value), 0)
        except (TypeError, ValueError):
            try:
                return int(value)
            except (TypeError, ValueError):
                return None

    def _controller_type(self, device: dict) -> str:
        vid = self._device_id(device.get("vendor_id"))
        pid = self._device_id(device.get("product_id"))
        if vid == 0x054C and pid in (0x05C4, 0x09CC):
            return "Dualshock4"
        if vid == 0x054C and pid in (0x0CE6, 0x0DF2):
            return "Dualsense"
        if vid == 0x10C4 and pid == 0x82C0:
            return "Unojoy"
        if is_wiimote_device(device):
            return "WiiRemote"
        return "Generic"

    def _auto_reconnect_enabled(self) -> bool:
        try:
            return bool(self.settings.get_auto_reconnect())
        except Exception:
            return True

    def _lightbar_settings_for_device(self, device: dict) -> tuple[str, dict]:
        stable_id = stable_controller_id(
            device.get("vendor_id"),
            device.get("product_id"),
            device.get("path"),
            device.get("serial_number"),
        )
        return stable_id, self.settings.get_controller_lightbar_settings(stable_id)

    def _get_lightbar_output(self, device: dict, stable_id=None):
        if not is_dualsense_device(
            device.get("vendor_id"), device.get("product_id")
        ):
            return None
        path = device.get("path")
        if not path:
            return None
        current = self._lightbar_outputs.get(path)
        if current is not None:
            return current

        if stable_id is None:
            stable_id, _ = self._lightbar_settings_for_device(device)
        if not self.settings.has_controller_lightbar_settings(stable_id):
            return None

        output = DualSenseLightbar(
            path,
            transport=device.get("transport") or device.get("bus_type"),
            controller_key=stable_id,
            device_info=device,
            debug=self.settings.get_developer_debug(),
        )
        self._lightbar_outputs[path] = output
        return output

    def _on_lightbar_requested(self, widget: EmuListItemWidget) -> None:
        item = self._find_item_by_widget(widget)
        stored = item.data(Qt.UserRole) if item is not None else None
        device = (stored or (None,))[0]
        if not device:
            key = id(item) if item is not None else None
            record = self._mapping_records.get(key)
            device = (record or {}).get("last_device")
        if not device:
            return

        stable_id, current = self._lightbar_settings_for_device(device)
        dialog = DualSenseLightbarDialog(
            widget.hid,
            current,
            language=self.settings.get_ui_language(),
            parent=self,
        )
        if dialog.exec() != QDialog.Accepted:
            return

        updated = dialog.get_settings()
        self.settings.set_controller_lightbar_settings(stable_id, updated)
        self.settings.save()
        output = self._get_lightbar_output(device, stable_id)
        if output is None:
            return

        path = device.get("path")
        mapper = self.mappers.get(path)
        if mapper is not None:
            mapper.configure_lightbar(updated)
        else:
            battery_state = getattr(self.controllers_page, "battery_states", {}).get(path)
            color, enabled = resolve_lightbar_color(updated, battery_state)
            output.set_color(color, enabled=enabled)

    def _touchpad_settings_for_device(self, device: dict) -> tuple[str, dict]:
        stable_id = stable_controller_id(
            device.get("vendor_id"),
            device.get("product_id"),
            device.get("path"),
            device.get("serial_number"),
        )
        return stable_id, self.settings.get_controller_touchpad_settings(stable_id)

    def _on_touchpad_requested(self, widget: EmuListItemWidget) -> None:
        item = self._find_item_by_widget(widget)
        stored = item.data(Qt.UserRole) if item is not None else None
        device = (stored or (None,))[0]
        if not device:
            record = self._mapping_records.get(id(item)) if item is not None else None
            device = (record or {}).get("last_device")
        if not device:
            return

        stable_id, current = self._touchpad_settings_for_device(device)
        dialog = DualSenseTouchpadDialog(widget.hid, current, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        updated = dialog.get_settings()
        try:
            self.settings.set_controller_touchpad_settings(stable_id, updated)
            self.settings.save()
        except Exception as exc:
            logger.exception("Could not save DualSense touchpad settings")
            QMessageBox.critical(
                self,
                "Touchpad settings failed",
                f"The touchpad settings could not be saved.\\n{exc}",
            )
            return

        mapper = self.mappers.get(device.get("path"))
        if mapper is not None:
            mapper.configure_touchpad(updated)
        self.notification_requested.emit(
            "Touchpad settings saved",
            f"Touchpad mouse settings for {widget.hid} have been saved.",
            "success",
        )

    def reload_controller_layouts(self) -> None:
        """Re-apply per-controller layout and device settings to active mappers."""
        for record in list(self._mapping_records.values()):
            if record.get("waiting"):
                continue
            device = record.get("last_device") or {}
            path = record.get("path")
            mapper = self.mappers.get(path)
            if mapper is None or not device:
                continue

            stable_id = stable_controller_id(
                device.get("vendor_id"),
                device.get("product_id"),
                device.get("path"),
                device.get("serial_number"),
            )
            try:
                layout = self.settings.get_controller_layout_settings(stable_id)
            except (AttributeError, TypeError):
                layout = {}
            mapper.configure_layout(layout)

            try:
                mapper.configure_gyro(
                    self.settings.get_controller_gyro_settings(stable_id)
                )
            except (AttributeError, TypeError):
                logger.debug("Could not reload controller gyro settings", exc_info=True)

            try:
                mapper.configure_lightbar(
                    self.settings.get_controller_lightbar_settings(stable_id)
                )
            except (AttributeError, TypeError):
                logger.debug("Could not reload controller lightbar settings", exc_info=True)

            if is_dualsense_device(
                device.get("vendor_id"), device.get("product_id")
            ):
                try:
                    mapper.configure_touchpad(
                        self.settings.get_controller_touchpad_settings(stable_id)
                    )
                except (AttributeError, TypeError):
                    logger.debug(
                        "Could not reload DualSense touchpad settings", exc_info=True
                    )

    def _on_layout_requested(self, widget: EmuListItemWidget) -> None:
        """Edit, persist, and apply the layout for one physical controller."""
        item = self._find_item_by_widget(widget)
        stored = item.data(Qt.UserRole) if item is not None else None
        device = (stored or (None,))[0]
        if not device:
            record = self._mapping_records.get(id(item)) if item is not None else None
            device = (record or {}).get("last_device")
        if not device:
            QMessageBox.warning(
                self, "Controller unavailable",
                "Connect this controller before editing its input layout.",
            )
            return

        stable_id = stable_controller_id(
            device.get("vendor_id"),
            device.get("product_id"),
            device.get("path"),
            device.get("serial_number"),
        )
        controller_type = self._controller_type(device)
        try:
            current_layout = self.settings.get_controller_layout_settings(stable_id)
        except (AttributeError, TypeError):
            current_layout = {}
        try:
            legacy_joystick_inversion = self.settings.get_joystick_invertion()
        except (AttributeError, TypeError):
            legacy_joystick_inversion = ((False, False), (False, False))
        current_layout = merge_legacy_joystick_inversion(
            current_layout, legacy_joystick_inversion
        )

        dialog = ControllerLayoutDialog(
            widget.hid,
            controller_type,
            current_layout,
            language=self.settings.get_ui_language(),
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        updated = dialog.get_layout()
        try:
            self.settings.set_controller_layout_settings(stable_id, updated)
            self.settings.save()
        except Exception as exc:
            logger.exception("Could not save controller layout")
            QMessageBox.critical(
                self, "Layout save failed",
                f"The controller layout could not be saved.\n{exc}",
            )
            return

        path = device.get("path")
        mapper = self.mappers.get(path)
        if mapper is not None:
            mapper.configure_layout(updated)

        profile_saved = True
        profile_manager = getattr(self.window(), "profile_manager", None)
        if profile_manager is not None:
            try:
                active_profile = profile_manager.get_active_profile_name()
                if active_profile:
                    profile_saved = profile_manager.save_controller_layout(
                        stable_id, updated, profile_name=active_profile
                    )
                else:
                    profile_saved = False
            except Exception:
                logger.exception(
                    "Could not save controller layout into the active profile"
                )
                profile_saved = False

        if not profile_saved:
            QMessageBox.warning(
                self,
                "Profile update failed",
                "The layout was saved to application settings, but could not be "
                "saved to the active profile.",
            )

        if profile_saved:
            self.notification_requested.emit(
                "Controller layout saved",
                f"The input layout for {widget.hid} has been saved to the active profile.",
                "success",
            )
        else:
            self.notification_requested.emit(
                "Layout saved to settings",
                f"The input layout for {widget.hid} was saved to application settings only.",
                "warning",
            )

    def _on_wiimote_requested(self, widget: EmuListItemWidget) -> None:
        """Open live Wii Remote diagnostics and persist this device's options."""
        item = self._find_item_by_widget(widget)
        stored = item.data(Qt.UserRole) if item is not None else None
        device = (stored or (None,))[0]
        if not device and item is not None:
            record = self._mapping_records.get(id(item))
            device = (record or {}).get("last_device")
        if not device:
            QMessageBox.warning(self, "Wii Remote unavailable", "Connect this Wii Remote before opening its setup.")
            return
        path = device.get("path")
        mapper = self.mappers.get(path)
        if mapper is None:
            QMessageBox.warning(self, "Wii Remote stopped", "Start emulation to view live Wii Remote sensors and configure its features.")
            return
        stable_id = stable_controller_id(
            device.get("vendor_id"), device.get("product_id"),
            device.get("path"), device.get("serial_number"),
        )
        try:
            current = self.settings.get_controller_wiimote_settings(stable_id)
        except Exception:
            current = {}
        dialog = WiiRemoteSettingsDialog(widget.hid, mapper, current, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dialog.get_settings()
        try:
            self.settings.set_controller_wiimote_settings(stable_id, updated)
            self.settings.save()
            mapper.configure_wiimote(self.settings.get_controller_wiimote_settings(stable_id))
        except Exception as exc:
            logger.exception("Could not save Wii Remote settings")
            QMessageBox.critical(self, "Wii Remote settings failed", str(exc))

    @Slot(bool)
    def set_raw_hid_monitor_active(self, active: bool) -> None:
        """Enable report delivery only while the live terminal is visible."""
        with self._raw_hid_report_lock:
            self._raw_hid_monitor_active = bool(active)
            if not active:
                self._last_raw_hid_emit_at = 0.0

    def _publish_raw_hid_report(self, controller_name: str, report: bytes) -> None:
        """Rate-limit cross-thread GUI updates to 30 reports per second globally."""
        now = time.monotonic()
        with self._raw_hid_report_lock:
            if not self._raw_hid_monitor_active:
                return
            if now - self._last_raw_hid_emit_at < (1.0 / 30.0):
                return
            self._last_raw_hid_emit_at = now
        # Emitting a Qt signal is thread-safe. Connected widgets receive the
        # queued signal on their own thread; this method never touches widgets.
        self.raw_hid_report.emit(str(controller_name), bytes(report))

    def _start_mapping(
        self,
        item: QListWidgetItem,
        widget: EmuListItemWidget,
        device: dict,
        record: Optional[dict] = None,
    ) -> bool:
        path = device.get("path")
        if not path or path in self.mappers:
            return False

        reconnecting = bool(record and record.get("waiting"))
        previous_monitor = self._battery_monitors.get(path)
        worker_was_running = path in getattr(hid.hid_manager, "_workers", {})

        try:
            controller = hid.hid_manager.start_polling(
                device.get("vendor_id"),
                device.get("product_id"),
                path,
                transport=device.get("transport") or device.get("bus_type"),
                serial_number=device.get("serial_number"),
            )
            stable_id, _ = self._lightbar_settings_for_device(device)
            lightbar_output = self._get_lightbar_output(device, stable_id)
            mapper = Mapper(
                controller,
                self._controller_type(device),
                "x360",
                self.settings,
                self.controllers_page,
                self.hotkey_page,
                lightbar_output=lightbar_output,
                raw_hid_report_callback=self._publish_raw_hid_report,
            )
        except Exception as exc:
            logger.exception("Failed to start controller mapping")
            if previous_monitor is None or not worker_was_running:
                try:
                    hid.hid_manager.stop_polling(path)
                except Exception:
                    pass
            if not worker_was_running:
                self._battery_monitors.pop(path, None)
            return False

        key = id(item)
        record = record or {
            "item": item,
            "widget": widget,
            "hid_choice": item.data(Qt.UserRole)[1],
            "emu": item.data(Qt.UserRole)[2],
            "last_device": device,
            "path": path,
            "waiting": False,
            "emulating": True,
            "battery_state": None,
            "low_battery_notified": False,
        }
        should_emulate = bool(record.get("emulating", True))
        record["last_device"] = device
        record["path"] = path
        record["waiting"] = False
        record["emulating"] = should_emulate
        record["battery_state"] = None
        record["low_battery_notified"] = False
        self._mapping_records[key] = record
        self._path_records[path] = key
        self.mappers[path] = mapper
        item.setData(
            Qt.UserRole,
            (device, record["hid_choice"], record["emu"]),
        )
        widget.set_device(device)

        wtuple = getattr(hid.hid_manager, "_workers", {}).get(path)
        if wtuple:
            _, worker, _ = wtuple
            if previous_monitor is not None and not worker_was_running:
                self._battery_monitors.pop(path, None)
                previous_monitor = None
            try:
                if previous_monitor is not None:
                    try:
                        worker.data_received.disconnect(previous_monitor.handle_hid_data)
                    except (RuntimeError, TypeError):
                        pass
                worker.data_received.connect(mapper.handle_hid_data)
                if previous_monitor is not None:
                    self._battery_monitors.pop(path, None)
                if mapper.gyro_steering is not None:
                    worker.sensor_calibration.connect(mapper.set_gyro_factory_calibration)
                    calibration = getattr(controller, "sensor_calibration", None)
                    if calibration:
                        mapper.set_gyro_factory_calibration(calibration)
            except RuntimeError:
                logger.warning("HID worker for %s was deleted before connecting signals", path)

        mapper.start()
        if not should_emulate:
            self._stop_mapping(path, keep_polling=True)
        widget.set_running(should_emulate)
        widget.set_connection_state(True)
        if reconnecting:
            controller_name = self._controller_display_name(record)
            self.notification_requested.emit(
                "Controller reconnected",
                f"{controller_name} is connected again and ready to use.",
                "success",
            )
        return True

    def _stop_mapping(self, path: str, *, keep_polling: bool = False) -> None:
        """Stop virtual output, optionally retaining HID polling for battery telemetry."""
        mapper = self.mappers.pop(path, None)
        if mapper is not None:
            try:
                mapper.stop()
            except Exception:
                logger.exception("Could not stop mapper for %s", path)

            # The emulator has already removed its ViGEm target. Reconcile
            # both UI registries now instead of waiting for their timers.
            for page in (self.controllers_page, self.hotkey_page):
                refresh = getattr(page, "refresh_list", None)
                if callable(refresh):
                    try:
                        refresh()
                    except Exception:
                        logger.exception(
                            "Could not refresh controller registry after stopping %s",
                            path,
                        )

        if keep_polling:
            if mapper is not None:
                self._battery_monitors[path] = mapper
            return

        self._path_records.pop(path, None)
        monitor = self._battery_monitors.pop(path, None)
        worker_tuple = getattr(hid.hid_manager, "_workers", {}).get(path)
        if monitor is not None and worker_tuple is not None:
            try:
                worker_tuple[1].data_received.disconnect(monitor.handle_hid_data)
            except (RuntimeError, TypeError):
                pass
        try:
            hid.hid_manager.stop_polling(path)
        except Exception:
            logger.exception("Could not stop HID polling for %s", path)

        clear_battery = getattr(self.controllers_page, "clear_battery", None)
        if callable(clear_battery):
            try:
                clear_battery(path)
            except Exception:
                logger.debug("Could not clear battery state for %s", path, exc_info=True)

    def _on_emulate_requested(self, hid_choice: str, emu: str, widget: EmuListItemWidget):
        item = self._find_item_by_widget(widget)
        if item is None:
            logger.warning("Could not locate QListWidgetItem for controller widget")
            widget.set_running(False)
            return
        stored = item.data(Qt.UserRole) or (None, None, None)
        device = stored[0]
        display_name = stored[1] or hid_choice

        if not device:
            device = self._find_device_by_display_name(display_name)
            if not device:
                logger.warning("Could not match selected HID to a device")
                widget.set_running(False)
                return

        path = device.get("path")
        running = widget.is_running()
        key = id(item)

        if running:
            record = self._mapping_records.get(key)
            if record is not None and record.get("waiting"):
                record["emulating"] = True
                self._ensure_reconnect_timer()
                return
            if record is not None:
                record["emulating"] = True
            if path in self.mappers:
                # The mapper registry is authoritative. Repair stale button text
                # instead of allowing a duplicate start/stop request.
                widget.set_running(True)
                widget.set_connection_state(True)
                return
            if self._start_mapping(item, widget, device, record=record):
                widget.set_running(True)
                widget.set_connection_state(True)
                self._ensure_reconnect_timer()
                active_record = self._mapping_records.get(key) or record or {}
                controller_name = self._controller_display_name(active_record)
                self.notification_requested.emit(
                    "Controller emulation started",
                    f"{controller_name} is now mapped to a virtual Xbox controller.",
                    "success",
                )
            else:
                widget.set_running(False)
                self.notification_requested.emit(
                    "Controller emulation unavailable",
                    "Could not start emulation. Check that the controller is connected "
                    "and the ViGEmBus driver is available.",
                    "error",
                )

        else:
            record = self._mapping_records.get(key)
            actual_path = record.get("path") if record else path
            if record is not None and actual_path and not record.get("waiting"):
                # Keep the physical HID reader alive. The stopped Mapper now
                # decodes only battery reports until emulation is started again.
                controller_name = self._controller_display_name(record)
                self._stop_mapping(actual_path, keep_polling=True)
                record["emulating"] = False
                record["battery_state"] = None
                widget.set_running(False)
                widget.set_connection_state(True)
                self.notification_requested.emit(
                    "Controller emulation stopped",
                    f"{controller_name} is no longer mapped to a virtual Xbox controller.",
                    "info",
                )
            else:
                was_emulating = bool(actual_path and actual_path in self.mappers)
                controller_name = (
                    self._controller_display_name(record)
                    if record is not None
                    else str(display_name or "Controller")
                )
                self._mapping_records.pop(key, None)
                if actual_path:
                    self._stop_mapping(actual_path)
                widget.set_running(False)
                widget.set_connection_state(False)
                if was_emulating:
                    self.notification_requested.emit(
                        "Controller emulation stopped",
                        f"{controller_name} is no longer mapped to a virtual Xbox controller.",
                        "info",
                    )
            self._maybe_stop_reconnect_timer()

    def _sync_mapping_states(self) -> None:
        """Keep each row synchronized with the actual mapper and HID worker state."""
        workers = getattr(hid.hid_manager, "_workers", {})
        for record in list(self._mapping_records.values()):
            widget = record.get("widget")
            if widget is None:
                continue
            if record.get("waiting"):
                widget.set_running(bool(record.get("emulating", True)))
                widget.set_connection_state(False)
                continue

            path = record.get("path")
            active_mapper = bool(path and path in self.mappers)
            connected_reader = bool(path and path in workers)
            widget.set_running(active_mapper)
            widget.set_connection_state(connected_reader)

    def _on_battery_updated(self, path, percent: int, charging: bool) -> None:
        key = self._path_records.get(path)
        if key is None:
            return
        record = self._mapping_records.get(key)
        if not record or record.get("waiting"):
            return

        level = int(percent)
        controller_type = self._controller_type(record.get("last_device") or {})
        if controller_type in {"Dualsense", "Dualshock4"} and not 1 <= level <= 100:
            # Unknown Sony battery states can decode to zero. Do not present
            # them as a real 0% reading or let them affect transition alerts.
            record["widget"].set_battery(None)
            record["battery_state"] = None
            return

        record["widget"].set_battery(level, charging)
        if controller_type not in {"Dualsense", "Dualshock4"}:
            return

        previous = record.get("battery_state")
        if level <= 5 and not record.get("low_battery_notified", False):
            record["low_battery_notified"] = True
            self.notification_requested.emit(
                "Low controller battery",
                f"{self._controller_display_name(record)} is at {level}% battery.",
                "battery",
            )
        elif level > 5:
            record["low_battery_notified"] = False

        if previous is not None and not previous[1] and bool(charging):
            self.notification_requested.emit(
                "Charging started",
                f"{self._controller_display_name(record)} is charging.",
                "charging",
            )

        record["battery_state"] = (level, bool(charging))

    def _on_device_error(self, path: str, message: str) -> None:
        key = self._path_records.get(path)
        if key is None:
            return

        record = self._mapping_records.get(key)
        if not record:
            return
        if record.get("waiting"):
            return

        # Mark the transition first so duplicate worker errors cannot enqueue
        # multiple disconnect notifications while cleanup is in progress.
        should_reconnect = self._auto_reconnect_enabled()
        should_emulate = bool(
            record.get("emulating", record["widget"].is_running())
        )
        record["waiting"] = should_reconnect
        record["emulating"] = should_emulate
        record["battery_state"] = None
        record["low_battery_notified"] = False
        logger.warning("Controller device lost at %s: %s", path, message)
        controller_name = self._controller_display_name(record)
        disconnect_message = (
            f"{controller_name} lost its connection. "
            + (
                "VPadConnect will try to reconnect automatically."
                if should_reconnect
                else "Reconnect it to resume emulation."
            )
        )
        self.notification_requested.emit(
            "Controller disconnected",
            disconnect_message,
            "warning",
        )
        self._stop_mapping(path)
        self._stop_lightbar_output(path)
        record["path"] = None
        record["widget"].set_running(bool(record.get("emulating")))
        record["widget"].set_connection_state(False)
        record["widget"].set_battery(None)
        if should_reconnect:
            self._ensure_reconnect_timer()

    @staticmethod
    def _controller_display_name(record: dict) -> str:
        """Return a visible device name, ignoring empty/whitespace-only metadata."""
        device = record.get("last_device") or {}
        candidates = (
            record.get("hid_choice"),
            getattr(record.get("widget"), "hid", None),
            device.get("product_string"),
            device.get("manufacturer_string"),
        )
        for candidate in candidates:
            if candidate is None:
                continue
            name = " ".join(
                str(candidate).replace("\x00", " ").replace("\u200b", "").split()
            )
            if name:
                return name
        return "Controller"

    def _ensure_reconnect_timer(self) -> None:
        if not self._reconnect_timer_active:
            self._reconnect_timer.start()
            self._reconnect_timer_active = True

    def _maybe_stop_reconnect_timer(self) -> None:
        if any(record.get("waiting") for record in self._mapping_records.values()):
            return
        if self._reconnect_timer_active:
            self._reconnect_timer.stop()
            self._reconnect_timer_active = False

    def _is_matching_device(self, expected: dict, candidate: dict) -> bool:
        if self._device_id(expected.get("vendor_id")) != self._device_id(candidate.get("vendor_id")):
            return False
        if self._device_id(expected.get("product_id")) != self._device_id(candidate.get("product_id")):
            return False

        serial = expected.get("serial_number")
        candidate_serial = candidate.get("serial_number")
        return not serial or not candidate_serial or serial == candidate_serial

    def _try_reconnect(self) -> None:
        waiting = [
            record for record in self._mapping_records.values()
            if record.get("waiting")
        ]
        if not waiting:
            self._maybe_stop_reconnect_timer()
            return

        try:
            devices = hid.hid_manager.scan_devices() or []
        except Exception as exc:
            logger.exception("Controller reconnect scan failed")
            return

        occupied_paths = set(self.mappers)
        for record in waiting:
            expected = record.get("last_device") or {}
            candidate = next(
                (
                    dev for dev in devices
                    if dev.get("path") not in occupied_paths
                    and is_preferred_sony_gamepad_interface(dev)
                    and self._is_matching_device(expected, dev)
                ),
                None,
            )
            if candidate is None:
                continue

            if self._start_mapping(
                record["item"], record["widget"], candidate, record=record
            ):
                occupied_paths.add(candidate.get("path"))

        self._maybe_stop_reconnect_timer()

    def _on_delete_requested(self, widget: EmuListItemWidget, item: QListWidgetItem):
        stored_data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(stored_data, dict) and stored_data.get("source") == "remote":
            self._disconnect_remote_device(str(stored_data.get("session_id") or ""))
            return

        key = id(item)
        record = self._mapping_records.pop(key, None)
        was_emulating = bool(
            record and record.get("emulating", False) and not record.get("waiting")
        )
        controller_name = self._controller_display_name(record) if record else "Controller"
        stored = item.data(Qt.UserRole) or (None, None, None)
        device = stored[0] or (record or {}).get("last_device")
        path = (record or {}).get("path") or (device or {}).get("path")
        if path:
            self._stop_mapping(path)
            self._stop_lightbar_output(path)

        if was_emulating:
            self.notification_requested.emit(
                "Controller mapping removed",
                f"The mapping for {controller_name} has been removed from VPadConnect.",
                "info",
            )

        for i in range(self.emu_list.count()):
            if self.emu_list.item(i) is item:
                self.emu_list.takeItem(i)
                break
        self._maybe_stop_reconnect_timer()

    def shutdown(self) -> None:
        self._mapping_state_timer.stop()
        for path in list(self.mappers):
            self._stop_mapping(path)
        for path in list(self._battery_monitors):
            self._stop_mapping(path)
        self._battery_monitors.clear()
        for path in list(self._lightbar_outputs):
            self._stop_lightbar_output(path)
        self._mapping_records.clear()
        self._path_records.clear()
        self._reconnect_timer.stop()
        self._reconnect_timer_active = False
        try:
            self.hidhide_card.shutdown()
        except Exception as exc:
            logger.exception("HidHide cleanup failed during controller-emulation shutdown")
        try:
            hid.hid_manager.stop_all()
        except Exception:
            pass

    def _stop_lightbar_output(self, path) -> None:
        output = self._lightbar_outputs.pop(path, None)
        if output is not None:
            output.stop()

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)
