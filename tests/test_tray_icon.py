"""Tests for Windows notification-area icon sizing and artwork cropping."""

from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from ui.tray_icon import create_tray_icon


def _alpha_bounds(pixmap: QPixmap) -> tuple[int, int, int, int] | None:
    image = pixmap.toImage()
    points = []
    for y in range(image.height()):
        for x in range(image.width()):
            if ((image.pixel(x, y) >> 24) & 0xFF) > 12:
                points.append((x, y))
    if not points:
        return None
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def test_tray_artwork_is_cropped_and_uses_nearly_the_full_icon_canvas():
    app = QApplication.instance() or QApplication([])

    # Simulate a logo with a large transparent border in the source image.
    source = QPixmap(128, 128)
    source.fill(Qt.GlobalColor.transparent)
    painter = QPainter(source)
    painter.fillRect(QRect(40, 40, 48, 48), Qt.GlobalColor.white)
    painter.end()

    tray_icon = create_tray_icon(QIcon(source))

    small = tray_icon.pixmap(QSize(16, 16))
    small_bounds = _alpha_bounds(small)
    assert small_bounds is not None
    small_width = small_bounds[2] - small_bounds[0] + 1
    small_height = small_bounds[3] - small_bounds[1] + 1
    assert small_width >= 14
    assert small_height >= 14

    high_dpi = tray_icon.pixmap(QSize(64, 64))
    high_dpi_bounds = _alpha_bounds(high_dpi)
    assert high_dpi_bounds is not None
    high_dpi_width = high_dpi_bounds[2] - high_dpi_bounds[0] + 1
    high_dpi_height = high_dpi_bounds[3] - high_dpi_bounds[1] + 1
    assert high_dpi_width >= 58
    assert high_dpi_height >= 58


def test_null_source_icon_is_returned_unchanged():
    source = QIcon()
    assert create_tray_icon(source).isNull()
