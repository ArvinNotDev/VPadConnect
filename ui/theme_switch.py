"""Compact sun/moon control for the desktop caption."""
from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QSize, QVariantAnimation
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QToolButton

from ui.animations import animations_enabled
from ui.desktop_palette import desktop_palette
from ui.i18n import tr
from ui.icons import icon


class ThemeSwitch(QToolButton):
    def __init__(self, theme: str, language: str, parent=None):
        super().__init__(parent)
        self.setObjectName("theme_switch")
        self.setFixedSize(36, 36)
        self._theme = theme
        self._previous_theme = theme
        self._language = language
        self._motion = QVariantAnimation(self)
        self._motion.setDuration(185)
        self._motion.setStartValue(0.0)
        self._motion.setEndValue(1.0)
        self._motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._motion.valueChanged.connect(lambda _: self.update())
        self.set_language(language)

    def set_language(self, language: str) -> None:
        self._language = language
        label = tr("Switch to light theme" if self._theme == "dark" else "Switch to dark theme", language)
        self.setToolTip(label)
        self.setAccessibleName(label)

    def apply_theme(self, theme: str) -> None:
        if theme == self._theme:
            return
        self._motion.stop()
        self._previous_theme, self._theme = self._theme, theme
        self.set_language(self._language)
        if animations_enabled() and self.isVisible():
            self._motion.start()
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(self.width() / 2, self.height() / 2)
        progress = float(self._motion.currentValue()) if self._motion.state() == QAbstractAnimation.State.Running else 1.0
        colors = desktop_palette()
        for theme, opacity, angle in (
            (self._previous_theme, 1.0 - progress, -30 * progress),
            (self._theme, progress, 30 * (1.0 - progress)),
        ):
            if opacity <= 0.0:
                continue
            painter.save()
            painter.setOpacity(opacity)
            painter.rotate(angle)
            glyph = icon("moon" if theme == "dark" else "sun", colors.accent_text)
            painter.drawPixmap(-8, -8, glyph.pixmap(QSize(16, 16), self.devicePixelRatioF()))
            painter.restore()
        painter.end()
