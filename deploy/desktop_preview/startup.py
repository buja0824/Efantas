"""Native branding and an asynchronous handoff to the first ready workspace."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from PySide6.QtCore import QElapsedTimer, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_startup_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

class StartupSplash(QWidget):
    cancelled = Signal()

    def __init__(self, logo, version):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setObjectName('startup-splash')
        self.setWindowTitle(_copy('p2.native.shell.startup.efantas_starting_a9505f', 'Efantas | Starting'))
        icon = QApplication.windowIcon()
        self.setWindowIcon(icon if not icon.isNull() else QIcon(str(logo)))
        self.setAccessibleName(_copy('p2.native.shell.startup.efantas_startup_screen_42daea', 'Efantas startup screen'))
        self.setFixedSize(500, 360)
        self.setStyleSheet('''
            QWidget#startup-splash { background:#f7faf7; border:1px solid #d8e6dd; }
            QLabel { color:#173c33; background:transparent; border:0; }
            QLabel#startup-name { font-size:34px; font-weight:700; }
            QLabel#startup-caption { font-size:12px; color:#617d70; }
            QLabel#startup-status { font-size:12px; color:#456457; }
            QLabel#startup-version { font-size:10px; color:#7b9085; }
            QProgressBar { background:#e0ece4; border:0; border-radius:2px; }
            QProgressBar::chunk { background:#13816b; border-radius:2px; }
            QPushButton { color:#70877a; background:transparent; border:0; padding:5px 10px; }
            QPushButton:hover { background:#e7efe9; border-radius:4px; }
            QPushButton:focus { border:1px solid #13816b; border-radius:4px; }
        ''')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 25, 30, 16)
        layout.setSpacing(9)
        logo_label = QLabel()
        logo_label.setAccessibleName(_copy('p2.native.shell.startup.efantas_logo_c07b0e', 'Efantas logo'))
        logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_label.setPixmap(QIcon(str(logo)).pixmap(100, 100))
        layout.addWidget(logo_label)
        for name, value in [('name', 'Efantas'), ('caption', _copy('p2.native.shell.startup.a_workspace_connecting_models_and_domains_7fcec4', 'A workspace connecting models and domains'))]:
            label = QLabel(value)
            label.setObjectName('startup-' + name)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label)
        layout.addSpacing(14)
        self.status = QLabel(_copy('p2.native.shell.startup.preparing_the_workspace_cb0248', 'Preparing the workspace'))
        self.status.setObjectName('startup-status')
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status)
        progress = QProgressBar()
        progress.setAccessibleName(_copy('p2.native.shell.startup.preparing_the_app_9e336f', 'Preparing the app'))
        progress.setRange(0, 0)  # Activity indicator, not invented completion percentage.
        progress.setTextVisible(False)
        progress.setFixedSize(220, 4)
        layout.addWidget(progress, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()
        footer = QHBoxLayout()
        version_label = QLabel('Desktop ' + version)
        version_label.setObjectName('startup-version')
        footer.addWidget(version_label)
        footer.addStretch()
        close = QPushButton(_copy('shell.close', 'Close'))
        close.setAccessibleName(_copy('p2.native.shell.startup.cancel_app_startup_6998cd', 'Cancel app startup'))
        close.clicked.connect(self.close)
        footer.addWidget(close)
        layout.addLayout(footer)
        QShortcut(QKeySequence('Escape'), self).activated.connect(self.close)
        screen = self.screen()
        if screen:
            self.move(screen.availableGeometry().center() - self.rect().center())

    def closeEvent(self, event):
        self.cancelled.emit()
        event.accept()


class StartupFlow(QObject):
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, app, controller, logo, version, *, minimum_ms=1000, timeout_ms=20000):
        super().__init__(app)
        self.app, self.controller = app, controller
        self.minimum_ms, self.timeout_ms = minimum_ms, timeout_ms
        self.splash = StartupSplash(logo, version)
        self.splash.cancelled.connect(self.cancel)
        self.window = None
        self.dialog = None
        self.phase = 'idle'
        self.quit_on_close = app.quitOnLastWindowClosed()
        self.clock, self.load_clock = QElapsedTimer(), QElapsedTimer()
        self.poll = QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self._inspect)
        self.waiting = False
        self.document_loaded = False

    def start(self, options, connection_factory=None):
        self.app.setQuitOnLastWindowClosed(False)
        self.phase = 'splash'
        self.clock.start()
        self.splash.show()
        # Let Qt paint the logo before constructing the selector/WebEngine view.
        delay = self.minimum_ms if connection_factory else 80
        QTimer.singleShot(delay, lambda: self._choose(connection_factory) if connection_factory else self._open(options))

    def _choose(self, factory):
        if self.phase != 'splash':
            return
        try:
            # An optional advanced selector belongs to the first workspace too.
            if getattr(self.controller, 'inline_selectors', False):
                self.window = self.controller.open({'welcome': True})
            self.dialog = factory()
        except (ValueError, OSError, RuntimeError):
            self._fail(_copy('p2.native.shell.startup.could_not_open_the_workspace_selection_screen_669f83', 'Could not open the workspace selection screen.'))
            return
        self.phase = 'choosing'
        self.dialog.finished.connect(self._selected)
        spec = spec_from_file_location('efantas_startup_inline', Path(__file__).with_name('inline_dialogs.py'))
        inline = module_from_spec(spec); spec.loader.exec_module(inline)
        inline.present_dialog(self.dialog, self.window)
        self.splash.hide()

    def _selected(self, result):
        if self.phase != 'choosing':
            return
        if result != QDialog.DialogCode.Accepted:
            self.cancel()
            return
        options = self.dialog.options
        self.dialog.deleteLater()
        self.dialog = None
        self.splash.status.setText(_copy('p2.native.shell.startup.loading_the_workspace_b70eb3', 'Loading the workspace'))
        self.splash.show()
        if self.window is None:
            # Standalone/test controllers may intentionally have no app host.
            self.phase = 'splash'
            QTimer.singleShot(80, lambda: self._open(options))
            return
        self.phase = 'loading'
        self.load_clock.start()
        self.controller._replace(options)
        self.window = self.controller.window
        self.window.view.loadFinished.connect(self._loaded)
        self.poll.start()

    def _open(self, options):
        if self.phase != 'splash':
            if options.get('connection_transport'):
                self.controller.release_options(options)
            return
        self.phase = 'loading'
        self.splash.status.setText(_copy('p2.native.shell.startup.loading_the_workspace_b70eb3', 'Loading the workspace'))
        self.load_clock.start()
        try:
            self.window = self.controller.open(options, show=False)
        except (ValueError, OSError, RuntimeError):
            self._fail(_copy('p2.native.shell.startup.could_not_open_the_workspace_check_the_connection_options_dfc1f8', 'Could not open the workspace. Check the connection options and app files.'))
            return
        self.window.view.loadFinished.connect(self._loaded)
        self.poll.start()

    def _loaded(self, ok):
        if self.phase != 'loading':
            return
        if not ok:
            self._fail(_copy('p2.native.shell.startup.could_not_load_the_app_screen_check_that_the_complete_app_95af70', 'Could not load the app screen. Check that the complete app folder is present.'))
            return
        self.document_loaded = True

    def _inspect(self):
        if self.phase != 'loading':
            return
        if self.window.closed:
            self.cancel()
            return
        if self.load_clock.elapsed() > self.timeout_ms:
            self._fail(_copy('p2.native.shell.startup.app_screen_preparation_timed_out_restart_the_app_93313c', 'App screen preparation timed out. Restart the app.'))
            return
        if self.load_clock.elapsed() > 5000:
            self.splash.status.setText(_copy('p2.native.shell.startup.preparing_the_screen_is_taking_longer_than_expected_41f86d', 'Preparing the screen is taking longer than expected…'))
        if self.waiting or not self.document_loaded:
            return
        self.waiting = True
        self.window.page.runJavaScript(
            "Boolean(window.EfantasDesktop?.ready && document.querySelector('#main h1'))", self._inspected)

    def _inspected(self, ready):
        self.waiting = False
        if self.phase != 'loading' or not ready or self.clock.elapsed() < self.minimum_ms:
            return
        self.phase = 'ready'
        self.poll.stop()
        self.window.show()
        self.splash.hide()
        self.app.setQuitOnLastWindowClosed(self.quit_on_close)
        self.ready.emit(self.window)

    def _release(self):
        self.poll.stop()
        self.splash.hide()
        if self.dialog:
            self.dialog.reject()
            self.dialog.deleteLater()
            self.dialog = None
        if self.window and not self.window.closed:
            self.window.close()

    def _fail(self, message):
        if self.phase in ('failed', 'cancelled', 'ready'):
            return
        self.phase = 'failed'
        self._release()
        # Keep the process alive while the caller shows its non-modal error box.
        self.failed.emit(message)

    def cancel(self):
        if self.phase in ('ready', 'cancelled', 'failed'):
            return
        self.phase = 'cancelled'
        self._release()
        self.app.setQuitOnLastWindowClosed(self.quit_on_close)
        self.app.exit(0)
