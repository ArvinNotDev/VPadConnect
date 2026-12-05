"""High-visibility multi-resolution icon rendering for the Windows tray."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap


def _crop_transparent_border(source: QPixmap) -> QPixmap:
    """Remove transparent padding baked into the original application artwork."""
    if source.isNull():
        return source

    image = source.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    left, top = image.width(), image.height()
    right = bottom = -1

    # Ignore almost-transparent antialiasing noise at the outside of the asset.
    for y in range(image.height()):
        for x in range(image.width()):
            alpha = (image.pixel(x, y) >> 24) & 0xFF
            if alpha > 12:
                left = min(left, x)
                top = min(top, y)
                right = max(right, x)
                bottom = max(bottom, y)

    if right < left or bottom < top:
        return source

    cropped = image.copy(QRect(left, top, right - left + 1, bottom - top + 1))
    return QPixmap.fromImage(cropped)


def create_tray_icon(source_icon: QIcon) -> QIcon:
    """Build a crisp tray icon whose visible artwork fills 92% of each canvas.

    The app icon contains transparent outer padding and was previously drawn at
    only 76% of the tray canvas, making the visible logo noticeably undersized.
    Crop the source padding first, then provide several DPI-friendly variants.
    """
    if source_icon.isNull():
        return source_icon

    source = source_icon.pixmap(QSize(256, 256))
    if source.isNull():
        return source_icon

    artwork = _crop_transparent_border(source)
    if artwork.isNull():
        return source_icon

    result = QIcon()
    for size in (16, 20, 24, 28, 32, 40, 48, 64, 96, 128):
        canvas = QPixmap(size, size)
        canvas.fill(Qt.GlobalColor.transparent)

        margin = size * 0.04
        target = QRectF(
            margin,
            margin,
            size - (margin * 2),
            size - (margin * 2),
        )
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(target, artwork, QRectF(artwork.rect()))
        painter.end()
        result.addPixmap(canvas)

    return result if not result.isNull() else source_icon
