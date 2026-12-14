"""Read installation receipts, never infer runtime readiness from installation."""
import json
from pathlib import Path
import sys

LABELS = {'local': ('p2.native.shell.installation.analysis_server_on_this_pc_3a30ae', 'Analysis server on this PC'), 'remote': ('p2.native.shell.installation.server_for_connecting_external_devices_a0bf5e', 'Server for connecting external devices'), 'sample': ('p2.native.shell.installation.practice_server_e54d4f', 'Practice server')}


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_installation_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

def read_receipt(path):
    try:
        path = Path(path)
        if path.stat().st_size > 65536: return None
        value = json.loads(path.read_text())
        if not isinstance(value, dict) or value.get('schema') != 1: return None
        if Path(value.get('root', '')).resolve() != path.parent.resolve(): return None
        if not isinstance(value.get('servers'), dict): return None
        return value
    except (OSError, ValueError, TypeError):
        return None


def receipts(home=None, executable=None):
    home = Path(home or Path.home())
    paths = []
    exe = Path(executable or sys.executable).resolve()
    paths.extend(p/'installation.json' for p in list(exe.parents)[:4])
    index = home/'.local/share/Efantas/installations'
    for file in sorted(index.glob('*.json'))[:32]:
        try:
            if file.stat().st_size > 4096: continue
            root = json.loads(file.read_text()).get('root')
            if isinstance(root, str) and Path(root).is_absolute(): paths.append(Path(root)/'installation.json')
        except (OSError, ValueError, AttributeError): pass
    paths.extend(sorted((home/'.local/opt/efantas/releases').glob('*/installation.json'))[-16:])
    result = []
    for path in dict.fromkeys(paths):
        value = read_receipt(path)
        if value and not any(v['root'] == value['root'] for v in result): result.append(value)
    return result


def local_candidates(home=None, executable=None):
    result = []
    for receipt in receipts(home, executable):
        for mode, server in receipt['servers'].items():
            if mode not in LABELS or not isinstance(server, dict): continue
            port = server.get('port')
            if server.get('status') == 'installed' and type(port) is int and 1 <= port <= 65535:
                origin='http://127.0.0.1:'+str(port)
                if not any(r['origin']==origin for r in result):
                    result.append({'origin':origin,'name':_copy(*LABELS[mode])+' · '+str(receipt.get('version',_copy('setup.model.unverified', 'Unverified')))})
    return result


def local_origins(home=None, executable=None):
    return [r['origin'] for r in local_candidates(home,executable)]


def snapshot(home=None, executable=None):
    values = receipts(home, executable)
    items = []
    for value in values:
        servers = [{'kind': mode, 'label': _copy(*LABELS[mode]), 'status': server.get('status','unknown'),
                    'port': server.get('port')} for mode, server in value['servers'].items()
                   if mode in LABELS and isinstance(server, dict)]
        local = any(s['kind'] == 'local' and s['status'] == 'installed' for s in servers)
        app = bool(value.get('app')) and (Path(value['root'])/'app/EfantasDesktop/EfantasDesktop').is_file()
        items.append({'version': str(value.get('version',_copy('setup.model.unverified', 'Unverified'))), 'app': app, 'servers': servers,
                      'label': _copy('p2.native.shell.installation.integrated_installation_device_selection_available_01ef1e', 'Integrated installation · device selection available') if app and value.get('common',{}).get('status')=='installed' else _copy('p2.native.shell.installation.app_pc_analysis_server_integrated_installation_c46f59', 'App + PC analysis server (integrated installation)') if app and local else _copy('p2.native.shell.installation.app_server_a86815', 'App + server') if app and servers else _copy('p2.native.shell.installation.app_only_009d10', 'App only') if app else _copy('p2.native.shell.installation.server_components_9c58ba', 'Server components'),
                      'root': value['root'], 'manager': str(Path(value['root'])/'manage.sh')})
    return {'items': items, 'note': _copy('p2.native.shell.installation.these_are_installation_records_check_the_compatibility_inf_c1ab43', 'These are installation records. Check the compatibility information below for current connections and analysis readiness.'),
            'empty': _copy('p2.native.shell.installation.running_an_older_installation_or_from_a_folder_missing_ins_248044', 'Running an older installation or from a folder. Missing installation records do not prove that only the app is installed.')}
