"""Theme control and circular reveal animation for the desktop caption."""

from math import hypot

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QToolButton, QWidget

from ui.animations import animations_enabled
from ui.desktop_palette import desktop_palette
from ui.i18n import tr
from ui.icons import icon


class ThemeSwitch(QToolButton):
    """Compact, animated sun/moon button with a legible hit target."""

    def __init__(self, theme: str, language: str, parent=None):
        super().__init__(parent)
        self.setObjectName("theme_switch")
        self.setFixedSize(52, 52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme = "light" if theme == "light" else "dark"

        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setOffset(0, 2)
        self._shadow.setBlurRadius(7)
        self.setGraphicsEffect(self._shadow)
        self._hover_progress = 0.0
        self._hover_motion = QVariantAnimation(self)
        self._hover_motion.setDuration(190)
        self._hover_motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_motion.valueChanged.connect(self._set_hover_progress)
        self._set_hover_progress(0.0)
        self._previous_theme = self._theme
        self._language = language
        self._motion = QVariantAnimation(self)
        self._motion.setDuration(320)
        self._motion.setStartValue(0.0)
        self._motion.setEndValue(1.0)
        self._motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._motion.valueChanged.connect(lambda _value: self.update())
        self.set_language(language)

    def _set_hover_progress(self, value) -> None:
        self._hover_progress = float(value)
        color = QColor(desktop_palette().accent_text)
        color.setAlpha(round(30 + 95 * self._hover_progress))
        self._shadow.setColor(color)
        self._shadow.setBlurRadius(7 + 13 * self._hover_progress)
        self._shadow.setOffset(0, 2 + 2 * self._hover_progress)
        self.update()

    def _animate_hover(self, hovered: bool) -> None:
        if not animations_enabled():
            self._set_hover_progress(1.0 if hovered else 0.0)
            return
        self._hover_motion.stop()
        self._hover_motion.setStartValue(self._hover_progress)
        self._hover_motion.setEndValue(1.0 if hovered else 0.0)
        self._hover_motion.start()

    def enterEvent(self, event) -> None:
        self._animate_hover(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate_hover(False)
        super().leaveEvent(event)

    def set_language(self, language: str) -> None:
        self._language = language
        label = tr(
            "Switch to light theme" if self._theme == "dark" else "Switch to dark theme",
            language,
        )
        self.setToolTip(label)
        self.setAccessibleName(label)

    def apply_theme(self, theme: str) -> None:
        theme = "light" if theme == "light" else "dark"
        if theme == self._theme:
            return
        self._motion.stop()
        self._previous_theme, self._theme = self._theme, theme
        self.set_language(self._language)
        self._set_hover_progress(self._hover_progress)
        if animations_enabled() and self.isVisible():
            self._motion.start()
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.translate(self.width() / 2, self.height() / 2)

        progress = (
            float(self._motion.currentValue())
            if self._motion.state() == QAbstractAnimation.State.Running
            else 1.0
        )
        colors = desktop_palette()
        for theme, opacity, angle, scale in (
            (self._previous_theme, 1.0 - progress, -48.0 * progress, 0.88 + 0.12 * (1.0 - progress)),
            (self._theme, progress, 48.0 * (1.0 - progress), 0.88 + 0.12 * progress),
        ):
            if opacity <= 0.0:
                continue
            painter.save()
            painter.setOpacity(opacity)
            painter.rotate(angle)
            painter.scale(scale, scale)
            glyph = icon("moon" if theme == "dark" else "sun", colors.accent_text)
            pixmap = glyph.pixmap(QSize(24, 24), self.devicePixelRatioF())
            painter.drawPixmap(-12, -12, pixmap)
            painter.restore()
        painter.end()


class ThemeTransitionOverlay(QWidget):
    """Reveal the incoming palette from the sun/moon control across the window."""

    finished = Signal()

    def __init__(self, parent: QWidget, old_snapshot, origin):
        super().__init__(parent)
        self._snapshot = old_snapshot
        self._origin = origin
        self._radius = 0.0
        self._max_radius = hypot(parent.width(), parent.height()) + 16.0
        self.setObjectName("theme_transition_overlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setGeometry(parent.rect())

        self._animation = QVariantAnimation(self)
        self._animation.setDuration(470)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(self._max_radius)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._set_radius)
        self._animation.finished.connect(self._finish)

    def start(self) -> None:
        if not animations_enabled():
            self._finish()
            return
        self.show()
        self.raise_()
        self._animation.start()

    def cancel(self) -> None:
        self._animation.stop()
        self._finish()

    def _set_radius(self, value) -> None:
        self._radius = float(value)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        bounds = QPainterPath()
        bounds.addRect(self.rect())
        reveal = QPainterPath()
        reveal.addEllipse(
            float(self._origin.x()) - self._radius,
            float(self._origin.y()) - self._radius,
            self._radius * 2.0,
            self._radius * 2.0,
        )
        painter.setClipPath(bounds.subtracted(reveal))
        painter.drawPixmap(self.rect(), self._snapshot)

        if self._radius < self._max_radius:
            painter.setClipping(False)
            ring = QColor(desktop_palette().accent_text)
            ring.setAlpha(105)
            painter.setPen(QPen(ring, 1.3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(
                float(self._origin.x()) - self._radius,
                float(self._origin.y()) - self._radius,
                self._radius * 2.0,
                self._radius * 2.0,
            )
        painter.end()

    def _finish(self) -> None:
        self.hide()
        self.finished.emit()
        self.deleteLater()
