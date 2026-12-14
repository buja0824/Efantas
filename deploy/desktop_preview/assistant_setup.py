"""Portable, bounded discovery of the local Python/MCP bridge. No backend changes."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QCoreApplication, QObject, QProcess, QProcessEnvironment, QTimer, Signal



from pathlib import Path as _LocalePath
from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
_copy_spec = _locale_spec_for(__name__ + "_copy_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_copy_spec)
_copy_spec.loader.exec_module(_locale)

def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

PROBE = """import sys
assert sys.version_info >= (3, 10)
sys.path = [p for p in sys.path if p]
import requests
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP
print('EFANTAS_MCP_READY')
"""


def process_environment():
    """Same clean environment for checks and execution; no API keys or Qt loader paths."""
    env = QProcessEnvironment()
    system = QProcessEnvironment.systemEnvironment()
    for key in ('PATH', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'SYSTEMROOT', 'WINDIR', 'TMP', 'TEMP', 'LANG'):
        if system.contains(key):
            env.insert(key, system.value(key))
    env.insert('PYTHONDONTWRITEBYTECODE', '1')
    return env


def _children(path):
    try:
        # Inspect known environment/install directories only, never recurse over a disk.
        from itertools import islice
        return sorted(islice(path.iterdir(), 128))
    except OSError:
        return []


def candidates(*, saved=('', ''), project=None, home=None, environ=None,
               executable=None, module_file=None, platform=None, frozen=None):
    home = Path.home() if home is None else Path(home)
    env = os.environ if environ is None else environ
    executable = Path(sys.executable if executable is None else executable)
    module_file = Path(__file__ if module_file is None else module_file)
    platform = sys.platform if platform is None else platform
    frozen = getattr(sys, 'frozen', False) if frozen is None else frozen
    roots, scripts, pythons = [], [], []

    def root(path):
        if path:
            path = Path(path).expanduser().absolute()
            if path not in roots:
                roots.append(path)

    def file(target, path):
        if not path:
            return
        path = Path(path).expanduser().absolute()
        # Preserve a venv's executable path: resolving its symlink loses the environment.
        if path.is_file() and str(path) not in target:
            target.append(str(path))

    if project:
        root(project)
    root(env.get('EFANTAS_REPO'))
    for anchor in (module_file, executable):
        for parent in list(anchor.absolute().parents)[:5]:
            root(parent)
            root(parent / 'Project_Efantas')
    for container in (home, home / 'Documents', home / 'Desktop', home / 'Projects',
                      home / 'projects', home / 'Jetson_workspace'):
        root(container / 'Project_Efantas')
        for child in _children(container):
            if child.name.lower().startswith(('efantas', 'project_efantas')):
                root(child)
    for base in (home / '.local/opt/efantas', Path(env.get('LOCALAPPDATA', home)) / 'Efantas'):
        root(base / 'Project_Efantas')
        for release in reversed(_children(base / 'releases')):
            root(release / 'Project_Efantas')
    if project:
        file(scripts, Path(project) / 'deploy/pc_tools/mcp_server.py')
    else:
        file(scripts, saved[1])
        for base in roots:
            file(scripts, base / 'deploy/pc_tools/mcp_server.py')

    file(pythons, saved[0])

    def python_in(prefix):
        if prefix:
            prefix = Path(prefix)
            for suffix in (('Scripts/python.exe', 'python.exe') if platform == 'win32'
                           else ('bin/python', 'bin/python3')):
                file(pythons, prefix / suffix)

    for key in ('EFANTAS_VENV', 'VIRTUAL_ENV', 'CONDA_PREFIX'):
        python_in(env.get(key))
    python_in(home / '.efantas/venv')
    for base in roots:
        for name in ('.venv', 'venv'):
            python_in(base / name)
    if not frozen:
        file(pythons, executable)
    for name in ('anaconda3', 'miniconda3', 'miniforge3', 'mambaforge', '.conda'):
        base = home / name
        for prefix in _children(base / 'envs'):
            python_in(prefix)
        python_in(base)
    try:
        registry = home / '.conda/environments.txt'
        if registry.stat().st_size <= 16384:
            for line in registry.read_text(encoding='utf-8').splitlines()[:64]:
                if Path(line).is_absolute():
                    python_in(line)
    except (OSError, UnicodeError):
        pass
    if platform == 'win32':
        for base in (Path(env.get('LOCALAPPDATA', home)) / 'Programs/Python',
                     Path(env.get('ProgramFiles', home))):
            for child in _children(base):
                if child.name.lower().startswith('python'):
                    python_in(child)
    if platform == 'darwin':
        for base in (home / 'Library/Frameworks/Python.framework/Versions',
                     Path('/Library/Frameworks/Python.framework/Versions')):
            for child in _children(base):
                python_in(child)
    for folder in env.get('PATH', '').split(os.pathsep):
        if not folder or not Path(folder).is_absolute():
            continue
        for name in (('python.exe', 'python3.exe') if platform == 'win32' else ('python3', 'python')):
            # Windows Store aliases can open an installer instead of starting Python.
            if platform != 'win32' or 'windowsapps' not in folder.lower():
                file(pythons, Path(folder) / name)
    if platform != 'win32':
        for folder in ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin'):
            file(pythons, Path(folder) / 'python3')
    return pythons[:32], scripts[:16]


class PathStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else None

    def read(self):
        try:
            if self.path and self.path.stat().st_size <= 16384:
                value = json.loads(self.path.read_text(encoding='utf-8'))
                paths = value.get('paths') if isinstance(value, dict) and value.get('version') == 1 else None
                if isinstance(paths, list) and len(paths) == 2 and all(
                        isinstance(p, str) and 0 < len(p) <= 4096 and Path(p).is_absolute() for p in paths):
                    return tuple(paths)
        except (OSError, ValueError):
            pass
        return ('', '')

    def save(self, paths):
        if not self.path:
            return
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='mcp-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({'version': 1, 'paths': list(paths)}, stream, ensure_ascii=False)
                stream.write('\n')
            os.replace(temporary, self.path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)


class Discovery(QObject):
    """Probe interpreters asynchronously. Never run the server during discovery."""
    changed = Signal(str)
    finished = Signal(object, str)

    def __init__(self, parent=None, *, timeout_ms=3500, budget_ms=20000):
        super().__init__(parent)
        self.process = None
        self.timeout_ms = timeout_ms
        self.queue = []
        self.script = ''
        self.output = b''
        self.cancelled = True
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._expired)
        self.next_timer = QTimer(self)
        self.next_timer.setSingleShot(True)
        self.next_timer.timeout.connect(self._next)
        self.budget = QTimer(self)
        self.budget.setSingleShot(True)
        self.budget.setInterval(budget_ms)
        self.budget.timeout.connect(self._budget_expired)

    def start(self, pythons, scripts):
        self.cancel()
        self.cancelled = False
        self.queue = list(pythons)
        self.script = next((p for p in scripts if Path(p).is_absolute() and Path(p).is_file()), '')
        if not self.script:
            self._finish(None, _copy('p2.native.assistant.assistant_setup.could_not_find_efantas_connection_files_select_the', 'Could not find Efantas connection files. Select the Efantas project folder below. An app-only installation also needs the server source. Chat remains available with MCP disabled.'))
            return
        if not self.queue:
            self._finish(None, _copy('p2.native.assistant.assistant_setup.could_not_find_python_use_the_python_environment', 'Could not find Python. Use the Python environment created during server installation. Select Python in advanced settings or disable MCP to start chatting.'))
            return
        self.budget.start()
        self._next()

    def _next(self):
        if self.cancelled:
            return
        if not self.queue:
            self._finish(None, _copy('p2.native.assistant.assistant_setup.could_not_find_a_python_environment_for_mcp', 'Could not find a Python environment for MCP. Python 3.10 or later with mcp and requests is required. Check the server environment or select another Python in advanced settings.'))
            return
        python = self.queue.pop(0)
        if not Path(python).is_absolute() or not Path(python).is_file():
            self.next_timer.start(0)
            return
        proc = QProcess(self)
        self.process = proc
        self.output = b''
        proc.setProcessEnvironment(process_environment())
        proc.setWorkingDirectory(str(Path(python).parent))
        proc.readyReadStandardOutput.connect(lambda: self._read(proc))
        proc.readyReadStandardError.connect(lambda: proc.readAllStandardError())
        proc.finished.connect(lambda code, status: self._done(proc, python, code, status))
        proc.errorOccurred.connect(lambda _: self._done(proc, python, -1, None))
        self.changed.emit(_copy('p2.native.assistant.assistant_setup.checking_connection_tools_on_this_pc', 'Checking connection tools on this PC…'))
        self.timer.start(self.timeout_ms)
        proc.start(python, ['-E', '-B', '-c', PROBE])

    def _read(self, proc):
        data = bytes(proc.readAllStandardOutput())
        if proc is self.process:
            self.output = (self.output + data)[-4096:]

    def _done(self, proc, python, code, status):
        if proc is not self.process:
            return
        self._read(proc)
        ok = code == 0 and status == QProcess.ExitStatus.NormalExit and b'EFANTAS_MCP_READY' in self.output.splitlines()
        self._dispose()
        if ok:
            self._finish((python, self.script), _copy('p2.native.assistant.assistant_setup.connection_tools_found_you_do_not_need_to', 'Connection tools found. You do not need to enter their paths.'))
        else:
            self.next_timer.start(0)

    def _dispose(self):
        self.timer.stop()
        proc, self.process = self.process, None
        if proc:
            if proc.state() != QProcess.ProcessState.NotRunning:
                proc.setParent(QCoreApplication.instance())
                proc.finished.connect(proc.deleteLater)
                proc.kill()
            else:
                proc.deleteLater()

    def _expired(self):
        self._dispose()
        self._next()

    def _budget_expired(self):
        self._finish(None, _copy('p2.native.assistant.assistant_setup.automatic_detection_took_too_long_and_was_stopped', 'Automatic detection took too long and was stopped. Try again or select the paths in advanced settings.'))

    def _finish(self, paths, message):
        self.cancel()
        self.finished.emit(paths, message)

    def cancel(self):
        self.cancelled = True
        self.budget.stop()
        self.next_timer.stop()
        self._dispose()
