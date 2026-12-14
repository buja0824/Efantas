"""Small palette-aware Qt file-picker icons, independent of desktop icon themes."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QProxyStyle, QStyle, QStyleFactory


class FilePickerIconStyle(QProxyStyle):
    def standardIcon(self, icon, option=None, widget=None):
        names = {
            QStyle.StandardPixmap.SP_ArrowBack: 'back',
            QStyle.StandardPixmap.SP_ArrowForward: 'forward',
            QStyle.StandardPixmap.SP_FileDialogToParent: 'up',
            QStyle.StandardPixmap.SP_FileDialogNewFolder: 'new-folder',
            QStyle.StandardPixmap.SP_FileDialogListView: 'list',
            QStyle.StandardPixmap.SP_FileDialogDetailedView: 'details',
        }
        shape = names.get(icon)
        if shape is None:
            return super().standardIcon(icon, option, widget)
        palette = widget.palette() if widget else self.standardPalette()
        pixmap = QPixmap(24, 24); pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(palette.buttonText().color(), 1.8,
                            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        if shape in ('back', 'forward', 'up'):
            points = {'back': [(14, 5), (7, 12), (14, 19)],
                      'forward': [(10, 5), (17, 12), (10, 19)],
                      'up': [(5, 14), (12, 7), (19, 14)]}[shape]
            painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))
        elif shape == 'new-folder':
            path = QPainterPath(QPointF(3, 8)); path.lineTo(3, 19); path.lineTo(21, 19)
            path.lineTo(21, 7); path.lineTo(11, 7); path.lineTo(9, 5); path.lineTo(3, 5); path.closeSubpath()
            painter.drawPath(path); painter.drawLine(9, 13, 15, 13); painter.drawLine(12, 10, 12, 16)
        else:
            for y in (6, 12, 18):
                painter.drawRect(QRectF(3, y - 1, 2, 2))
                painter.drawLine(9, y, 20, y)
            if shape == 'details':
                painter.drawLine(15, 3, 15, 21)
        painter.end()
        return QIcon(pixmap)


def install(app):
    """Keep the current platform style and replace only six file-dialog icons."""
    if isinstance(app.style(), FilePickerIconStyle):
        return app.style()
    current = app.style().objectName()
    style = FilePickerIconStyle(QStyleFactory.create(current) or QStyleFactory.create('Fusion'))
    app.setStyle(style)
    return style
