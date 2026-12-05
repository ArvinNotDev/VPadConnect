"""Reusable snapshot-based animated QTabWidget for desktop pages."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QEasingCurve, QParallelAnimationGroup, QPropertyAnimation, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QTabWidget, QWidget


class AnimatedTabWidget(QTabWidget):
    """Animate only temporary page snapshots; keep tab bar and real page geometry fixed.

    Modes: slide_fade (default), crossfade, slide and none.
    """

    MODES = frozenset({"slide_fade", "crossfade", "slide", "none"})

    def __init__(self, parent: Optional[QWidget] = None, *, animation_mode: str = "slide_fade", duration: int = 180, distance: int = 18) -> None:
        super().__init__(parent)
        self._mode = "slide_fade"
        self._duration = max(1, int(duration))
        self._distance = max(0, int(distance))
        self._pending_index: Optional[int] = None
        self._pending_page: Optional[QWidget] = None
        self._pending_pixmap = QPixmap()
        self._transition = None
        self.tabBar().installEventFilter(self)
        self.currentChanged.connect(self._on_current_changed)
        self.set_animation_mode(animation_mode)

    def set_animation_mode(self, mode: str) -> None:
        normalized = str(mode).strip().lower()
        if normalized not in self.MODES:
            raise ValueError(f"Unknown tab animation mode: {mode!r}")
        self._mode = normalized
        if normalized == "none":
            self._finish_transition()
            self._clear_pending()

    def animation_mode(self) -> str:
        return self._mode

    def set_animation_duration(self, duration: int) -> None:
        self._duration = max(1, int(duration))

    def animation_duration(self) -> int:
        return self._duration

    def set_slide_distance(self, distance: int) -> None:
        self._distance = max(0, int(distance))

    def slide_distance(self) -> int:
        return self._distance

    def setCurrentIndex(self, index: int) -> None:
        if index == self.currentIndex():
            return
        self._capture_current_page()
        super().setCurrentIndex(index)

    def setCurrentWidget(self, widget: QWidget) -> None:
        if widget is self.currentWidget():
            return
        self._capture_current_page()
        super().setCurrentWidget(widget)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.tabBar() and event.type() in {
            QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.Wheel,
        }:
            self._capture_current_page()
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:
        if event.key() in {
            Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Left,
            Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End,
        }:
            self._capture_current_page()
        super().keyPressEvent(event)

    def _capture_current_page(self) -> None:
        self._finish_transition()
        self._clear_pending()
        page = self.currentWidget()
        self._pending_index = self.currentIndex()
        self._pending_page = page
        if page is None or not self.isVisible() or self._mode == "none":
            return
        if self._mode in {"slide", "slide_fade"} and self._distance == 0:
            return
        try:
            self._pending_pixmap = page.grab()
        except RuntimeError:
            self._pending_pixmap = QPixmap()

    def _clear_pending(self) -> None:
        self._pending_index = None
        self._pending_page = None
        self._pending_pixmap = QPixmap()

    def _on_current_changed(self, new_index: int) -> None:
        old_index, old_page, old_pixmap = (
            self._pending_index, self._pending_page, self._pending_pixmap
        )
        self._clear_pending()
        if (
            old_index is None or old_index == new_index or self._mode == "none"
            or old_page is None or old_pixmap.isNull() or not self.isVisible()
        ):
            return
        new_page = self.widget(new_index)
        if new_page is None:
            return
        try:
            new_pixmap = new_page.grab()
        except RuntimeError:
            return
        stack = new_page.parentWidget()
        if new_pixmap.isNull() or stack is None or old_page.parentWidget() is not stack:
            return

        # A higher tab index moves right in LTR and left in RTL.
        direction = 1 if new_index > old_index else -1
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            direction *= -1

        old_rect, new_rect = old_page.geometry(), new_page.geometry()
        old_overlay = self._make_overlay(stack, old_pixmap, old_rect)
        new_overlay = self._make_overlay(stack, new_pixmap, new_rect)
        effects = ()
        if self._mode in {"slide_fade", "crossfade"}:
            old_effect = QGraphicsOpacityEffect(old_overlay)
            new_effect = QGraphicsOpacityEffect(new_overlay)
            old_overlay.setGraphicsEffect(old_effect)
            new_overlay.setGraphicsEffect(new_effect)
            old_effect.setOpacity(1.0)
            new_effect.setOpacity(0.0)
            effects = (old_effect, new_effect)

        old_overlay.show()
        new_overlay.show()
        old_overlay.raise_()
        new_overlay.raise_()
        group = QParallelAnimationGroup(self)

        if self._mode in {"slide_fade", "slide"}:
            old_target = old_rect.translated(-direction * self._distance, 0)
            new_start = new_rect.translated(direction * self._distance, 0)
            self._animate(group, old_overlay, b"pos", old_overlay.pos(),
                          old_target.topLeft(), QEasingCurve.Type.InCubic)
            self._animate(group, new_overlay, b"pos", new_start.topLeft(),
                          new_rect.topLeft(), QEasingCurve.Type.OutCubic)

        if self._mode in {"slide_fade", "crossfade"}:
            old_effect, new_effect = effects
            self._animate(group, old_effect, b"opacity", 1.0, 0.0,
                          QEasingCurve.Type.InOutCubic)
            self._animate(group, new_effect, b"opacity", 0.0, 1.0,
                          QEasingCurve.Type.InOutCubic)

        transition = {"group": group, "overlays": (old_overlay, new_overlay)}
        self._transition = transition
        group.finished.connect(lambda active=transition: self._complete_transition(active))
        group.start()

    @staticmethod
    def _make_overlay(parent: QWidget, pixmap: QPixmap, geometry) -> QLabel:
        overlay = QLabel(parent)
        overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        overlay.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        overlay.setContentsMargins(0, 0, 0, 0)
        overlay.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        overlay.setPixmap(pixmap)
        overlay.setGeometry(geometry)
        return overlay

    def _animate(self, group, target, property_name: bytes, start, end, easing) -> None:
        animation = QPropertyAnimation(target, property_name, group)
        animation.setDuration(self._duration)
        animation.setStartValue(start)
        animation.setEndValue(end)
        animation.setEasingCurve(easing)
        group.addAnimation(animation)

    def _complete_transition(self, transition) -> None:
        if self._transition is not transition:
            return
        self._transition = None
        self._dispose_transition(transition, stop=False)

    def _finish_transition(self) -> None:
        transition = self._transition
        if transition is None:
            return
        self._transition = None
        self._dispose_transition(transition, stop=True)

    @staticmethod
    def _dispose_transition(transition, *, stop: bool) -> None:
        group = transition["group"]
        if stop:
            group.stop()
        for overlay in transition["overlays"]:
            try:
                overlay.setGraphicsEffect(None)
                overlay.hide()
                overlay.deleteLater()
            except RuntimeError:
                pass
        group.deleteLater()

    def resizeEvent(self, event) -> None:
        self._finish_transition()
        self._clear_pending()
        super().resizeEvent(event)

    def closeEvent(self, event) -> None:
        self._finish_transition()
        self._clear_pending()
        super().closeEvent(event)
