"""Wrap the backend release and the frozen desktop in a guided Linux installer.

The payload includes backend requirements and setup scripts. Common server packages are prepared by the default integrated install.
Device-specific GPU tools are added when PC analysis is selected; drivers are not installed.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import tarfile
import tempfile

try:
    from public_snapshot import export_snapshot, private_environment_path, require_notice_environments, snapshot_manifest, source_identity, verify_bundled_notices
except ModuleNotFoundError:
    import importlib.util
    _spec = importlib.util.spec_from_file_location('public_snapshot', Path(__file__).with_name('public_snapshot.py'))
    _snapshot = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_snapshot)
    export_snapshot, snapshot_manifest = _snapshot.export_snapshot, _snapshot.snapshot_manifest
    source_identity = _snapshot.source_identity
    verify_bundled_notices = _snapshot.verify_bundled_notices
    require_notice_environments = _snapshot.require_notice_environments
    private_environment_path = _snapshot.private_environment_path

ROOT = Path(__file__).resolve().parents[3]

import importlib.util as _installer_import
_locale_spec = _installer_import.spec_from_file_location('efantas_installer_locale', Path(__file__).with_name('installer_locale.py'))
_installer_locale = _installer_import.module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_installer_locale)



HEADER_TEMPLATE = r'''#!/bin/bash
set -euo pipefail
VERSION='@VERSION@'
EXPECTED='@SHA@'
MIN_GLIBC='@GLIBC@'
PREFIX="$HOME/.local/opt/efantas"
MODE=""; REMOTE=""; PC_IP=""; PORT=0; CUSTOM=0
APP_LANGUAGE=en; LANGUAGE_SET=0; ACTION=""
# First run follows the system language: Korean for a Korean locale, English otherwise.
case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in ko|ko_*|ko.*|ko@*|korean|korean.*) APP_LANGUAGE=ko;; esac
say() {
  if [ "$APP_LANGUAGE" = en ]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi
}
usage() {
  say "@I18N_DD4F1A91A0B759@" "Efantas $VERSION: --integrated (default) | --app-only | --local | --embedded user@ip | --no-edge"
  say '@I18N_615F0636889023@' 'The default installs the app and shared analysis tools. Choose your device in the app.'
  say '@I18N_3533D2A6D99F0A@' 'Language: --language ko|en. Your existing app language is kept.'
  say '@I18N_CB67D6C0C1D0F2@' 'Run this installer again to add a server. --port NUMBER (automatic by default), --pc-ip ADDRESS, --prefix PATH'
  say '@I18N_C9EB907A18BFC1@' 'Each server setup needs internet access and about 5.5GB or more free space. Local PC analysis needs an NVIDIA GPU and CUDA.'
}
while [ $# -gt 0 ]; do
  case "$1" in
    --integrated|--app-only|--local|--no-edge|--extract-only) [ -z "$MODE" ] || exit 2; MODE="$1"; shift;;
    --embedded|--jetson) [ -z "$MODE" ] || exit 2; MODE=--embedded; REMOTE="${2:?user@address is required}"; shift 2;;
    --port) PORT="${2:?port is required}"; shift 2;;
    --pc-ip) PC_IP="${2:?server PC address is required}"; shift 2;;
    --prefix) PREFIX="${2:?installation path is required}"; CUSTOM=1; shift 2;;
    --language) APP_LANGUAGE="${2:?language ko or en is required}"; LANGUAGE_SET=1; shift 2;;
    --print-plan) ACTION=plan; shift;;
    --help|-h) ACTION=help; shift;;
    *) usage; exit 2;;
  esac
done
case "$APP_LANGUAGE" in ko|en) ;; *) printf '%s\n' '@I18N_65A8AFBDC3C2AF@'; exit 2;; esac
if [ -n "$ACTION" ]; then
  usage
  [ "$ACTION" != plan ] || say "@I18N_AA5EBEA5B1E2FC@" "Install location: $PREFIX/releases/$VERSION / glibc >= $MIN_GLIBC"
  exit 0
fi
[[ "$PORT" =~ ^[0-9]+$ ]] && [ "$PORT" -le 65535 ] || { say '@I18N_A1DC77776B3289@' 'Use a port from 1 to 65535, or 0 for automatic selection.'; exit 2; }
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { say '@I18N_8E9BE12E21AE60@' 'This installer is for Linux x86_64.'; exit 1; }
command -v python3 >/dev/null || { say '@I18N_518FA2137A43A6@' 'Python 3 is required to manage the installation.'; exit 1; }
ACTUAL="$(getconf GNU_LIBC_VERSION | awk '{print $2}')"
[ "$(printf '%s\n' "$MIN_GLIBC" "$ACTUAL" | sort -V | head -1)" = "$MIN_GLIBC" ] || { say "@I18N_06F5B1FF000D3D@" "glibc $MIN_GLIBC or newer is required."; exit 1; }
if [ -t 0 ] && [ "$LANGUAGE_SET" = 0 ] && [ "$MODE" != --extract-only ]; then
  # Read only the default app profile. Saved app settings take precedence, then the system language;
  # pressing Enter is not an explicit language change during reinstallation.
  APP_LANGUAGE="$(EFANTAS_SYSTEM_LANGUAGE="$APP_LANGUAGE" python3 - <<'EFANTAS_LANGUAGE_DEFAULT'
import json
import os
from pathlib import Path
directory = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share') / 'Efantas/DesktopPreview'
language = os.environ.get('EFANTAS_SYSTEM_LANGUAGE') if os.environ.get('EFANTAS_SYSTEM_LANGUAGE') in ('ko', 'en') else 'en'
for name, limit in (('desktop.json', 65536), ('installer-language.json', 4096)):
    try:
        with (directory / name).open(encoding='utf-8') as stream:
            raw = stream.read(limit + 1)
        value = json.loads(raw) if len(raw) <= limit else None
        if isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 1 and value.get('language') in ('ko', 'en'):
            language = value['language']
            break
    except (OSError, ValueError, RecursionError):
        pass
print(language)
EFANTAS_LANGUAGE_DEFAULT
)"
  printf '%s\n' '@I18N_686FD0A757164E@'
  if [ "$APP_LANGUAGE" = en ]; then printf '%s\n' 'Enter: English'; else printf '%s\n' '@I18N_2010053A49D7E4@'; fi
  read -r -p '[1/2]: ' LANGUAGE_CHOICE
  case "$LANGUAGE_CHOICE" in 1|ko) APP_LANGUAGE=ko; LANGUAGE_SET=1;; 2|en) APP_LANGUAGE=en; LANGUAGE_SET=1;; '') ;; *) say '@I18N_A53D5F8432D0D9@' 'Choose 1 or 2.'; exit 2;; esac
  say '@I18N_8841CD66A38E3D@' 'Your existing app language is kept. You can change it in app settings.'
fi
if [ -z "$MODE" ]; then
  [ -t 0 ] || { say '@I18N_A3FE0828B340EA@' 'For an unattended install, specify --integrated or another install mode.'; exit 2; }
  say "@I18N_9198496B74481E@" "Efantas $VERSION integrated installation"
  say '@I18N_417082511971DB@' 'Install the app and shared analysis tools, then choose your device in the app.'
  say '@I18N_2057F619818904@' 'Internet access and about 5.5GB or more free space are needed. GPU tools are added when you choose PC analysis.'
  if [ -t 0 ]; then
    PROMPT='@I18N_498957E69EE0A6@'; [ "$APP_LANGUAGE" != en ] || PROMPT='Start installation? [Y/n]: '
    read -r -p "$PROMPT" CHOICE
    case "${CHOICE:-Y}" in n|N) exit 0;; esac
  fi
  MODE=--integrated
fi
say '@I18N_3BC25A5EB166B4@' '[■□□□] Checking installer files'
mkdir -p "$PREFIX"
PREFIX="$(cd "$PREFIX" && pwd)"; TARGET="$PREFIX/releases/$VERSION"
exec 9>"$PREFIX/.setup-$VERSION.lock"
flock -n 9 || { say '@I18N_35EA63AF8D0BE4@' 'Another installation of this version is in progress.'; exit 1; }
if [ -e "$TARGET" ]; then
  [ -f "$TARGET/.payload-sha256" ] && [ "$(cat "$TARGET/.payload-sha256")" = "$EXPECTED" ] || { say '@I18N_39AAD24353EFDB@' 'The existing folder has a different installation source. Choose another --prefix.'; exit 1; }
fi
TMP="$(mktemp -d "$PREFIX/.setup-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
LINE="$(awk '/^__EFANTAS_PAYLOAD__$/ {print NR+1; exit}' "$0")"
tail -n +"$LINE" "$0" > "$TMP/payload.tar.gz"
[ "$(sha256sum "$TMP/payload.tar.gz" | cut -d' ' -f1)" = "$EXPECTED" ] || { say '@I18N_D95F11FF2859F6@' 'Installer file verification failed.'; exit 1; }
say '@I18N_C80CC53185DF88@' '[■■□□] Extracting app files'
tar -xzf "$TMP/payload.tar.gz" -C "$TMP"
STAGED="$TMP/efantas-$VERSION-linux-x86_64"
mkdir -p "$PREFIX/releases"
if [ ! -e "$TARGET" ]; then
  mv "$STAGED" "$TARGET"
  printf '%s\n' "$EXPECTED" > "$TARGET/.payload-sha256"
elif [ ! -e "$TARGET/app" ]; then
  mv "$STAGED/app" "$TARGET/app"
fi
[ "$MODE" != --extract-only ] || { say "@I18N_FCEE69E012BB6F@" "Extracted to: $TARGET"; exit 0; }
if command -v ldd >/dev/null; then
  QT_ROOT="$TARGET/app/EfantasDesktop/_internal/PySide6/Qt"
  for LIB in "$QT_ROOT/lib/libQt6WebEngineCore.so.6" "$QT_ROOT/plugins/platforms/libqxcb.so" "$QT_ROOT/lib/libQt6Multimedia.so.6" "$QT_ROOT/plugins/multimedia/libffmpegmediaplugin.so"; do
    if [ -f "$LIB" ]; then
      MISSING="$(ldd "$LIB" 2>/dev/null | awk '/not found/{print $1}' || true)"
      if [ -n "$MISSING" ]; then
        say "@I18N_FFA37255039D10@" "Missing system libraries: $MISSING"
        case "$MISSING" in
          *libpulse.so.0*) say '@I18N_76C59111F90BC7@' 'On Ubuntu, run sudo apt install libpulse0, then run this installer again.';;
        esac
        say '@I18N_A2ADE4A24478BB@' 'System libraries and drivers are not changed automatically.'
        exit 1
      fi
    fi
  done
fi
INSTALL=app
case "$MODE" in --integrated) INSTALL=integrated;; --local) INSTALL=local;; --embedded) INSTALL=remote;; --no-edge) INSTALL=sample;; esac
ARGS=(--install "$INSTALL" --port "$PORT" --remote "$REMOTE" --pc-ip "$PC_IP")
[ "$CUSTOM" = 0 ] || ARGS+=(--custom)
[ "$LANGUAGE_SET" = 0 ] || ARGS+=(--language "$APP_LANGUAGE")
EFANTAS_INSTALLER_LANGUAGE="$APP_LANGUAGE" python3 "$TARGET/install_manager.py" --root "$TARGET" "${ARGS[@]}"
say "@I18N_DC5FBBE4AF44A7@" "Open the app: $TARGET/app/EfantasDesktop/EfantasDesktop"
say '@I18N_76E5366D99D2F1@' 'Connection addresses are saved in the app. Choose this PC or another device there.'
say "@I18N_BF04AB46884CD8@" "Manage or uninstall: bash $TARGET/manage.sh"
exit 0
__EFANTAS_PAYLOAD__
'''
def install_wrapper():
    """The archive's install.sh in both languages, picked when it runs. It asks the install manager it hands over to
    (install_manager --print-language: the caller's language, the one recorded at install, the app's saved one, the system
    language), so its own lines and the manager's agree; only when python3 cannot answer does the locale decide."""
    head = '#!/bin/bash\nset -euo pipefail\n'
    bodies = {}
    for language in ('ko', 'en'):
        text = _installer_locale.text('p5.packaging.installer.wrapper.852da33e2f56d7', language)
        if not text.startswith(head):
            raise ValueError('The install.sh template changed; update install_wrapper.')
        bodies[language] = text[len(head):]
    pick = ('HERE="$(cd "$(dirname "$0")" && pwd)"\n'
            'WRAPPER_LANGUAGE="$(python3 "$HERE/install_manager.py" --print-language --root "$HERE" 2>/dev/null || true)"\n'
            'case "$WRAPPER_LANGUAGE" in ko|en) ;; *)\n'
            '  case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in ' + _installer_locale.LOCALE_PICK + ') WRAPPER_LANGUAGE=ko;; *) WRAPPER_LANGUAGE=en;; esac;;\nesac\n')
    return head + pick + 'if [ "$WRAPPER_LANGUAGE" = ko ]; then\n' + bodies['ko'].rstrip('\n') + '\nelse\n' + bodies['en'].rstrip('\n') + '\nfi\n'


HEADER = _installer_locale.render_template(HEADER_TEMPLATE, {
    "@I18N_DD4F1A91A0B759@": "p5.packaging.header.7e26b4fa176d5e",
    "@I18N_615F0636889023@": "p5.packaging.header.de379ed58f2df1",
    "@I18N_3533D2A6D99F0A@": "p5.packaging.header.cd8fe94fe31585",
    "@I18N_CB67D6C0C1D0F2@": "p5.packaging.header.1aef0c269391bd",
    "@I18N_C9EB907A18BFC1@": "p5.packaging.header.a78cfa581846bb",
    "@I18N_65A8AFBDC3C2AF@": "p5.packaging.header.64132b7f21a2fc",
    "@I18N_AA5EBEA5B1E2FC@": "p5.packaging.header.70f78913690a9f",
    "@I18N_A1DC77776B3289@": "p5.packaging.header.9083d16af2b6b6",
    "@I18N_8E9BE12E21AE60@": "p5.packaging.header.30c8d71498d701",
    "@I18N_518FA2137A43A6@": "p5.packaging.header.62672b545d5edd",
    "@I18N_06F5B1FF000D3D@": "p5.packaging.header.ad3b2ff9f693ae",
    "@I18N_686FD0A757164E@": "p5.packaging.header.b5839a553a9d34",
    "@I18N_2010053A49D7E4@": "p5.packaging.header.e2add0809d8e40",
    "@I18N_A53D5F8432D0D9@": "p5.packaging.header.c65db16997040a",
    "@I18N_8841CD66A38E3D@": "p5.packaging.header.ed201e4e2da0d2",
    "@I18N_A3FE0828B340EA@": "p5.packaging.header.9a52516259982d",
    "@I18N_9198496B74481E@": "p5.packaging.header.3f04ecf5c675e2",
    "@I18N_417082511971DB@": "p5.packaging.header.ca749f0efa1358",
    "@I18N_2057F619818904@": "p5.packaging.header.677ddf24bc638f",
    "@I18N_498957E69EE0A6@": "p5.packaging.header.33da188a195749",
    "@I18N_3BC25A5EB166B4@": "p5.packaging.header.ba8c744b423b8d",
    "@I18N_35EA63AF8D0BE4@": "p5.packaging.header.9ffbf2b4a9f11c",
    "@I18N_39AAD24353EFDB@": "p5.packaging.header.73b6eea3b94814",
    "@I18N_D95F11FF2859F6@": "p5.packaging.header.19d11544620f25",
    "@I18N_C80CC53185DF88@": "p5.packaging.header.7fe5ee0fd53c40",
    "@I18N_FCEE69E012BB6F@": "p5.packaging.header.88b51207b8178d",
    "@I18N_FFA37255039D10@": "p5.packaging.header.f457476ad36aac",
    "@I18N_76C59111F90BC7@": "p5.packaging.header.66107a6c2ad1b7",
    "@I18N_A2ADE4A24478BB@": "p5.packaging.header.1b2ebb9b38b8c2",
    "@I18N_DC5FBBE4AF44A7@": "p5.packaging.header.80090e82ab6c06",
    "@I18N_76E5366D99D2F1@": "p5.packaging.header.a88c0737abbfce",
    "@I18N_BF04AB46884CD8@": "p5.packaging.header.c8e03caed6e703"
})


def desktop_entry(name, executable, icon, *, terminal=False, names=None):
    """Local launcher; desktop-entry escaping is distinct from shell quoting. names: the name in other languages ({'ko': …} → Name[ko]=…),
    which the desktop shows in place of Name when its language matches."""
    def value(text):
        return str(text).replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
    command = str(executable).replace('%', '%%')
    for char in ('\\', '"', '`', '$'):
        command = command.replace(char, '\\' + char)
    if any(not re.fullmatch(r'[a-z]{2,3}(_[A-Z]{2})?', str(lang)) for lang in (names or {})):
        raise ValueError('A desktop entry name needs a language code such as ko or pt_BR.')
    localized = ''.join('\nName[' + lang + ']=' + value(text) for lang, text in (names or {}).items())
    return ('[Desktop Entry]\nType=Application\nName=' + value(name) + localized + '\nExec="' + value(command)
            + '"\nIcon=' + value(icon) + '\nTerminal=' + str(terminal).lower()
            + '\nCategories=Utility;\nStartupWMClass=DesktopPreview\n')


README_KEY = 'p5.packaging.installer.readme.f3af82caf04c44'


def install_readme(version, glibc):
    """README_INSTALL.md of a release: the English text first (a release is read worldwide), then the Korean one — the installer itself
    starts in the system language."""
    values = {'version': version, 'glibc': glibc}
    english, korean = (_installer_locale.text(README_KEY, language, values) for language in ('en', 'ko'))
    return english.rstrip('\n') + '\n\n---\n\n' + korean          # a blank line before the rule, so it never underlines the last paragraph


def launchers(bundle, installer, *, public=False):
    """Companion shortcuts show the logo; an ELF/.run has no embedded shell icon."""
    bundle, installer = bundle.resolve(), installer.resolve()
    if public:
        # Desktop entries need the destination PC's absolute path; the installer
        # creates them there. Portable releases use wrappers based on their own folder.
        for path, command in (
                (bundle / 'launch-app.sh', 'exec "$HERE/dist/EfantasDesktop/EfantasDesktop" "$@"'),
                (installer.parent / 'setup.sh', 'exec bash "$HERE/' + installer.name + '" "$@"')):
            path.write_text('#!/bin/sh\nset -eu\nHERE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"\n' + command + '\n', encoding='utf-8')
            path.chmod(0o755)
        return
    icon = bundle / 'dist/EfantasDesktop/_internal/desktop-ui/assets/app-icon.png'
    setup = 'p5.packaging.installer.desktop.d3b40f3b747c62'
    for path, name, names, exe, terminal in (
            (bundle/'Efantas Desktop.desktop', 'Efantas Desktop', None, bundle/'dist/EfantasDesktop/EfantasDesktop', False),
            (installer.parent/'Efantas Setup.desktop', _installer_locale.text(setup, 'en'), {'ko': _installer_locale.text(setup, 'ko')}, installer, True)):
        path.write_text(desktop_entry(name, exe, icon, terminal=terminal, names=names), encoding='utf-8')
        path.chmod(0o755)


def create_public_archive(repo, bundle, archive, version, commit):
    """Require app/server notices and a strict snapshot; neutralize owner metadata."""
    expected = json.loads((Path(bundle) / 'public-source-manifest.json').read_text(encoding='utf-8'))
    require_notice_environments(expected.get('package_audit'), server=True)
    package = f'efantas-{version}-linux-x86_64'
    with tempfile.TemporaryDirectory(prefix='efantas-public-installer-') as staging:
        source = Path(staging) / 'source'
        manifest = export_snapshot(repo, source, commit, notice_app_env=sys.prefix)
        require_notice_environments(manifest.get('package_audit'), server=True)
        if manifest != expected:
            raise ValueError('Installer public snapshot does not match the desktop build snapshot')
        verify_bundled_notices(source, Path(bundle) / 'dist/EfantasDesktop')
        (source / 'RELEASE_COMMIT').write_text(commit + '\n', encoding='utf-8')

        def neutral_owner(member):
            member.uid = member.gid = 0
            member.uname = member.gname = ''
            return member

        with tarfile.open(archive, 'w:gz') as target:
            target.add(source, arcname=package + '/Project_Efantas', filter=neutral_owner)
            target.add(Path(bundle) / 'dist/EfantasDesktop', arcname=package + '/app/EfantasDesktop', filter=neutral_owner)
            target.add(Path(bundle) / 'build-info.json', arcname=package + '/app/build-info.json', filter=neutral_owner)
            review = Path(bundle) / 'native-license-review.json'
            if review.is_file():
                target.add(review, arcname=package + '/app/native-license-review.json', filter=neutral_owner)
            # The final pass replaces this generic document with release instructions.
            info = tarfile.TarInfo(package + '/README_INSTALL.md')
            info.size = 0
            target.addfile(info, io.BytesIO())


def audit_release_archive(archive, package):
    """Reject private paths before the payload becomes an installable release."""
    template = package + '/Project_Efantas/.env.example'
    with tarfile.open(archive) as source:
        for member in source:
            templates = (template,) if member.isfile() else ()
            name = member.name.replace('\\', '/')
            if (private_environment_path(member.name, allowed_templates=templates)
                    or '/registry/deployments/' in name and name.endswith('.json')):
                raise ValueError('Release contains credentials or device-specific deployments.')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--bundle', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--public', action='store_true', help='Use the strict public source export (default)')
    mode.add_argument('--internal', action='store_true', help='Package full development source for local use only')
    args = ap.parse_args()
    info = json.loads((args.bundle / 'build-info.json').read_text())
    if info.get('source_dirty') or info.get('platform') != 'linux' or info.get('architecture') != 'x86_64':
        ap.error('Installer needs a clean Linux x86_64 desktop build.')
    distribution = 'internal' if args.internal else 'public'
    if info.get('distribution') != distribution:
        ap.error('Installer distribution must match its desktop build; public is the default.')
    if not args.internal:
        try:
            require_notice_environments(info.get('package_audit'), server=True)
        except ValueError as error:
            ap.error(str(error))
        review = json.loads((args.bundle / 'frozen-code-review.json').read_text(encoding='utf-8'))
        if review.get('passed') is not True:
            ap.error('Public installer needs a passed frozen-code review.')
        from audit_frozen import inspect_bundle
        current_review = inspect_bundle(args.bundle / 'dist/EfantasDesktop',
                                        forbidden_bytes=(str(Path.home()).encode(),))
        if not current_review['passed']:
            ap.error('Public app files changed or contain private build paths.')
        from native_notices import inspect_notice_bundle
        native_review = inspect_notice_bundle(args.bundle / 'dist/EfantasDesktop')
        if not native_review['integrity_passed']:
            ap.error('Public installer native file or notice bytes differ from the build inventory.')
        recorded_native = json.loads((args.bundle / 'native-license-review.json').read_text(encoding='utf-8'))
        if recorded_native != native_review:
            ap.error('Native dependency review is stale; rebuild before packaging.')
    version = info['version']
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){2}', version): ap.error('Invalid version.')
    try:
        origin = source_identity(ROOT)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        ap.error(str(error))
    head = origin['source_commit']
    if head != info['source_commit']: ap.error('Backend snapshot and desktop build must share a commit.')
    if origin['source_dirty']: ap.error('Commit before packaging.')
    args.output.mkdir(parents=True, exist_ok=True)
    dest = args.output / f'EfantasDesktop-{version}-linux-x86_64.run'
    archive = args.output / f'efantas-{version}-linux-x86_64.tar.gz'
    if dest.exists() or archive.exists(): ap.error('Choose a new output directory; existing releases are preserved.')
    if args.internal:
        subprocess.run(['bash', str(ROOT / 'deploy/make_release.sh'), '--app', str(args.bundle.resolve()), '--version', version,
                        '--out', str(args.output.resolve())], cwd=ROOT, check=True)
    else:
        create_public_archive(ROOT, args.bundle.resolve(), archive, version, head)
    audit_release_archive(archive, f'efantas-{version}-linux-x86_64')
    # Conservative host baseline; older Ubuntu needs its own tested build.
    glibc = platform.libc_ver()[1]
    if not re.fullmatch(r'\d+\.\d+', glibc): raise ValueError('Cannot determine glibc baseline.')
    # The backend's Ubuntu 22.04 prerequisite is not the frozen app's ABI floor.
    # Correct only the generated distribution document, never the backend source.
    rewritten = archive.with_suffix('.staging')
    with tarfile.open(archive) as source, tarfile.open(rewritten, 'w:gz') as target:
        for member in source.getmembers():
            if member.name == f'efantas-{version}-linux-x86_64/install.sh': continue
            stream = source.extractfile(member) if member.isfile() else None
            if member.name.endswith('/README_INSTALL.md'):
                content = install_readme(version, glibc).encode()
                member.size = len(content); stream = io.BytesIO(content)
            target.addfile(member, stream)
            if stream: stream.close()
        package = f'efantas-{version}-linux-x86_64'
        wrapper = b'#!/bin/bash\nset -euo pipefail\nHERE="$(cd "$(dirname "$0")" && pwd)"\nexec python3 "$HERE/install_manager.py" --root "$HERE" "$@"\n'
        extras = {'install_manager.py': Path(__file__).with_name('install_manager.py').read_bytes(),
                  'installer_locale.py': Path(__file__).with_name('installer_locale.py').read_bytes(),
                  'installer-locales.json': _installer_locale.bundle_bytes(),
                  'manage.sh': wrapper, 'uninstall.sh': wrapper,
                  'install.sh': install_wrapper().encode()}
        for name, content in extras.items():
            member = tarfile.TarInfo(package+'/'+name); member.size = len(content); member.mode = 0o755
            target.addfile(member, io.BytesIO(content))
    rewritten.replace(archive)
    (args.output / f'efantas-{version}-linux-x86_64.sha256').write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name + '\n')
    payload = archive.read_bytes()
    header = HEADER.replace('@VERSION@', version).replace('@SHA@', hashlib.sha256(payload).hexdigest()).replace('@GLIBC@', glibc)
    with dest.open('wb') as f:
        f.write(header.encode()); f.write(payload)
    dest.chmod(0o755)
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    dest.with_suffix('.run.sha256').write_text(digest + '  ' + dest.name + '\n')
    launchers(args.bundle, dest, public=not args.internal)
    print(json.dumps({'installer': str(dest), 'sha256': digest, 'glibc_min': glibc, 'source': head}))


if __name__ == '__main__': main()
