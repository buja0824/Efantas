"""Explicit desktop inputs shared by build planning and the freezer."""
from pathlib import Path
from html.parser import HTMLParser
import importlib.util
import json

NATIVE_MODULES = ('search_insights', 'lan_discovery', 'sllm_client', 'server_llm', 'setup_flow', 'installation', 'connection_discovery', 'assistant_setup', 'screen_capture', 'model_discovery', 'input_transfer', 'lifecycle', 'graph_plan', 'compatibility', 'connection_guide', 'source_picker', 'server_tools', 'connection_profiles', 'connection_transport', 'connection_help', 'connection_api', 'ui_diagnostics', 'prompt_flow', 'prompt_plan', 'startup', 'read_api', 'monitor_api', 'assistant_protocol', 'assistant_mcp', 'assistant_api', 'sample_control', 'feedback_api', 'promotion_control', 'registration_api', 'chain_control', 'model_deploy', 'config_restore', 'search_restart', 'search_request', 'search_stop', 'connection_dialog', 'settings', 'server_info', 'command_result')
NATIVE_MODULES += ('task_documents',)
NATIVE_MODULES += ('photo_tasks', 'task_extensions')
NATIVE_MODULES += ('local_llm_client', 'assistant_credentials', 'llm_compatibility')
NATIVE_MODULES += ('first_setup', 'screen_region')
NATIVE_MODULES += ('inline_dialogs', 'app_capture', 'llm_connection')
NATIVE_MODULES += ('app_locale', 'confirmation', 'assistant_local')
NATIVE_MODULES += ('preview_errors',)
NATIVE_MODULES += ('native_theme', 'window_chrome')
NATIVE_MODULES += ('selection_list', 'connection_resume', 'native_file_icons')

VENDOR_NOTICE_FILES = ('vendor/dockview/LICENSE.txt', 'vendor/dockview/NOTICE.json')
LOCALE_SCRIPTS = ('locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js')


def locale_inputs(root):
    """Require complete offline language data and its ordered browser bootstrap."""
    ui = Path(root).resolve() / 'deploy/ops_web/static/desktop'
    result = []
    for relative in (*LOCALE_SCRIPTS, 'index.html'):
        path = ui / relative
        if not path.resolve().is_relative_to(ui):
            raise ValueError(f'Locale asset escapes desktop directory: {relative}')
        if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(ui)):
            raise ValueError(f'Locale asset cannot use symbolic links: {relative}')
        if not path.is_file():
            raise ValueError(f'Missing locale asset: {relative}')
        if relative != 'index.html':
            result.append((path, str(Path('desktop-ui') / Path(relative).parent)))

    # Reuse the native parser: language data is JSON in a fixed wrapper, never
    # executed by the build planner. The parser itself comes from this package.
    parser_path = Path(__file__).resolve().parents[1] / 'app_locale.py'
    spec = importlib.util.spec_from_file_location('_efantas_packaging_locale', parser_path)
    parser = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(parser)
    parser.load_catalog(ui)

    class Scripts(HTMLParser):
        def __init__(self):
            super().__init__()
            self.sources = []

        def handle_starttag(self, tag, attrs):
            if tag.lower() == 'script':
                attributes = dict(attrs)
                if attributes.get('src') in LOCALE_SCRIPTS:
                    self.sources.append(attributes)

    scripts = Scripts()
    scripts.feed((ui / 'index.html').read_text(encoding='utf-8'))
    if (tuple(row['src'] for row in scripts.sources) != LOCALE_SCRIPTS
            or any('defer' not in row or 'async' in row or 'nomodule' in row
                   or (row.get('type') or '').strip().lower() not in ('', 'text/javascript', 'application/javascript')
                   for row in scripts.sources)):
        raise ValueError('Locale scripts must load once, deferred, in English/Korean/catalog/locale order')
    return result


def vendor_notice_inputs(root):
    """Bundle exact vendor notices without allowing arbitrary UI JSON or text."""
    root = Path(root).resolve()
    ui = root / 'deploy/ops_web/static/desktop'
    result = []
    for relative in VENDOR_NOTICE_FILES:
        path = ui / relative
        if not path.resolve().is_relative_to(ui):
            raise ValueError(f'Vendor notice escapes desktop directory: {relative}')
        current = root
        for part in path.relative_to(root).parts:
            current /= part
            if current.is_symlink():
                raise ValueError(f'Vendor notice cannot use symbolic links: {relative}')
        if not path.is_file():
            raise ValueError(f'Missing vendor notice: {relative}')
        result.append((path, str(Path('desktop-ui') / Path(relative).parent)))
    return result


def contract_inputs(root):
    """Package exact shared schemas and the explicitly indexed synthetic examples."""
    folder = Path(root) / 'contracts/v0'
    if not folder.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError('Contract asset escapes checkout directory')
    names = [name + '.schema.json' for name in ('common', 'task', 'plan', 'run', 'block', 'data', 'evidence')]
    index = folder / 'examples/index.json'
    if not index.resolve().is_relative_to(folder.resolve()):
        raise ValueError('Contract asset escapes contract directory: index.json')
    manifest = json.loads(index.read_text(encoding='utf-8'))
    if manifest.get('synthetic') is not True or manifest.get('not_execution_evidence') is not True:
        raise ValueError('Contract examples must be marked synthetic')
    names.append('examples/index.json')
    for entry in manifest['fixtures']:
        name = entry['path']
        if not isinstance(name, str) or '/' in name or '\\' in name or not name.endswith('.json') or name == 'index.json':
            raise ValueError('Invalid contract example path')
        names.append('examples/' + name)
    result = []
    for relative in names:
        path = folder / relative
        if not path.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f'Contract asset escapes contract directory: {relative}')
        if not path.is_file():
            raise ValueError(f'Missing contract asset: {relative}')
        result.append((path, str(Path('contract-v0') / Path(relative).parent)))
    return result


def public_terms_inputs(root):
    """Use the same approved public copies in a checkout and an exported tree."""
    root = Path(root).resolve()
    result = []
    for name in ('TERMS.md', 'TERMS.ko.md', 'TERMS.ja.md'):
        for path in (root / name, root / 'docs/public' / name):
            if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
                raise ValueError(f'Terms asset cannot use symbolic links: {name}')
            if path.is_file():
                result.append((path, 'licenses/Efantas'))
                break
    return result


def inputs(root):
    root = Path(root).resolve()
    host = root / 'deploy/desktop_preview'
    ui = root / 'deploy/ops_web/static/desktop'
    result = [(host / (name + '.py'), '.') for name in NATIVE_MODULES]
    # Do not collect the operations server, .env, sessions, weights or private test fixtures.
    for path in sorted(ui.rglob('*')):
        if path.is_file() and path.suffix in ('.html', '.css', '.js', '.svg', '.png', '.ico'):
            if not path.resolve().is_relative_to(ui):
                raise ValueError(f'UI asset escapes desktop directory: {path.name}')
            result.append((path, str(Path('desktop-ui') / path.relative_to(ui).parent)))
    locale_inputs(root)
    result.extend(vendor_notice_inputs(root))
    result.extend(contract_inputs(root))
    # Public measurement records are data only; backend code and credentials stay out.
    registry = root / 'deploy/pc_tools/llm_verified.json'
    if not registry.resolve().is_relative_to(root / 'deploy/pc_tools'):
        raise ValueError('LLM registry escapes measurement directory')
    if not registry.is_file() or registry.stat().st_size > 1024 * 1024:
        raise ValueError('Missing or oversized LLM measurement registry')
    data = json.loads(registry.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('entries'), list):
        raise ValueError('Invalid LLM measurement registry')
    result.append((registry, 'llm-data'))
    result.append((root / 'LICENSE', 'licenses/Efantas'))
    for name in ('NOTICE', 'THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_PACKAGES.json', 'RESPONSIBLE_USE.md'):
        if (root / name).is_file():
            result.append((root / name, 'licenses/Efantas'))
    result.extend(public_terms_inputs(root))
    for path, _ in result:
        if not path.is_file():
            raise ValueError(f'Missing desktop input: {path}')
    return [(str(source), destination) for source, destination in result]
