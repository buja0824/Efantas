"""Separate keyboard/mouse selection intent from Qt's automatic focus row."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QListWidget


class ExplicitSelectionList(QListWidget):
    selectionMade = Signal()
    _choice_keys = frozenset((Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left,
        Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_PageUp,
        Qt.Key.Key_PageDown, Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter))

    def __init__(self, parent=None):
        super().__init__(parent)

    def _publish_choice(self):
        # Clicking empty space can clear selection without clearing currentItem.
        # Consumers must receive the same row that the list visibly selects.
        item = self.currentItem()
        if item is not None and not item.isSelected():
            self.setCurrentRow(-1)
        self.selectionMade.emit()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._publish_choice()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._publish_choice()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._publish_choice()

    def keyPressEvent(self, event):
        # Tab/FocusIn may set currentRow(0) inside Qt. Only an explicit choice
        # key or click may enable the dialog's confirmation action.
        modifiers = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
        choose = event.key() in self._choice_keys or bool(event.text() and not event.modifiers() & modifiers)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # Do not let QListWidget propagate Enter to a dialog's default
            # button: choosing a row is separate from starting a capture.
            event.accept()
            if self.currentRow() >= 0:
                self._publish_choice()
            return
        super().keyPressEvent(event)
        if choose:
            self._publish_choice()
