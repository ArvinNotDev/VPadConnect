"""Compact animated dark/light theme control for the desktop header."""

from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget


class ThemeSwitchButton(QWidget):
    """A small, keyboard-accessible sun/moon control with a smooth transition."""

    themeChanged = Signal(str)

    def __init__(self, mode: str = "dark", parent=None) -> None:
        super().__init__(parent)
        self._mode = "light" if mode == "light" else "dark"
        self._progress = 1.0 if self._mode == "light" else 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(240)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._animation.valueChanged.connect(self._on_animation_value)

        self.setFixedSize(38, 38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._update_accessibility()

    @property
    def mode(self) -> str:
        return self._mode

    def _reduced_motion(self) -> bool:
        app = QApplication.instance()
        return bool(app.property("reducedMotion")) if app is not None else False

    def _update_accessibility(self) -> None:
        target = "dark" if self._mode == "light" else "light"
        self.setAccessibleName(f"Switch to {target} theme")
        self.setAccessibleDescription(f"Current theme: {self._mode}")
        self.setToolTip(f"Switch to {target} theme")

    def set_mode(self, mode: str, *, animate: bool = False) -> None:
        if mode not in ("dark", "light"):
            return

        target = 1.0 if mode == "light" else 0.0
        if mode == self._mode and self._animation.state() == QAbstractAnimation.State.Running:
            return
        self._mode = mode
        self._update_accessibility()

        if self._reduced_motion():
            animate = False
        if abs(self._progress - target) < 0.005:
            self._progress = target
            self._animation.stop()
        elif animate:
            self._animation.stop()
            self._animation.setStartValue(self._progress)
            self._animation.setEndValue(target)
            self._animation.start()
        else:
            self._animation.stop()
            self._progress = target
        self.update()

    def apply_theme(self, theme_name: str) -> None:
        """Keep the control synchronized when the theme changes elsewhere."""
        self.set_mode(theme_name, animate=True)

    def _on_animation_value(self, value) -> None:
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    def _toggle(self) -> None:
        mode = "light" if self._mode == "dark" else "dark"
        self.set_mode(mode, animate=True)
        self.themeChanged.emit(mode)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self._toggle()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._toggle()
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    @staticmethod
    def _draw_moon(painter: QPainter, color: QColor, cutout: QColor) -> None:
        moon = QPainterPath()
        moon.addEllipse(-7.5, -7.5, 15, 15)
        cut = QPainterPath()
        cut.addEllipse(-1.0, -10.0, 15, 15)
        painter.fillPath(moon.subtracted(cut), color)

    @staticmethod
    def _draw_sun(painter: QPainter, color: QColor) -> None:
        painter.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for angle in range(0, 360, 45):
            painter.save()
            painter.rotate(angle)
            painter.drawLine(0, -9, 0, -12)
            painter.restore()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(-4.2, -4.2, 8.4, 8.4)

    def paintEvent(self, event) -> None:
        del event
        dark = self._mode == "dark"
        progress = self._progress
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        center_x = self.width() / 2
        center_y = self.height() / 2
        if self.underMouse() or self.hasFocus():
            hover = QColor("#273448" if dark else "#e8edf6")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(hover)
            painter.drawEllipse(2, 2, self.width() - 4, self.height() - 4)

        painter.save()
        painter.translate(center_x, center_y)
        painter.rotate(-16.0 + progress * 32.0)

        moon_color = QColor("#cbd8f7" if dark else "#596a90")
        sun_color = QColor("#e7ad4d" if dark else "#bd7b25")
        cutout = QColor("#273448" if dark else "#e8edf6")

        if progress < 1.0:
            painter.save()
            painter.setOpacity(1.0 - progress)
            self._draw_moon(painter, moon_color, cutout)
            painter.restore()
        if progress > 0.0:
            painter.save()
            painter.setOpacity(progress)
            self._draw_sun(painter, sun_color)
            painter.restore()

        painter.restore()
        painter.end()
