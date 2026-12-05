"""Polished, bounded status toasts for the Windows desktop application."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.icons import ICON_SIZE, icon


class StatusToast(QFrame):
    """Show readable, non-interactive status messages without blocking the UI."""

    DISPLAY_MS = 4200
    MAX_WIDTH = 420
    MAX_HEIGHT = 190
    MAX_QUEUE = 5
    MAX_MESSAGE_LINES = 3

    _STYLES = {
        "warning": ("triangle-exclamation", "#fbbf24"),
        "success": ("circle-check", "#4ade80"),
        "battery": ("battery-quarter", "#fb7185"),
        "charging": ("bolt", "#4ade80"),
        "error": ("triangle-exclamation", "#fb7185"),
    }
    _FALLBACK_TITLES = {
        "warning": "Attention required",
        "success": "VPadConnect",
        "battery": "Low battery",
        "charging": "Charging started",
        "error": "Something went wrong",
    }
    _FALLBACK_MESSAGES = {
        "controller disconnected": (
            "The controller connection was lost. Reconnect it to continue."
        ),
        "controller reconnected": (
            "The controller is connected again and ready to use."
        ),
    }

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("statusToast")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

        self._full_title = ""
        self._full_message = ""
        self._kind = "success"
        self._accent = self._STYLES["success"][1]

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 12, 16, 12)
        row.setSpacing(12)

        self._icon = QLabel(self)
        self._icon.setObjectName("toastIcon")
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon.setFixedSize(ICON_SIZE.width() + 10, ICON_SIZE.height() + 10)
        row.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)

        copy = QVBoxLayout()
        copy.setContentsMargins(0, 0, 0, 0)
        copy.setSpacing(4)

        self._title = QLabel(self)
        self._title.setObjectName("toastTitle")
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        self._title.setWordWrap(False)
        self._title.setAlignment(
            Qt.AlignmentFlag.AlignLeading | Qt.AlignmentFlag.AlignVCenter
        )
        self._title.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        copy.addWidget(self._title)

        self._message = QLabel(self)
        self._message.setObjectName("toastMessage")
        self._message.setTextFormat(Qt.TextFormat.PlainText)
        self._message.setWordWrap(True)
        self._message.setAlignment(
            Qt.AlignmentFlag.AlignLeading | Qt.AlignmentFlag.AlignVCenter
        )
        self._message.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        copy.addWidget(self._message)
        row.addLayout(copy, 1)

        self._queue = deque(maxlen=self.MAX_QUEUE)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._show_next)
        self.hide()

    @classmethod
    def normalize_payload(
        cls, title: str | None, message: str | None, kind: str | None = "success"
    ) -> tuple[str, str, str] | None:
        """Normalize notification input and reject completely empty events."""
        def clean_text(value: str | None) -> str:
            # Remove embedded NUL/zero-width markers that can make a QLabel or
            # native tray notification look empty despite a non-empty payload.
            raw = str(value or "").replace("\x00", " ").replace("\u200b", "").replace("\ufeff", "")
            return " ".join(raw.split())

        clean_title = clean_text(title)
        clean_message = clean_text(message)
        clean_kind = str(kind or "success").strip().lower()
        if clean_kind not in cls._STYLES:
            clean_kind = "success"
        if not clean_message and clean_title:
            clean_message = cls._FALLBACK_MESSAGES.get(
                clean_title.casefold(), ""
            )
        if not clean_title and not clean_message:
            return None
        if not clean_title:
            clean_title = cls._FALLBACK_TITLES.get(clean_kind, "VPadConnect")
        return clean_title, clean_message, clean_kind

    @staticmethod
    def _fit_wrapped_text(
        text: str, metrics: QFontMetrics, width: int, max_lines: int
    ) -> str:
        """Wrap at word boundaries and elide the final line instead of clipping."""
        words = text.split()
        if not words or width <= 12 or max_lines <= 0:
            return ""

        lines: list[str] = []
        current = ""
        for index, word in enumerate(words):
            candidate = f"{current} {word}".strip()
            if metrics.horizontalAdvance(candidate) <= width:
                current = candidate
                continue

            if len(lines) >= max_lines - 1:
                tail = " ".join(([current] if current else []) + words[index:])
                lines.append(metrics.elidedText(
                    tail, Qt.TextElideMode.ElideRight, width
                ))
                return "\n".join(lines)

            if current:
                lines.append(current)
                current = word
            else:
                lines.append(metrics.elidedText(
                    word, Qt.TextElideMode.ElideRight, width
                ))
                current = ""

        if current:
            if len(lines) >= max_lines:
                lines[-1] = metrics.elidedText(
                    f"{lines[-1]} {current}",
                    Qt.TextElideMode.ElideRight,
                    width,
                )
            else:
                lines.append(current)
        return "\n".join(lines[:max_lines])

    def notify(self, title: str, message: str, kind: str = "success") -> None:
        payload = self.normalize_payload(title, message, kind)
        if payload is None:
            return
        self._queue.append(payload)
        if not self.isVisible() and not self._timer.isActive():
            self._show_next()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return

        width = max(140, min(self.MAX_WIDTH, parent.width() - 32))
        self.setFixedWidth(width)

        # Keep notifications below the navigation/title controls where possible.
        navigation = parent.findChild(QWidget, "top_navigation")
        if navigation is not None:
            top = navigation.mapTo(
                parent, navigation.rect().bottomLeft()
            ).y() + 16
        else:
            header = parent.findChild(QWidget, "app_header")
            top = (
                header.mapTo(parent, header.rect().bottomLeft()).y() + 16
                if header is not None else 16
            )

        available_below = max(56, parent.height() - top - 12)
        max_height = min(self.MAX_HEIGHT, available_below)
        self.setMaximumHeight(max_height)

        margins = 14 + 16 + self._icon.width() + 12
        text_width = max(40, width - margins)
        title_metrics = QFontMetrics(self._title.font())
        message_metrics = QFontMetrics(self._message.font())
        full_title = self._full_title or self._title.text()
        full_message = self._full_message or self._message.text()

        self._title.setText(
            title_metrics.elidedText(
                full_title, Qt.TextElideMode.ElideRight, text_width
            )
        )
        self._title.setToolTip(
            full_title if self._title.text() != full_title else ""
        )

        if full_message:
            self._message.show()
            line_height = max(1, message_metrics.height())
            fixed_overhead = 14 + 16 + self._title.sizeHint().height() + 4
            max_lines = max(
                1,
                min(
                    self.MAX_MESSAGE_LINES,
                    (max_height - fixed_overhead) // line_height,
                ),
            )
            self._message.setMaximumHeight(max_lines * line_height + 2)
            self._message.setText(
                self._fit_wrapped_text(
                    full_message, message_metrics, text_width, max_lines
                )
            )
            self._message.setToolTip(
                full_message
                if self._message.text().replace("\n", " ") != full_message
                else ""
            )
        else:
            self._message.clear()
            self._message.setToolTip("")
            self._message.hide()
            self._message.setMaximumHeight(0)

        self.adjustSize()
        height = min(max_height, max(48, self.sizeHint().height()))
        if top + height > parent.height() - 8:
            top = max(8, parent.height() - height - 8)
        x = max(8, (parent.width() - width) // 2)
        self.setGeometry(x, max(8, top), width, height)

    def apply_theme(self, theme_name: str | None = None) -> None:
        app = QApplication.instance()
        theme = theme_name or (
            app.property("vpadTheme") if app is not None else "dark"
        )
        light = theme == "light"
        background = "#ffffff" if light else "#172438"
        border = "#d4dfed" if light else "#344762"
        title = "#263650" if light else "#edf4ff"
        message = "#536782" if light else "#aebdd1"
        icon_background = "#f2f5fa" if light else "#202f45"
        self.setStyleSheet(f"""
            QFrame#statusToast {{
                background: {background};
                border: 1px solid {border};
                border-left: 4px solid {self._accent};
                border-radius: 14px;
            }}
            QLabel {{ background: transparent; border: none; }}
            QLabel#toastIcon {{
                background: {icon_background};
                border: 1px solid {border};
                border-radius: 9px;
            }}
            QLabel#toastTitle {{
                color: {title};
                font-size: 13px;
                font-weight: 750;
            }}
            QLabel#toastMessage {{
                color: {message};
                font-size: 11px;
            }}
        """)

    def _show_next(self) -> None:
        if not self._queue:
            self.hide()
            return

        title, message, kind = self._queue.popleft()
        icon_name, color = self._STYLES.get(
            kind, self._STYLES["success"]
        )
        self._full_title = title
        self._full_message = message
        self._kind = kind
        self._accent = color

        self._title.setText(title)
        self._message.setText(message)
        self._icon.setPixmap(icon(icon_name, color).pixmap(ICON_SIZE))
        self.apply_theme()
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(self.DISPLAY_MS)

