from pathlib import Path
import importlib.metadata
import importlib.util
import os
import sys
from PyInstaller.utils.hooks import collect_data_files

sys.path.insert(0, SPECPATH)
from manifest import inputs, NATIVE_MODULES
from qt_policy import EXCLUDED_BINDINGS, trim_unused

root = Path(os.environ.get('EFANTAS_DESKTOP_SOURCE_ROOT', Path(SPECPATH).resolve().parents[2])).resolve()
datas = inputs(root)
# jsonschema checks the bundled shared schemas using its own offline metaschemas.
datas += collect_data_files('jsonschema_specifications')
datas.append((os.environ['EFANTAS_DESKTOP_BUILD_INFO'], '.'))
# Include the license/notice files supplied by the installed runtime wheels; typing_extensions
# is frozen in where referencing needs it (Python before 3.13), so its license goes with it there.
for package in ('PySide6', 'PySide6_Essentials', 'PySide6_Addons', 'shiboken6', 'PyInstaller',
                'jsonschema', 'referencing', 'jsonschema-specifications', 'attrs', 'rpds-py',
                'rfc3339-validator', 'rfc3986-validator', 'six') + (
                    ('typing_extensions',) if importlib.util.find_spec('typing_extensions') else ()):
    distribution = importlib.metadata.distribution(package)
    for item in distribution.files or []:
        if any('license' in part.lower() or part.lower().startswith(('copying', 'notice')) for part in item.parts):
            source = distribution.locate_file(item)
            if source.is_file():
                datas.append((str(source), str(Path('licenses') / package / item.parent)))

a = Analysis([str(Path(SPECPATH) / 'entry.py')],
             pathex=[str(root / 'deploy/desktop_preview')],
             binaries=[], datas=datas, hiddenimports=list(NATIVE_MODULES) + ['jsonschema', 'referencing', 'jsonschema_specifications', 'rfc3339_validator', 'rfc3986_validator'],
             hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=list(EXCLUDED_BINDINGS), noarchive=False)
a.binaries = trim_unused(a.binaries)
a.datas = trim_unused(a.datas)
system_libraries = os.environ.get('EFANTAS_PUBLIC_SYSTEM_LIBRARIES')
if system_libraries:
    from system_libraries import GLIB_LICENSES, select_system_libraries
    a.binaries = select_system_libraries(a.binaries, system_libraries)
    a.datas.append(('licenses/GLib/copyright', str(Path(system_libraries) / 'copyright'), 'DATA'))
    a.datas.append(('licenses/GLib/provenance.json', str(Path(system_libraries) / 'manifest.json'), 'DATA'))
    a.datas.extend(('licenses/GLib/common-licenses/' + name,
                   str(Path(system_libraries) / 'common-licenses' / name), 'DATA')
                  for name in GLIB_LICENSES)
if sys.platform == 'linux':
    from native_notices import collect_native_notices
    notice_inputs = collect_native_notices(
        a.binaries, Path(os.environ['EFANTAS_DESKTOP_BUILD_INFO']).parent / 'work/native-notices',
        binding_notices=root / 'deploy/desktop_preview/packaging/notices/PySide6-6.9.2',
        qt_notices=root / 'deploy/desktop_preview/packaging/notices',
        system_libraries=system_libraries)
    a.datas.extend((str(Path(destination) / Path(source).name), source, 'DATA')
                   for source, destination in notice_inputs)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='EfantasDesktop',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          icon=str(root / 'deploy/ops_web/static/desktop/assets/app-icon.ico') if sys.platform == 'win32' else None,
          console=sys.platform not in ('win32', 'darwin'))
collection = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='EfantasDesktop')
if sys.platform == 'darwin':
    app = BUNDLE(collection, name='EfantasDesktop.app',
                 bundle_identifier='com.efantas.desktop.preview',
                 info_plist={'NSHighResolutionCapable': True,
                             'CFBundleShortVersionString': '0.96.0'})
