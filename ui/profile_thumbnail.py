"""Small, DPI-aware rendering helpers for real profile images."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImageReader, QPainter, QPainterPath, QPixmap


def profile_thumbnail(path: str | None, size: int, dpr: float = 1.0) -> QPixmap:
    """Return a circular center crop, or a null pixmap for missing/invalid images."""
    if not path:
        return QPixmap()
    pixels = max(1, round(size * dpr))
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    source_size = reader.size()
    if source_size.isValid() and min(source_size.width(), source_size.height()) > pixels:
        factor = pixels / min(source_size.width(), source_size.height())
        reader.setScaledSize(source_size * factor)
    image = reader.read()
    if image.isNull():
        return QPixmap()
    image = image.scaled(pixels, pixels, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                         Qt.TransformationMode.SmoothTransformation)
    thumbnail = QPixmap(pixels, pixels)
    thumbnail.fill(Qt.GlobalColor.transparent)
    painter = QPainter(thumbnail)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addEllipse(QRectF(0, 0, pixels, pixels))
    painter.setClipPath(clip)
    painter.drawImage((pixels - image.width()) // 2, (pixels - image.height()) // 2, image)
    painter.end()
    thumbnail.setDevicePixelRatio(dpr)
    return thumbnail
