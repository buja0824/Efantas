"""Native delayed help on labels and actual choices, without tooltip popup windows."""
from PySide6.QtCore import Qt, QElapsedTimer, QEvent, QTimer, Signal
from PySide6.QtGui import QPalette, QPainter
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QGridLayout, QLabel,
                               QRadioButton, QStyle, QStyleOptionButton, QWidget)


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_connection_help_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

class DelayedHelp:
    def configure_help(self, meaning, panel, enabled):
        self.meaning, self.panel, self.help_enabled = meaning, panel, enabled
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.tick)
        self.progress = 0
        self.setAccessibleDescription(meaning)
        self.setToolTip('')
        font = self.font(); font.setUnderline(True); self.setFont(font)

    def begin(self):
        if not hasattr(self, 'panel') or not self.help_enabled() or not self.isVisible() or not self.isEnabled():
            return
        previous = getattr(self.panel, 'help_owner', None)
        if previous is self and (self.timer.isActive() or self.progress == 1):
            return
        if previous is not None and previous is not self:
            previous.end()
        self.panel.help_owner = self
        self.elapsed.start()
        self.progress = 0
        self.timer.start()

    def end(self):
        if not hasattr(self, 'panel'):
            return
        self.timer.stop(); self.progress = 0; self.update()
        if getattr(self.panel, 'help_owner', None) is self:
            self.panel.help_owner = None
            self.panel.setText(getattr(self.panel, 'help_idle_text', lambda:_copy('native.llm_connection.term_help_hint', 'Hover over an underlined item, or use Tab → F1 to read its help.'))())

    def tick(self):
        if not self.help_enabled() or not self.isVisible() or not self.isEnabled():
            self.end(); return
        self.progress = min(1, self.elapsed.elapsed() / getattr(self.panel, 'help_delay', lambda:1500)())
        self.update()
        if self.progress == 1:
            self.timer.stop(); self.explain()

    def explain(self):
        if hasattr(self, 'panel') and self.help_enabled() and self.isVisible() and self.isEnabled():
            self.begin()
            self.timer.stop(); self.progress = 1; self.update()
            self.panel.setText(self.text() + '\n' + self.meaning)

    def enterEvent(self, event):
        self.begin(); super().enterEvent(event)

    def leaveEvent(self, event):
        self.end(); super().leaveEvent(event)

    def focusInEvent(self, event):
        self.begin(); super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.end(); super().focusOutEvent(event)

    def hideEvent(self, event):
        self.end(); super().hideEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self.end()
        super().changeEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F1 and hasattr(self, 'panel'):
            self.explain(); event.accept()
        elif event.key() == Qt.Key.Key_Escape and getattr(self, 'progress', 0):
            self.end(); event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not getattr(self, 'progress', 0) or not self.help_enabled():
            return
        if isinstance(self, QLabel):
            rect, alignment = self.contentsRect(), self.alignment()
        else:
            option = QStyleOptionButton(); self.initStyleOption(option)
            part = QStyle.SubElement.SE_CheckBoxContents if isinstance(self, QCheckBox) else QStyle.SubElement.SE_RadioButtonContents
            rect = self.style().subElementRect(part, option, self)
            alignment = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter = QPainter(self)
        width = min(rect.width(), self.fontMetrics().horizontalAdvance(self.text()))
        painter.setClipRect(rect.x(), rect.y(), int(width*self.progress), rect.height())
        painter.setPen(self.palette().color(QPalette.ColorRole.Link))
        painter.drawText(rect, int(alignment), self.text())


class HelpLabel(DelayedHelp, QLabel):
    def __init__(self, text, meaning, panel, enabled, parent=None):
        super().__init__(text, parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(self.fontMetrics().horizontalAdvance(text))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.configure_help(meaning, panel, enabled)


class HelpRadioButton(DelayedHelp, QRadioButton):
    def hitButton(self, position):
        return self.rect().contains(position)


class HelpCheckBox(DelayedHelp, QCheckBox):
    pass


class InlineChoice(QWidget):
    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.group = QButtonGroup(self)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.values = []
        self.group.idClicked.connect(self.currentIndexChanged.emit)

    def addItem(self, label, value):
        index = len(self.values)
        button = HelpRadioButton(label)
        self.group.addButton(button, index)
        self.grid.addWidget(button, index // 2, index % 2)
        self.values.append(value)
        if index == 0: button.setChecked(True)

    def configure_help(self, meanings, panel, enabled):
        for index, value in enumerate(self.values):
            if value in meanings:
                self.group.button(index).configure_help(meanings[value], panel, enabled)

    def currentData(self):
        index = self.group.checkedId()
        return self.values[index] if index >= 0 else None

    def findData(self, value):
        return self.values.index(value) if value in self.values else -1

    def setCurrentIndex(self, index):
        if 0 <= index < len(self.values) and self.group.checkedId() != index:
            self.group.button(index).setChecked(True)
            self.currentIndexChanged.emit(index)
