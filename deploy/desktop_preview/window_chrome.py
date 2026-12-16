"""App-owned window controls; lifecycle decisions remain with PreviewWindow.

The title bar stays above both WebEngine and embedded native forms. Movement
and resizing use the platform window manager rather than renderer coordinates.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QSize, Qt, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QToolButton, QWidget

_spec = importlib.util.spec_from_file_location('efantas_chrome_locale', Path(__file__).with_name('app_locale.py'))
_locale = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_locale)


def icon(kind, color):
    pixmap = QPixmap(20, 20)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(color), 1.4))
    if kind == 'minimize':
        painter.drawLine(5, 13, 15, 13)
    elif kind == 'close':
        painter.drawLine(5, 5, 15, 15)
        painter.drawLine(15, 5, 5, 15)
    elif kind == 'restore':
        painter.drawRect(5, 7, 8, 8)
        painter.drawLine(8, 4, 16, 4)
        painter.drawLine(16, 4, 16, 12)
    elif kind == 'maximize':
        painter.drawRect(5, 5, 10, 10)
    elif kind == 'moon':
        # Light theme: a crescent offers the dark theme.
        disc, bite = QPainterPath(), QPainterPath()
        disc.addEllipse(QPointF(10, 10), 6.5, 6.5)
        bite.addEllipse(QPointF(13.6, 7.2), 5.6, 5.6)
        painter.drawPath(disc.subtracted(bite))
    else:
        # Dark theme: an eight-ray sun offers the light theme.
        painter.drawEllipse(QPointF(10, 10), 3.4, 3.4)
        for step in range(8):
            angle = step * math.pi / 4
            painter.drawLine(QPointF(10 + 5.9 * math.cos(angle), 10 + 5.9 * math.sin(angle)),
                             QPointF(10 + 8.2 * math.cos(angle), 10 + 8.2 * math.sin(angle)))
    painter.end()
    return QIcon(pixmap)


class DragLabel(QLabel):
    def __init__(self, controller, parent):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName('window-drag-region')
        self.setMinimumWidth(20)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.controller.startMove()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.controller.toggleMaximized()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class ResizeEdge(QWidget):
    def __init__(self, controller, edges, parent):
        super().__init__(parent)
        self.controller, self.edges = controller, edges
        horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
        self.setCursor(Qt.CursorShape.SizeHorCursor if horizontal else Qt.CursorShape.SizeVerCursor)
        self.setObjectName('window-resize-edge')

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.controller.window.isMaximized():
            return super().mousePressEvent(event)
        point = self.controller.window.mapFromGlobal(event.globalPosition().toPoint())
        edges = self.edges
        if point.x() < 12:
            edges |= Qt.Edge.LeftEdge
        elif point.x() > self.controller.window.width()-12:
            edges |= Qt.Edge.RightEdge
        if point.y() < 12:
            edges |= Qt.Edge.TopEdge
        elif point.y() > self.controller.window.height()-12:
            edges |= Qt.Edge.BottomEdge
        handle = self.controller.window.windowHandle()
        if handle:
            handle.startSystemResize(edges)
        event.accept()


class WindowChrome(QObject):
    themeChanged = Signal(str)

    def __init__(self, window, native_theme):
        super().__init__(window)
        self.window, self.native_theme = window, native_theme
        self.root = self.bar = self.title = None
        self.buttons = {}
        self.theme = native_theme.get_theme(window)
        native_theme.set_theme(window, self.theme)
        window.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        window.installEventFilter(self)

    def wrap(self, workspace):
        self.root = QWidget(self.window)
        self.root.setObjectName('desktop-chrome-root')
        grid = QGridLayout(self.root)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        self.edges = []
        for edge, row, col, rows, cols in [
            (Qt.Edge.TopEdge, 0, 0, 1, 3), (Qt.Edge.LeftEdge, 1, 0, 2, 1),
            (Qt.Edge.RightEdge, 1, 2, 2, 1), (Qt.Edge.BottomEdge, 3, 0, 1, 3)]:
            grip = ResizeEdge(self, edge, self.root)
            grip.setFixedHeight(4) if edge in (Qt.Edge.TopEdge, Qt.Edge.BottomEdge) else grip.setFixedWidth(4)
            grid.addWidget(grip, row, col, rows, cols)
            self.edges.append(grip)
        self.bar = QFrame(self.root)
        self.bar.setObjectName('desktop-titlebar')
        self.bar.setFixedHeight(32)
        line = QHBoxLayout(self.bar)
        line.setContentsMargins(8, 0, 0, 0)
        line.setSpacing(0)
        self.title = DragLabel(self, self.bar)
        line.addWidget(self.title, 1)
        # Workspace layout lives in the renderer toolbar; the title bar keeps the theme and the window controls.
        for name, action in [('theme', self.toggleTheme),
                             ('minimize', self.minimize), ('maximize', self.toggleMaximized), ('close', self.close)]:
            button = QToolButton(self.bar)
            button.setObjectName('window-' + name)
            button.setIconSize(QSize(20, 20))
            button.setFixedSize(42 if name in ('minimize', 'maximize', 'close') else 36, 32)
            button.clicked.connect(action)
            if name == 'close':
                button.installEventFilter(self)
            self.buttons[name] = button
            line.addWidget(button)
        grid.addWidget(self.bar, 1, 1)
        grid.addWidget(workspace, 2, 1)
        grid.setRowStretch(2, 1)
        grid.setColumnStretch(1, 1)
        self.window.page.titleChanged.connect(self.setTitle)
        self.window.settings_client.stateChanged.connect(lambda _: self.refresh())
        self.setTitle(self.window.windowTitle())
        self.refresh()
        return self.root

    def setTitle(self, value):
        # The brand is already visible in the app icon. Keep this drag region
        # contextual and never render a page-provided rich-text title.
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setText(str(value).split('|', 1)[-1].strip()[:160])

    def refresh(self):
        if not self.root:
            return
        c = self.native_theme.colors(self.theme)
        bg, ink, border, hover = c['chrome'], c['text'], c['border'], c['surface_alt']
        self.root.setStyleSheet(f'''
            QWidget#desktop-chrome-root {{background:{border};}}
            QFrame#desktop-titlebar {{background:{bg};}}
            QLabel#window-drag-region {{color:{ink};background:transparent;font-size:12px;padding-left:4px;}}
            QFrame#desktop-titlebar QToolButton {{background:transparent;color:{ink};border:0;border-radius:0;}}
            QFrame#desktop-titlebar QToolButton:hover {{background:{hover};}}
            QFrame#desktop-titlebar QToolButton:focus {{border:2px solid {c['focus']};}}
            QFrame#desktop-titlebar QToolButton:disabled {{color:{border};}}
            QFrame#desktop-titlebar QToolButton#window-close:hover {{background:#b33732;color:white;}}
        ''')
        for name, button in self.buttons.items():
            key = 'restore' if name == 'maximize' and self.window.isMaximized() else name
            button.setIcon(icon(('moon' if self.theme == 'light' else 'sun') if name == 'theme' else key, ink))
            label = _locale.text('window.' + key, fallback=key)
            button.setToolTip(label)
            button.setAccessibleName(label)
        for edge in self.edges:
            edge.setVisible(not self.window.isMaximized())

    @Slot(str)
    def setTheme(self, value):
        if value not in ('light', 'dark'):
            return
        if self.theme == value:
            return
        self.theme = value
        self.native_theme.set_theme(self.window, value)
        self.refresh()

    @Slot()
    def toggleTheme(self):
        value = 'light' if self.theme == 'dark' else 'dark'
        self.setTheme(value)
        self.themeChanged.emit(value)  # Native user action only; renderer setters never echo.

    @Slot()
    def minimize(self):
        self.window.showMinimized()

    @Slot()
    def toggleMaximized(self):
        self.window.showNormal() if self.window.isMaximized() else self.window.showMaximized()
        self.refresh()

    @Slot()
    def close(self):
        # PreviewWindow.closeEvent keeps stop/minimize/exit decisions; this is the user's own close button.
        self.window.user_close = True
        self.window.close()

    def startMove(self):
        handle = self.window.windowHandle()
        return bool(handle and handle.startSystemMove())

    def eventFilter(self, watched, event):
        if watched is self.window and event.type() == QEvent.Type.WindowStateChange:
            self.refresh()
        if watched is self.buttons.get('close') and event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            watched.setIcon(icon('close', '#ffffff' if event.type() == QEvent.Type.Enter else self.native_theme.colors(self.theme)['text']))
        return super().eventFilter(watched, event)
