"""Native forms inside the workspace; credentials and paths stay out of the DOM.

Callers use these helpers explicitly. No Qt class or application event filter is
patched, and standalone tools without a workspace retain their usual dialogs.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
                               QHBoxLayout, QInputDialog, QLabel, QMessageBox,
                               QPushButton, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

_locale_spec = importlib.util.spec_from_file_location('efantas_inline_locale', Path(__file__).with_name('app_locale.py'))
_locale = importlib.util.module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)
_theme_spec = importlib.util.spec_from_file_location('efantas_inline_theme', Path(__file__).with_name('native_theme.py'))
_theme = importlib.util.module_from_spec(_theme_spec)
_theme_spec.loader.exec_module(_theme)


def dialog_language(parent):
    """Use the nearest confirmation's opening language, then the app setting."""
    seen = set()
    while parent is not None and id(parent) not in seen:
        seen.add(id(parent))
        value = parent.property('efantas_language')
        if value in _locale.SUPPORTED:
            return value
        parent = parent.parent()
    return _locale.language()


class _PinnedLabels(QObject):
    """Qt resets a dialog's standard buttons when the app's Qt translation changes; put the opening language's labels back."""
    def __init__(self, dialog, apply):
        super().__init__(dialog)
        self.apply = apply
        apply()
        dialog.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.LanguageChange:
            QTimer.singleShot(0, self, self.apply)          # after the button box has retranslated itself
        return False


def host_for(parent):
    """Resolve the explicitly attached workspace host through QObject parents."""
    seen = set()
    while parent is not None and id(parent) not in seen:
        seen.add(id(parent))
        host = getattr(parent, '_efantas_inline_dialog_host', None)
        if host is not None and not host.closing:
            return host
        parent = parent.parent()
    return None


class InlineDialogHost(QStackedWidget):
    """Keep one workspace and a bounded stack of native forms in its display."""
    def __init__(self, window, workspace):
        super().__init__(window)
        self.setObjectName('inline-dialog-host')
        self.window = window
        self.workspace = workspace
        self.entries = []
        self.closing = False
        self.capture = getattr(getattr(window, 'photo_tasks', None), 'app_capture', None)
        if self.capture:
            self.capture.stateChanged.connect(self._capture_changed)
        self.addWidget(workspace)
        window._efantas_inline_dialog_host = self

    def present(self, dialog):
        if self.closing:
            dialog.reject()
            return dialog
        for entry in self.entries:
            if entry['dialog'] is dialog:
                # A parent form cannot bypass a confirmation currently above it.
                self.setCurrentWidget(self.entries[-1]['frame'])
                return dialog
        if len(self.entries) >= 8:
            dialog.reject()
            return dialog
        original_parent = dialog.parentWidget()
        language = dialog_language(dialog)
        dialog.setProperty('efantas_language', language)
        focused = QApplication.focusWidget()
        dialog.hide()
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setParent(self, Qt.WindowType.Widget)
        dialog.setMinimumSize(0, 0)
        dialog.setMaximumSize(16777215, 16777215)
        frame = QFrame(self)
        frame.setObjectName('inline-native-pane')
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 16, 20, 18)
        layout.setSpacing(12)
        header = QHBoxLayout()
        back = QPushButton(_locale.text('native.inline.back', locale=language), frame)
        back.setObjectName('inline-native-back')
        back.setAccessibleName(_locale.text('native.inline.back_accessible', locale=language))
        back.clicked.connect(dialog.reject)
        title = QLabel(dialog.windowTitle() or _locale.text('native.inline.settings', locale=language, fallback='Settings'), frame)
        title.setObjectName('inline-native-title')
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(True)
        title.setStyleSheet('font-size:20px;font-weight:600;padding:4px 10px;')
        header.addWidget(back)
        header.addWidget(title, 1)
        capture_label = QLabel(frame)
        capture_label.setObjectName('inline-capture-status')
        capture_label.setTextFormat(Qt.TextFormat.PlainText)
        capture_label.setWordWrap(True)
        capture_label.setMaximumWidth(190)
        capture_label.hide()
        capture_stop = QPushButton(_locale.text('native.inline.capture_stop', locale=language, fallback='Stop capture'), frame)
        capture_stop.setObjectName('inline-capture-stop')
        capture_stop.hide()
        if self.capture:
            capture_stop.clicked.connect(self.capture.endPreview)
        header.addWidget(capture_label)
        header.addWidget(capture_stop)
        layout.addLayout(header)
        scroll = QScrollArea(frame)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(dialog)
        layout.addWidget(scroll, 1)
        _theme.apply(frame, self.window)
        entry = {'dialog': dialog, 'frame': frame, 'scroll': scroll,
                 'original_parent': original_parent, 'focused': focused,
                 'capture_label': capture_label, 'capture_stop': capture_stop, 'language': language}
        self.entries.append(entry)
        if self.capture:
            self._capture_changed(self.capture.getState())
        dialog.finished.connect(lambda _result, row=entry: self._finished(row))
        # A caller may dispose a still-open asynchronous form during shutdown.
        dialog.destroyed.connect(lambda _obj=None, row=entry: self._finished(row, destroyed=True))
        self.addWidget(frame)
        self.setCurrentWidget(frame)
        escape = QShortcut(QKeySequence('Escape'), frame)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(dialog.reject)
        dialog.setResult(QDialog.DialogCode.Rejected)
        dialog.show()
        QTimer.singleShot(0, lambda: self._focus(dialog))
        return dialog

    def _capture_changed(self, raw):
        if self.closing or not self.capture:
            return
        try:
            state = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(state, dict):
                return
        except (ValueError, TypeError):
            return
        active = self.capture.active
        status = state.get('status')
        preview = status in ('preview', 'permission')
        key = status if status in ('preview', 'permission', 'starting', 'sending', 'stalled') else 'active'
        for entry in self.entries:
            language = entry['language']
            entry['capture_label'].setText(_locale.text('native.inline.capture.' + key, locale=language))
            entry['capture_stop'].setText(_locale.text('native.inline.preview_stop' if preview else 'native.inline.capture_stop', locale=language))
            entry['capture_label'].setVisible(active)
            entry['capture_stop'].setVisible(active)

    @staticmethod
    def _focus(dialog):
        try:
            if dialog.isVisible():
                current = QApplication.focusWidget() or dialog.focusWidget()
                if current is dialog or (current is not None and dialog.isAncestorOf(current)):
                    # Keep an owner's explicit safe/default focus, such as the
                    # return button in the search-stop and exit confirmations.
                    return
                dialog.focusNextChild()
        except RuntimeError:
            pass

    def _finished(self, entry, *, destroyed=False):
        if entry not in self.entries:
            return
        index = self.entries.index(entry)
        # Closing a parent also cancels its nested file/confirmation panes.
        for child in list(reversed(self.entries[index + 1:])):
            child['dialog'].reject()
            if child in self.entries:
                self._finished(child)
        self.entries.remove(entry)
        dialog = entry['dialog']
        if not destroyed:
            entry['scroll'].takeWidget()
            dialog.hide()
            # Keep the form as a hidden native child until its owner disposes it.
            try:
                dialog.setParent(entry['original_parent'] or self.window, Qt.WindowType.Widget)
            except RuntimeError:
                dialog.setParent(self.window, Qt.WindowType.Widget)
        self.removeWidget(entry['frame'])
        entry['frame'].deleteLater()
        if not self.closing:
            self.setCurrentWidget(self.entries[-1]['frame'] if self.entries else self.workspace)
            focused = entry['focused']
            try:
                if focused is not None and focused.isVisible():
                    focused.setFocus(Qt.FocusReason.OtherFocusReason)
            except RuntimeError:
                pass

    def execute(self, dialog):
        loop = QEventLoop(self)
        dialog.finished.connect(loop.quit)
        dialog.destroyed.connect(loop.quit)
        self.present(dialog)
        if any(entry['dialog'] is dialog for entry in self.entries):
            loop.exec()
        try:
            result = dialog.result()
        except RuntimeError:
            result = QDialog.DialogCode.Rejected
        try:
            dialog.finished.disconnect(loop.quit)
            dialog.destroyed.disconnect(loop.quit)
        except (RuntimeError, TypeError):
            pass
        loop.deleteLater()
        return result

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        for entry in list(reversed(self.entries)):
            entry['dialog'].reject()
            if entry in self.entries:
                # An input form can refuse ordinary cancellation while awaiting
                # a receipt. Final application teardown still releases its wait;
                # the owning client retains its command journal and closes next.
                QDialog.reject(entry['dialog'])
            if entry in self.entries:
                self._finished(entry)


def present_dialog(dialog, parent=None):
    host = host_for(parent if parent is not None else dialog.parent())
    if host:
        return host.present(dialog)
    _theme.apply(dialog)
    dialog.open()
    return dialog


def exec_dialog(dialog, parent=None):
    host = host_for(parent if parent is not None else dialog.parent())
    if not host:
        _theme.apply(dialog)
    return host.execute(dialog) if host else dialog.exec()


def _file_dialog(parent, title, directory, name_filter, selected_filter, options, mode, save=False):
    dialog = QFileDialog(parent if isinstance(parent, QWidget) else None, title, directory, name_filter)
    dialog.setOptions(options | QFileDialog.Option.DontUseNativeDialog)
    dialog.setFileMode(mode)
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave if save else QFileDialog.AcceptMode.AcceptOpen)
    if selected_filter:
        dialog.selectNameFilter(selected_filter)
    accepted = exec_dialog(dialog, parent) == QDialog.DialogCode.Accepted
    paths = dialog.selectedFiles() if accepted else []
    chosen_filter = dialog.selectedNameFilter() if accepted else ''
    dialog.deleteLater()
    return paths, chosen_filter


def get_open_file_name(parent, title='', directory='', name_filter='', selected_filter='', options=QFileDialog.Option(0)):
    if not host_for(parent):
        return QFileDialog.getOpenFileName(parent, title, directory, name_filter, selected_filter, options)
    paths, chosen = _file_dialog(parent, title, directory, name_filter, selected_filter, options, QFileDialog.FileMode.ExistingFile)
    return (paths[0] if paths else ''), chosen


def get_open_file_names(parent, title='', directory='', name_filter='', selected_filter='', options=QFileDialog.Option(0)):
    if not host_for(parent):
        return QFileDialog.getOpenFileNames(parent, title, directory, name_filter, selected_filter, options)
    return _file_dialog(parent, title, directory, name_filter, selected_filter, options, QFileDialog.FileMode.ExistingFiles)


def get_save_file_name(parent, title='', directory='', name_filter='', selected_filter='', options=QFileDialog.Option(0)):
    if not host_for(parent):
        return QFileDialog.getSaveFileName(parent, title, directory, name_filter, selected_filter, options)
    paths, chosen = _file_dialog(parent, title, directory, name_filter, selected_filter, options, QFileDialog.FileMode.AnyFile, save=True)
    return (paths[0] if paths else ''), chosen


def get_existing_directory(parent, title='', directory='', options=QFileDialog.Option.ShowDirsOnly):
    if not host_for(parent):
        return QFileDialog.getExistingDirectory(parent, title, directory, options)
    paths, _chosen = _file_dialog(parent, title, directory, '', '', options, QFileDialog.FileMode.Directory)
    return paths[0] if paths else ''


def get_item(parent, title, label, items, current=0, editable=True):
    if not host_for(parent):
        return QInputDialog.getItem(parent, title, label, items, current, editable)
    dialog = QInputDialog(parent)
    language = dialog_language(parent)
    dialog.setProperty('efantas_language', language)
    dialog.setWindowTitle(title)
    dialog.setLabelText(label)
    dialog.setComboBoxItems(items)
    dialog.setComboBoxEditable(editable)
    if items and 0 <= current < len(items):
        dialog.setTextValue(items[current])
    _PinnedLabels(dialog, lambda: (dialog.setOkButtonText(_locale.text('native.inline.button.select', locale=language, fallback='Select')),
                                   dialog.setCancelButtonText(_locale.text('native.inline.button.cancel', locale=language, fallback='Cancel'))))
    accepted = exec_dialog(dialog, parent) == QDialog.DialogCode.Accepted
    value = dialog.textValue() if accepted else ''
    dialog.deleteLater()
    return value, accepted


def get_item_id(parent, title, label, items, current=None):
    """Select an option ID; translated labels need not be unique or stable."""
    dialog = QDialog(parent if isinstance(parent, QWidget) else None)
    language = dialog_language(parent)
    dialog.setProperty('efantas_language', language)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    prompt = QLabel(label)
    prompt.setTextFormat(Qt.TextFormat.PlainText)
    layout.addWidget(prompt)
    options = QComboBox()
    prompt.setBuddy(options)
    options.setAccessibleName(label)
    for ident, text in items:
        options.addItem(text, ident)
    selected = options.findData(current)
    if selected >= 0:
        options.setCurrentIndex(selected)
    layout.addWidget(options)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    _PinnedLabels(dialog, lambda: (
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_locale.text('native.inline.button.select', locale=language, fallback='Select')),
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_locale.text('native.inline.button.cancel', locale=language, fallback='Cancel'))))
    accepted = exec_dialog(dialog, parent) == QDialog.DialogCode.Accepted
    value = options.currentData() if accepted else None
    dialog.deleteLater()
    return value, accepted


def _message(parent, title, text, icon, buttons, default_button):
    box = QMessageBox(parent if isinstance(parent, QWidget) else None)
    language = dialog_language(parent)
    box.setProperty('efantas_language', language)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setIcon(icon)
    box.setStandardButtons(buttons)
    box.setDefaultButton(default_button)
    labels = {QMessageBox.StandardButton.Yes: 'continue', QMessageBox.StandardButton.No: 'cancel',
              QMessageBox.StandardButton.Ok: 'ok', QMessageBox.StandardButton.Cancel: 'cancel',
              QMessageBox.StandardButton.Close: 'close'}
    def apply():
        for button, key in labels.items():
            if box.button(button):
                box.button(button).setText(_locale.text('native.inline.button.' + key, locale=language))
    _PinnedLabels(box, apply)
    result = exec_dialog(box, parent)
    box.deleteLater()
    return result


def question(parent, title, text, buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
             default_button=QMessageBox.StandardButton.No):
    if not host_for(parent):
        return QMessageBox.question(parent, title, text, buttons, default_button)
    return _message(parent, title, text, QMessageBox.Icon.Question, buttons, default_button)


def information(parent, title, text, buttons=QMessageBox.StandardButton.Ok, default_button=QMessageBox.StandardButton.Ok):
    if not host_for(parent):
        return QMessageBox.information(parent, title, text, buttons, default_button)
    return _message(parent, title, text, QMessageBox.Icon.Information, buttons, default_button)


def warning(parent, title, text, buttons=QMessageBox.StandardButton.Ok, default_button=QMessageBox.StandardButton.Ok):
    if not host_for(parent):
        return QMessageBox.warning(parent, title, text, buttons, default_button)
    return _message(parent, title, text, QMessageBox.Icon.Warning, buttons, default_button)


def critical(parent, title, text, buttons=QMessageBox.StandardButton.Ok, default_button=QMessageBox.StandardButton.Ok):
    if not host_for(parent):
        return QMessageBox.critical(parent, title, text, buttons, default_button)
    return _message(parent, title, text, QMessageBox.Icon.Critical, buttons, default_button)


def about(parent, title, text):
    if not host_for(parent):
        return QMessageBox.about(parent, title, text)
    return information(parent, title, text)
