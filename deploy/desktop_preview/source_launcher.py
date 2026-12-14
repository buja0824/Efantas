"""Menu entry for a source run on Linux, so the dock shows the app icon.

A source run (python deploy/desktop_preview/launch.py, as in the Quick Start) has no desktop entry of its own: GNOME then matches its
window to no app and the dock shows a generic gear. The installers write ~/.local/share/applications/efantas-desktop.desktop for an
installed app; a source run writes the same entry for its own checkout. The window finds it by either name the app gives it: the desktop
file name (efantas-desktop: the Wayland app id, and _GTK_APPLICATION_ID on X11) and the X11 window class (the application name,
DesktopPreview), which the entry repeats as StartupWMClass.

It writes only on Linux, from a source checkout (the frozen bundle's entry is the installer's), on a desktop platform (xcb or Wayland,
not offscreen), and only its own entry: a missing one, or one it wrote that now differs (another checkout or interpreter). An entry
without its marker line — an installer's or the user's — is never changed. EFANTAS_NO_DESKTOP_ENTRY=1 turns it off.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import sys
import tempfile

MARKER = 'X-Efantas-Source-Checkout'
OPT_OUT = 'EFANTAS_NO_DESKTOP_ENTRY'
_DESKTOP_ID = re.compile(r'[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*')
_READ_LIMIT = 64 * 1024


def applications_dir(environ):
    """$XDG_DATA_HOME/applications, or ~/.local/share/applications; None without an absolute home."""
    data = environ.get('XDG_DATA_HOME') or ''
    if os.path.isabs(data):
        return Path(data) / 'applications'
    home = environ.get('HOME') or ''
    return Path(home) / '.local/share/applications' if os.path.isabs(home) else None


def _plain(value):
    """A value an entry line can hold: non-empty UTF-8 text without control characters."""
    text = str(value)
    try:
        text.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return bool(text) and not any(ord(char) < 0x20 or ord(char) == 0x7f for char in text)


def _string(value):
    """The string escape of an entry value; the values here never hold control characters."""
    return str(value).replace('\\', '\\\\')


def _argument(value):
    """One quoted Exec argument (Desktop Entry Specification, "The Exec key"): a backslash before " ` $ and itself, % as %%.

    The whole Exec value then takes the string escape too, so a literal backslash ends up as four."""
    quoted = str(value)
    for char in ('\\', '"', '`', '$'):
        quoted = quoted.replace(char, '\\' + char)
    return '"' + quoted.replace('%', '%%') + '"'


def entry_text(*, name, python, script, icon, checkout, window_class):
    """The entry: start this checkout's launch.py with this interpreter, show the app icon and match the app's window."""
    return ''.join(line + '\n' for line in (
        '[Desktop Entry]',
        'Type=Application',
        'Name=' + _string(name),
        'Exec=' + _string(_argument(python) + ' ' + _argument(script)),
        'TryExec=' + _string(python),
        'Path=' + _string(checkout),
        'Icon=' + _string(icon),
        'Terminal=false',
        'Categories=Utility;',
        'StartupWMClass=' + _string(window_class),
        MARKER + '=' + _string(checkout)))


def is_own(text):
    """True when the [Desktop Entry] group holds this module's marker key."""
    group = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('[') and line.endswith(']'):
            group = line[1:-1]
        elif group == 'Desktop Entry' and '=' in line and line.split('=', 1)[0].strip() == MARKER:
            return True
    return False


def _write(directory, target, text, *, replace):
    """Write the entry atomically: a reader sees the old file or the whole new one, never a part.

    A missing entry is only created while still missing; returns False when a launcher appeared meanwhile (it is kept)."""
    directory.mkdir(parents=True, exist_ok=True)
    # Not ending in .desktop, so the desktop never reads the half-written file as an entry.
    handle, temporary = tempfile.mkstemp(dir=directory, prefix='.' + target.name + '.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o644)
        if replace:
            os.replace(temporary, target)
            return True
        try:
            os.link(temporary, target)
        except FileExistsError:
            return False
        except OSError:  # a file system without hard links
            if os.path.lexists(target):
                return False
            os.replace(temporary, target)
        return True
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def ensure(*, platform, window_class, desktop_id, name, script, icon, checkout, python=None, environ=None):
    """Keep this checkout's menu entry: write it when missing, rewrite it when it is this module's own and differs.

    Returns what happened: 'written', 'updated', 'current', 'foreign' (not this module's entry, left as it is), 'off'
    (EFANTAS_NO_DESKTOP_ENTRY), 'skipped' (not a source run on a Linux desktop, or a value an entry cannot hold) or 'failed'."""
    env = os.environ if environ is None else environ
    if (env.get(OPT_OUT) or '0') != '0':
        return 'off'
    if not sys.platform.startswith('linux') or getattr(sys, 'frozen', False):
        return 'skipped'
    if not (platform == 'xcb' or str(platform).startswith('wayland')):
        return 'skipped'
    desktop_id = str(desktop_id or '').removesuffix('.desktop')
    python = sys.executable if python is None else python
    paths = (python, script, icon, checkout)
    # GLib looks the program up before it turns %% back into %, so it drops an entry whose interpreter path holds a %.
    if not (_DESKTOP_ID.fullmatch(desktop_id) and all(_plain(value) for value in (name, window_class, *paths))
            and all(os.path.isabs(str(path)) for path in paths) and '%' not in str(python)
            and os.path.isfile(python) and os.path.isfile(script) and os.path.isfile(icon) and os.path.isdir(checkout)):
        return 'skipped'
    directory = applications_dir(env)
    if directory is None or not _plain(directory):
        return 'skipped'
    target = directory / (desktop_id + '.desktop')
    text = entry_text(name=name, python=python, script=script, icon=icon, checkout=checkout, window_class=window_class)
    try:
        try:
            info = os.lstat(target)
        except FileNotFoundError:
            return 'written' if _write(directory, target, text, replace=False) else 'foreign'
        if not stat.S_ISREG(info.st_mode) or info.st_size > _READ_LIMIT:
            return 'foreign'
        try:
            current = target.read_bytes().decode('utf-8')
        except ValueError:
            return 'foreign'
        if not is_own(current):
            return 'foreign'
        if current == text:
            return 'current'
        _write(directory, target, text, replace=True)
        return 'updated'
    except OSError:
        return 'failed'
