"""Select distribution GLib files for a public build without changing host libraries."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re


GLIB_NAMES = tuple('lib' + name + '-2.0.so.0'
                   for name in ('gio', 'glib', 'gmodule', 'gobject', 'gthread'))
GLIB_PACKAGES = frozenset(('libglib2.0-0', 'libglib2.0-0t64'))
GLIB_LICENSES = ('LGPL-2', 'LGPL-2.1', 'LGPL-3', 'GPL-2', 'GPL-3',
                 'MPL-1.1', 'Apache-2.0', 'CC0-1.0')


def verified_system_libraries(folder):
    """Validate operator-supplied package provenance, hashes, and unmodified files."""
    folder = Path(folder).resolve()
    home = Path.home().resolve()
    if folder.is_relative_to(home):
        raise ValueError('Public system libraries must be outside the user home directory')
    manifest = folder / 'manifest.json'
    if not manifest.resolve().is_relative_to(folder):
        raise ValueError('System library manifest symlink escapes the verified directory')
    document = json.loads(manifest.read_text(encoding='utf-8'))
    if not isinstance(document, dict):
        raise ValueError('System library manifest must be a JSON object')
    package = document.get('package') or {}
    if not isinstance(package, dict):
        raise ValueError('System library package provenance must be a JSON object')
    if (document.get('schema') != 1 or package.get('origin') != 'Ubuntu'
            or not package.get('version') or package.get('name') not in GLIB_PACKAGES
            or not re.fullmatch(r'[0-9a-f]{64}', package.get('sha256') or '')
            or not re.fullmatch(r'[A-Za-z0-9.:+~_-]{1,80}', package.get('version') or '')
            or set(document) != {'schema', 'package', 'files', 'notice_sha256', 'licenses'}
            or set(package) - {'origin', 'name', 'version', 'archive', 'sha256'}):
        raise ValueError('System library manifest needs distribution package provenance')
    archive = package.get('archive')
    if archive is not None and (not re.fullmatch(r'[A-Za-z0-9.+~_-]+\.deb', archive)
                                or Path(archive).name != archive):
        raise ValueError('Package provenance must use a relative archive name')
    entries = document.get('files') or []
    if (not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries)
            or {entry.get('name') for entry in entries} != set(GLIB_NAMES) or len(entries) != len(GLIB_NAMES)):
        raise ValueError('System library manifest must list the complete GLib library family')
    for entry in entries:
        if set(entry) != {'name', 'sha256'}:
            raise ValueError('System library manifest cannot contain build paths')
        path = folder / entry['name']
        if not path.resolve().is_relative_to(folder):
            raise ValueError('System library symlink escapes the verified directory')
        data = path.read_bytes()
        if not data.startswith(b'\x7fELF') or hashlib.sha256(data).hexdigest() != entry.get('sha256'):
            raise ValueError('System library bytes do not match the recorded distribution file')
        if str(home).encode() in data:
            raise ValueError('System library contains a private build path')
    notice = folder / 'copyright'
    if (not notice.resolve().is_relative_to(folder) or not notice.is_file()
            or hashlib.sha256(notice.read_bytes()).hexdigest() != document.get('notice_sha256')):
        raise ValueError('System library copyright notice is missing or changed')
    licenses = document.get('licenses')
    if (not isinstance(licenses, list) or not all(isinstance(entry, dict) for entry in licenses)
            or {entry.get('name') for entry in licenses} != set(GLIB_LICENSES)
            or len(licenses) != len(GLIB_LICENSES)):
        raise ValueError('System library license texts are incomplete')
    for entry in licenses:
        path = folder / 'common-licenses' / entry['name']
        if (set(entry) != {'name', 'sha256'} or not path.resolve().is_relative_to(folder)
                or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry.get('sha256')):
            raise ValueError('System library license text is missing or changed')
    # Debian copyright notices refer to full texts outside their package. Carry
    # every referenced text into the app instead of leaving dead host paths.
    referenced = set(re.findall(r'/usr/share/common-licenses/([A-Za-z0-9.-]+)',
                                notice.read_text(encoding='utf-8')))
    referenced = {name.rstrip('.') for name in referenced}
    if not referenced <= set(GLIB_LICENSES):
        raise ValueError('System library copyright references an unbundled license text')
    return document


def select_system_libraries(binaries, folder):
    """Choose verified source files before COLLECT; no binary bytes are patched."""
    folder = Path(folder).resolve()
    verified_system_libraries(folder)
    selected = []
    for destination, source, kind in binaries:
        name = Path(destination).name
        if name in GLIB_NAMES:
            source = str(folder / name)
        selected.append((destination, source, kind))
    present = {Path(destination).name for destination, _, _ in selected}
    selected.extend((name, str(folder / name), 'BINARY') for name in GLIB_NAMES if name not in present)
    return selected
