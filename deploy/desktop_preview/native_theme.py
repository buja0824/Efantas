"""Per-window native form colors. No application-global palette or settings writes.

The window property is the source of truth. The QApplication registry only
connects independently loaded copies of this module to the same live widgets.
"""
from __future__ import annotations

import weakref
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QFormLayout, QLabel, QSizePolicy, QWidget

_PALETTES = {
    'light': dict(canvas='#f5f8f6', surface='#ffffff', surface_alt='#edf3ef', chrome='#edf3ef',
        input='#ffffff', code='#edf3ef', text='#20352a', secondary='#425c4c', muted='#586e5f',
        border='#c4d3c8', border_strong='#748c7b', accent='#146c56', accent_ink='#ffffff',
        accent_soft='#e0f0e7', focus='#10775b', success='#21613e', success_bg='#e4f3e8',
        warning='#775112', warning_bg='#fff3d9', danger='#9e322d', danger_bg='#fff0ee',
        disabled='#e9eeeb', disabled_ink='#596e60'),
    'dark': dict(canvas='#1a241e', surface='#222f27', surface_alt='#29382e', chrome='#1e2b22',
        input='#19261e', code='#15241b', text='#e6f0e9', secondary='#c1d2c6', muted='#a5bdaa',
        border='#435d4a', border_strong='#72937c', accent='#72d6b6', accent_ink='#102a21',
        accent_soft='#284837', focus='#94e6bf', success='#a4e2bb', success_bg='#25432f',
        warning='#f2d28e', warning_bg='#44371f', danger='#ffc0b7', danger_bg='#4c2c2a',
        disabled='#2b382e', disabled_ink='#a6b9ab')}


def normalize(value):
    return value if value in ('light', 'dark') else 'light'


def colors(theme='light'):
    return dict(_PALETTES[normalize(theme)])


def get_theme(window=None):
    seen = set()
    while window is not None and id(window) not in seen:
        seen.add(id(window))
        value = window.property('efantasNativeTheme')
        if value in ('light', 'dark'):
            return value
        window = window.parent()
    return 'light'


class _Registry(QObject):
    changed = Signal(object, str)

    def __init__(self, app):
        super().__init__(app)
        self.widgets = weakref.WeakKeyDictionary()


def registry():
    app = QApplication.instance()
    if app is None:
        raise RuntimeError('Native themes need an existing QApplication')
    if not hasattr(app, '_efantas_native_theme_registry'):
        app._efantas_native_theme_registry = _Registry(app)
    return app._efantas_native_theme_registry


def owner_for(widget):
    owner = widget
    while isinstance(owner.parent(), QWidget):
        owner = owner.parent()
    return owner


def palette(theme):
    c = colors(theme)
    result = QPalette()
    roles = dict(Window='canvas', WindowText='text', Base='input', AlternateBase='surface_alt',
        Text='text', Button='surface', ButtonText='text', Highlight='accent', HighlightedText='accent_ink',
        ToolTipBase='surface', ToolTipText='text', Link='accent', LinkVisited='accent',
        PlaceholderText='muted', Light='surface_alt', Midlight='surface_alt', Mid='border', Dark='border_strong')
    for role, key in roles.items():
        result.setColor(getattr(QPalette.ColorRole, role), QColor(c[key]))
    for role in ('WindowText', 'Text', 'ButtonText', 'PlaceholderText'):
        result.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(c['disabled_ink']))
    for role in ('Base', 'Button'):
        result.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(c['disabled']))
    return result


def stylesheet(theme):
    c = colors(theme)
    scope = 'QWidget[efantasNativeSurface="true"]'
    rules = []
    def rule(selectors, declarations, *, root=False):
        selected = scope if root else ','.join(scope+' '+s for s in selectors.split(','))
        for key in sorted(c, key=len, reverse=True):
            declarations = declarations.replace('$'+key, c[key])
        rules.append(selected+' {'+declarations+'}')
    rule('', 'background:$canvas;color:$text;font-size:14px;font-family:"Noto Sans CJK KR","Noto Sans","Malgun Gothic","Apple SD Gothic Neo",sans-serif;', root=True)
    rule('QWidget', 'color:$text;font-size:14px;')
    rule('QDialog,QScrollArea,QScrollArea>QWidget>QWidget,QStackedWidget', 'background:$canvas;')
    rule('QLabel', 'background:transparent;padding:3px 0;')
    rule('QLabel[efantasRole="muted"]', 'color:$muted;')
    rule('QLabel[efantasRole="accent"],QLabel#local-connection-next-title', 'color:$accent;font-weight:600;')
    rule('QLabel[efantasRole="error"]', 'color:$danger;background:$danger_bg;border-radius:6px;padding:6px 8px;')
    rule('QLabel#llm-connection-error', 'color:$danger;background:transparent;')
    rule('QLabel#inline-capture-status', 'color:$success;background:$success_bg;border-radius:6px;padding:6px 10px;')
    rule('QPushButton,QToolButton', 'background:$surface;border:1px solid $border_strong;border-radius:7px;min-height:30px;padding:4px 12px;')
    rule('QPushButton:hover,QToolButton:hover', 'background:$surface_alt;border-color:$focus;')
    rule('QPushButton:pressed,QToolButton:pressed', 'background:$accent_soft;')
    rule('QPushButton:default,QPushButton[efantasRole="primary"]', 'background:$accent;color:$accent_ink;border-color:$accent;')
    rule('QPushButton:disabled,QToolButton:disabled', 'color:$disabled_ink;background:$disabled;border-color:$border;')
    rule('QPushButton:focus,QToolButton:focus', 'border:2px solid $focus;')
    rule('QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox', 'background:$input;color:$text;border:1px solid $border_strong;border-radius:6px;min-height:28px;padding:5px 9px;selection-background-color:$accent;selection-color:$accent_ink;placeholder-text-color:$muted;')
    rule('QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus', 'border:2px solid $focus;')
    rule('QLineEdit:disabled,QComboBox:disabled,QSpinBox:disabled,QDoubleSpinBox:disabled', 'color:$disabled_ink;background:$disabled;border-color:$border;')
    rule('QComboBox QAbstractItemView', 'background:$surface;color:$text;border:1px solid $border_strong;selection-background-color:$accent;selection-color:$accent_ink;outline:0;')
    rule('QCheckBox,QRadioButton', 'spacing:9px;padding:5px 0;')
    rule('QCheckBox:disabled,QRadioButton:disabled', 'color:$disabled_ink;')
    rule('QTabWidget::pane', 'background:$canvas;border:1px solid $border;border-radius:7px;padding:8px;')
    rule('QTabBar::tab', 'background:$chrome;color:$secondary;border:1px solid $border;border-bottom:0;border-top-left-radius:6px;border-top-right-radius:6px;padding:9px 14px;margin-right:3px;')
    rule('QTabBar::tab:selected', 'background:$surface;color:$accent;border-color:$border_strong;')
    rule('QTabBar::tab:disabled', 'color:$disabled_ink;background:$disabled;')
    rule('QTextEdit,QPlainTextEdit,QListView,QTreeView,QListWidget', 'background:$input;color:$text;border:1px solid $border_strong;border-radius:6px;padding:7px;selection-background-color:$accent;selection-color:$accent_ink;')
    rule('QTextEdit,QPlainTextEdit', 'font-family:"Noto Sans Mono CJK KR","DejaVu Sans Mono",Consolas,monospace;')
    rule('QProgressBar', 'background:$surface_alt;color:$text;border:1px solid $border;border-radius:5px;min-height:12px;text-align:center;')
    rule('QProgressBar::chunk', 'background:$accent;border-radius:4px;')
    rule('QScrollBar:vertical', 'background:$surface_alt;width:12px;margin:0;border:0;')
    rule('QScrollBar:horizontal', 'background:$surface_alt;height:12px;margin:0;border:0;')
    rule('QScrollBar::handle:vertical', 'background:$border_strong;min-height:24px;border-radius:5px;')
    rule('QScrollBar::handle:horizontal', 'background:$border_strong;min-width:24px;border-radius:5px;')
    rule('QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical', 'height:0;')
    rule('QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal', 'width:0;')
    rule('QScrollBar::add-page,QScrollBar::sub-page', 'background:transparent;')
    rule('QGroupBox', 'border:1px solid $border;border-radius:7px;margin-top:12px;padding:12px;')
    rule('QGroupBox::title', 'color:$secondary;subcontrol-origin:margin;left:10px;padding:0 5px;')
    return '\n'.join(rules)


def prepare_forms(widget):
    raw_names = {'mcp-setup-status', 'server-llm-status', 'chat-model-compatibility',
                 'analysis-model-compatibility', 'llm-connection-error', 'server-tool-status'}
    for label in widget.findChildren(QLabel):
        if label.objectName() in raw_names:
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    for form in widget.findChildren(QFormLayout):
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)
        for row in range(form.rowCount()):
            item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            label = item.widget() if item else None
            if isinstance(label, QLabel):
                label.setWordWrap(True)
                label.setMinimumWidth(0)
            field = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
            description = field.widget() if field else None
            if isinstance(description, QLabel):
                description.setWordWrap(True)
                description.setMinimumWidth(0)
                description.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)


def _paint(widget, owner):
    theme = get_theme(owner)
    widget.setProperty('efantasNativeSurface', True)
    widget.setPalette(palette(theme))
    font = QFont(widget.font())
    font.setPixelSize(14)
    widget.setFont(font)
    widget.setStyleSheet(stylesheet(theme))
    widget.update()


def apply(widget, window=None):
    owner = window or owner_for(widget)
    registry().widgets[widget] = weakref.ref(owner)
    prepare_forms(widget)
    _paint(widget, owner)
    return widget


def set_theme(window, theme):
    theme = normalize(theme)
    window.setProperty('efantasNativeTheme', theme)
    state = registry()
    for widget, owner_ref in list(state.widgets.items()):
        owner = owner_ref()
        if owner is window:
            try:
                _paint(widget, owner)
            except RuntimeError:
                state.widgets.pop(widget, None)
    state.changed.emit(window, theme)
    return theme
