"""Create the release source from the checked public export, never the full Git tree."""
from __future__ import annotations

import hashlib
from datetime import date
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


FORBIDDEN_PARTS = {'.git', '.env', '__pycache__', 'legacy'}
FORBIDDEN_PREFIXES = (
    PurePosixPath('docs', 'collaboration'),
    PurePosixPath('deploy', 'pc_tools', 'checks'),
    PurePosixPath('deploy', 'pc_tools', 'registry'),
)
FORBIDDEN_FILES = {PurePosixPath('TODO.md'), PurePosixPath('docs', 'PROJECT_HISTORY.md')}


def private_environment_path(relative, *, allowed_templates=()):
    """Match local environment names in any component, including Windows paths.

    Template exceptions are exact public paths supplied by the caller, never a
    blanket exemption for every file named .env.example. Case variants remain
    private because the export allowlist names only the lowercase template.
    """
    name = str(relative)
    if name in {str(path) for path in allowed_templates}:
        return False
    return any(part == '.env' or part.startswith('.env.') or part.endswith('.env')
               for part in (part.casefold() for part in PurePosixPath(name.replace('\\', '/')).parts))


def snapshot_manifest(folder):
    """Hash a plain public tree; reject symlinks and known private source boundaries."""
    folder = Path(folder).resolve()
    files = []
    for path in sorted(folder.rglob('*')):
        relative = PurePosixPath(path.relative_to(folder).as_posix())
        if path.is_symlink():
            raise ValueError('Public snapshot cannot contain symbolic links')
        templates = (PurePosixPath('.env.example'),) if path.is_file() else ()
        if (private_environment_path(relative, allowed_templates=templates)
                or any(part in FORBIDDEN_PARTS for part in relative.parts)
                or relative in FORBIDDEN_FILES
                or any(relative == prefix or prefix in relative.parents for prefix in FORBIDDEN_PREFIXES)):
            raise ValueError('Private source boundary present in public snapshot')
        if path.is_file():
            files.append({'path': str(relative), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    names = {entry['path'] for entry in files}
    required = {'README.md', 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_PACKAGES.json', 'TERMS.md',
                'RESPONSIBLE_USE.md', 'SECURITY.md', 'CONTRIBUTING.md',
                'deploy/install_pc.sh', 'deploy/desktop_preview/launch.py'}
    if not required <= names:
        raise ValueError('Public snapshot is missing required public or runtime files')
    return {'schema': 1, 'files': files}


def _public_source(repo):
    """Load the verifier shipped in this source, without polluting global imports."""
    verifier = repo / 'deploy/pc_tools/public_source.py'
    if verifier.is_symlink() or not verifier.is_file():
        raise ValueError('Public source needs its bundled public_source.py verifier')
    spec = importlib.util.spec_from_file_location('_efantas_public_source', verifier)
    module = importlib.util.module_from_spec(spec)
    # The public tree is an immutable build input. Importing must not add a
    # __pycache__ directory that the privacy boundary would correctly reject.
    exec(compile(verifier.read_bytes(), str(verifier), 'exec'), module.__dict__)
    return module


def _checked_origin(record):
    checked = record.get('checked') or {}
    commit = record.get('source_commit')
    if (not isinstance(checked, dict) or not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit)
            or checked.get('strict') is not True
            or any(type(checked.get(name)) is not int or checked[name] != 0
                   for name in ('blocked', 'review_pending', 'package_errors'))):
        raise ValueError('Public source needs a strict, passed export and an original source commit')
    return commit


def package_audit(repo, checked):
    """Cross-check the exported package inventory, without assuming a server exists.

    A portable app-only build can have no server environment. A server label may
    describe the committed reference inventory, not a server queried by this build.
    These checks do not establish that package licenses have been legally reviewed.
    """
    labels = checked.get('package_environments')
    if (not isinstance(labels, list) or any(not isinstance(label, str)
            or not re.fullmatch(r'[a-z][a-z0-9_-]*', label) for label in labels)
            or len(set(labels)) != len(labels)):
        raise ValueError('Public source package environment audit is invalid')
    path = Path(repo) / 'THIRD_PARTY_PACKAGES.json'
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Public source package inventory is missing or invalid')
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError('Public source package inventory cannot be read') from error
    if (not isinstance(document, dict) or type(document.get('schema')) is not int or document['schema'] != 1
            or not isinstance(document.get('environments'), list)
            or not isinstance(document.get('not_examined'), list)):
        raise ValueError('Public source package inventory has an invalid format')
    environments = document['environments']
    inventory_labels = []
    for environment in environments:
        if (not isinstance(environment, dict) or not isinstance(environment.get('label'), str)
                or not isinstance(environment.get('packages'), list)
                or not isinstance(environment.get('requirement_files'), list)
                or any(not isinstance(name, str) for name in environment['requirement_files'])):
            raise ValueError('Public source package environment inventory is invalid')
        inventory_labels.append(environment['label'])
    if inventory_labels != labels:
        raise ValueError('Public source package inventory does not match the checked environments')
    return {'examined_environments': labels, 'app_environment_examined': 'app' in labels,
            'unexamined_requirements': len(document['not_examined']),
            **_package_provenance(checked, environments)}


def _package_provenance(checked, environments):
    """Keep only verified export provenance, never local environment paths.

    Old public snapshots predate these fields and retain their original shape.
    Reference-backed inventories require the new checked record. The reference
    itself is private: its hash is the strict exporter's attestation of committed
    bytes, bound to the original commit, not a hash recomputed from package rows.
    The surrounding PUBLIC_SOURCE verification still checks every public byte.
    """
    inventory_sources = {}
    for environment in environments:
        source = environment.get('examined', 'installed')
        if source not in ('installed', 'reference') or (source == 'reference' and environment['label'] != 'server'):
            raise ValueError('Public source package provenance is invalid')
        if source == 'installed' and 'measured_at' in environment:
            raise ValueError('Installed package inventory cannot claim a server reference measurement')
        inventory_sources[environment['label']] = source
    has_sources = 'package_sources' in checked
    has_reference = 'server_reference' in checked
    reference = inventory_sources.get('server') == 'reference'
    if not has_sources:
        if reference or has_reference:
            raise ValueError('Reference package inventory needs checked package provenance')
        return {}
    sources = checked['package_sources']
    if (not isinstance(sources, dict) or sources != inventory_sources
            or any(not isinstance(value, str) for value in sources.values())):
        raise ValueError('Public source package provenance does not match the checked inventory')
    result = {'package_sources': dict(sources)}
    if has_reference != reference:
        raise ValueError('Public source server reference does not match the checked inventory')
    if reference:
        record = checked['server_reference']
        if (not isinstance(record, dict) or set(record) != {'measured_at', 'sha256'}
                or not isinstance(record.get('sha256'), str)
                or not re.fullmatch(r'[0-9a-f]{64}', record['sha256'])
                or not isinstance(record.get('measured_at'), str)
                or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', record['measured_at'])):
            raise ValueError('Public source server reference provenance is invalid')
        try:
            date.fromisoformat(record['measured_at'])
        except ValueError as error:
            raise ValueError('Public source server reference measurement date is invalid') from error
        server = next(environment for environment in environments if environment['label'] == 'server')
        if server.get('measured_at') != record['measured_at']:
            raise ValueError('Public source server reference measurement differs from the checked inventory')
        result['server_reference'] = dict(record)
    return result


def notice_environment(app_environment):
    """Pass the actual freezer environment to the owner-exporter, preserving peers.

    An explicit, different app environment must not silently supply another set of
    package notices. No paths from this subprocess environment enter build metadata.
    """
    directory = str(Path(app_environment).resolve())
    if os.pathsep in directory:
        raise ValueError('Build environment path cannot contain the notice-list separator')
    environment = dict(os.environ)
    parts = [part for part in environment.get('EFANTAS_NOTICE_VENVS', '').split(os.pathsep) if part.strip()]
    app_parts = [part for part in parts if part.partition('=')[0].strip() == 'app']
    if len(app_parts) > 1:
        raise ValueError('The app notice environment is specified more than once')
    if app_parts:
        if Path(app_parts[0].partition('=')[2].strip()).expanduser().resolve() != Path(directory):
            raise ValueError('The app notice environment must match the Python used to build the app')
    else:
        parts.append('app=' + directory)
    environment['EFANTAS_NOTICE_VENVS'] = os.pathsep.join(parts)
    return environment


def require_notice_environments(audit, *, server=False):
    """Require examined app/server environments, separately from legal approval.

    An app-only bundle can be built without a server. An integrated installer
    carries the server source and must include its resolved package notices too.
    Callers pass the inventory already checked against the strict source export.
    """
    labels = audit.get('examined_environments') if isinstance(audit, dict) else None
    if (not isinstance(labels, list) or any(not isinstance(label, str) for label in labels)
            or len(labels) != len(set(labels))):
        raise ValueError('Package notice audit is missing or invalid; rebuild the bundle')
    required = ('app', 'server') if server else ('app',)
    missing = [label for label in required if label not in labels]
    if missing:
        raise ValueError('Package notices have no examined ' + ', '.join(missing)
                         + ' environment; rebuild with the actual app build environment. '
                         'For server notices, request a strict source export with the committed server package reference. '
                         'Do not create or select an unrelated server venv in the packaging container.')


def verify_bundled_notices(source, frozen):
    """Check that both human and machine-readable notices reached the frozen app."""
    for name in ('THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_PACKAGES.json'):
        original = Path(source) / name
        bundled = Path(frozen) / '_internal/licenses/Efantas' / name
        if (original.is_symlink() or bundled.is_symlink() or not original.is_file()
                or not bundled.is_file() or original.read_bytes() != bundled.read_bytes()):
            raise ValueError(f'Frozen app is missing the exact exported {name}')


def _verified_record(repo):
    module = _public_source(repo)
    record = module.verify(repo, exact=True)
    if not record.get('ok'):
        raise ValueError('Public source differs from PUBLIC_SOURCE.json; modified builds are not enabled')
    document = module.load(repo)
    entries = document['files']
    if len({entry['path'] for entry in entries}) != len(entries):
        raise ValueError('Public source manifest contains duplicate file paths')
    for entry in entries:
        path = repo / entry['path']
        mode = '755' if os.access(path, os.X_OK) else '644'
        if path.stat().st_size != entry.get('size') or mode != entry.get('mode'):
            raise ValueError('Public source file size or executable mode differs from its manifest')
    _checked_origin(record)
    package_audit(repo, record['checked'])
    return record


def source_identity(repo, *, run=subprocess.run):
    """Separate the original export commit from a recipient's unrelated Git HEAD."""
    repo = Path(repo).resolve()
    if not (repo / 'deploy/pc_tools/public_export.py').is_file():
        if not (repo / 'PUBLIC_SOURCE.json').is_file():
            raise ValueError('Public build needs the export tool or PUBLIC_SOURCE.json')
        record = _verified_record(repo)
        return {'source_commit': _checked_origin(record), 'source_dirty': False,
                'source_kind': 'verified-public-source', 'source_tree_sha256': record['tree_sha256']}
    top = run(['git', 'rev-parse', '--show-toplevel'], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    if Path(top).resolve() != repo:
        raise ValueError('Development source must be the root of its own Git checkout')
    commit = run(['git', 'rev-parse', 'HEAD'], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    dirty = bool(run(['git', 'status', '--porcelain'], cwd=repo, capture_output=True, text=True, check=True).stdout)
    return {'source_commit': commit, 'source_dirty': dirty, 'source_kind': 'development-export'}


def export_snapshot(repo, folder, commit, *, run=subprocess.run, notice_app_env=None):
    """Use the strict exporter or a verified unchanged public source, never Git archive."""
    repo, folder = Path(repo).resolve(), Path(folder).resolve()
    exporter = repo / 'deploy' / 'pc_tools' / 'public_export.py'
    if folder.exists():
        raise ValueError('Public snapshot output already exists')
    if exporter.is_file():
        kwargs = {'cwd': repo, 'check': True}
        if notice_app_env is not None:
            kwargs['env'] = notice_environment(notice_app_env)
        run([sys.executable, str(exporter), 'export', '--strict', '--ref', commit,
             '--out', str(folder)], **kwargs)
    else:
        identity = source_identity(repo, run=run)
        if identity['source_commit'] != commit:
            raise ValueError('Requested build commit differs from the original public source commit')
        _public_source(repo).snapshot(repo, folder)  # allow_modified stays False.
    # Both paths must retain the owner's manifest and exact file integrity.
    record = _verified_record(folder)
    if not record.get('ok') or _checked_origin(record) != commit:
        raise ValueError('Exported public snapshot provenance or integrity is invalid')
    manifest = snapshot_manifest(folder)
    manifest['source_commit'] = commit
    manifest['source_tree_sha256'] = record['tree_sha256']
    manifest['package_audit'] = package_audit(folder, record['checked'])
    manifest['official'] = True
    return manifest


def write_snapshot_manifest(path, manifest):
    Path(path).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
