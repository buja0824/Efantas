"""Render the existing vector logo into PNG and multi-resolution Windows ICO.

Run with the packaging Python environment when app-icon.svg changes. No artwork
generation or additional imaging dependency: Qt renders the source vector.
"""
import struct
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[2] / 'ops_web/static/desktop/assets'


def generate():
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    renderer = QSvgRenderer(str(ASSETS / 'app-icon.svg'))
    if not renderer.isValid(): raise ValueError('Invalid app-icon.svg')
    frames = []
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter, QRectF(0, 0, size, size)); painter.end()
        data = QByteArray(); buffer = QBuffer(data); buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, 'PNG'): raise RuntimeError('PNG encoding failed')
        buffer.close()
        if size == 512: (ASSETS / 'app-icon.png').write_bytes(bytes(data))
        else: frames.append((size, bytes(data)))
    # PNG-backed ICO entries are supported by the Windows versions targeted by Qt 6.
    header = struct.pack('<HHH', 0, 1, len(frames)); offset = 6 + 16 * len(frames)
    entries, images = [], []
    for size, png in frames:
        entries.append(struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(png), offset))
        images.append(png); offset += len(png)
    (ASSETS / 'app-icon.ico').write_bytes(header + b''.join(entries) + b''.join(images))


if __name__ == '__main__': generate()
