"""Read-only, offline inspection of the shared v0 task documents.

Only the bundled JSON Schemas are evaluated. A block's params_schema is data,
not a schema to execute. Passing this check does not verify graph semantics,
hashes, provenance, model quality, readiness, or an actual execution.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import time

from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_from
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_from(__name__ + "_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


MAX_BYTES = 256 * 1024
MAX_DEPTH = 32
MAX_NODES = 12000
MAX_ERRORS = 20
MAX_VALIDATION_SECONDS = 0.25
# A real 180-observation video RunRecord needs more than 15,000 keyword visits.
# Keep the independent wall-clock, byte, node and depth limits unchanged.
MAX_VALIDATION_STEPS = 75000
KINDS = ('task', 'plan', 'run', 'block', 'data', 'evidence')
URN_PREFIX = 'urn:efantas:contracts:v0:'


class DocumentError(Exception):
    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details or []

    def response(self):
        return {'ok': False, 'error': {
            'code': self.code, 'message': self.message, 'details': self.details}}


def contract_directory():
    """The freezer and source checkout use the same unmodified contract files."""
    if getattr(sys, 'frozen', False):
        return Path(getattr(sys, '_MEIPASS', Path(sys.executable).parent)) / 'contract-v0'
    return Path(__file__).resolve().parents[2] / 'contracts/v0'


def _json_document(raw):
    if not isinstance(raw, str):
        raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.c704f8556a', fallback='Enter JSON text.'))
    try:
        if len(raw) > MAX_BYTES or len(raw.encode('utf-8')) > MAX_BYTES:
            raise DocumentError('too_large', _locale.text('native.p2.analysis.task_documents.2bbdcfa1c0', fallback='Provide a document no larger than 256 KiB.'))
    except UnicodeEncodeError:
        raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.20b438bda4', fallback='Enter valid UTF-8 text.')) from None
    # Bound nesting before the JSON decoder or validator recurses. Delimiters
    # inside strings (including escaped quotes) are not nesting.
    depth, in_string, escaped = 0, False, False
    for char in raw:
        if in_string:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in '[{':
            depth += 1
            if depth > MAX_DEPTH:
                raise DocumentError('too_complex', _locale.text('native.p2.analysis.task_documents.8883d8964e', fallback='There are too many nesting levels. Reduce them to 32 or fewer.'))
        elif char in ']}':
            depth -= 1

    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.d1041a7ca8', fallback='Duplicate keys were found.'))
            value[key] = item
        return value

    def constant(_):
        raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.538c1fc1ad', fallback='NaN and Infinity are not valid JSON values.'))

    try:
        document = json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)
    except json.JSONDecodeError as error:
        raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.e7de0bbd51', fallback='Check the JSON syntax.'), [{
            'path': _locale.text('native.p2.analysis.task_documents.json_location', {'line': error.lineno, 'column': error.colno}, fallback='Line {line}, column {column}'),
            'message': error.msg[:240],
        }]) from None
    except (ValueError, RecursionError):
        raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.ae9d20978a', fallback='Check the JSON syntax and numeric ranges.')) from None
    stack, count = [document], 0
    while stack:
        item = stack.pop()
        count += 1
        if count > MAX_NODES:
            raise DocumentError('too_complex', _locale.text('native.p2.analysis.task_documents.f425a28ec3', fallback='The document contains too many items. Include only the necessary parts.'))
        if isinstance(item, dict):
            count += len(item)
            for key in item:
                try:
                    key.encode('utf-8')
                except UnicodeEncodeError:
                    raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.732b412ab6', fallback='Enter valid Unicode text.')) from None
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, str):
            try:
                item.encode('utf-8')
            except UnicodeEncodeError:
                raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.732b412ab6', fallback='Enter valid Unicode text.')) from None
        elif isinstance(item, float) and not math.isfinite(item):
            raise DocumentError('invalid_json', _locale.text('native.p2.analysis.task_documents.6a00707d46', fallback='Only finite numbers are allowed.'))
    return document


def _load_validation_dependencies():
    # Lazy imports: a missing optional dependency must not prevent app startup.
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource
    from referencing.exceptions import NoSuchResource
    from referencing.jsonschema import DRAFT202012
    from rfc3339_validator import validate_rfc3339
    from rfc3986_validator import validate_rfc3986

    def format_checker():
        # jsonschema's defaults silently skip formats when optional packages
        # are absent. These two are explicit dependencies used by v0 schemas.
        checker = FormatChecker(formats=())
        checker.checks('date-time')(lambda value: not isinstance(value, str) or bool(validate_rfc3339(value.upper())))
        checker.checks('uri')(lambda value: not isinstance(value, str) or bool(validate_rfc3986(value, rule='URI')))
        return checker

    return Draft202012Validator, format_checker, Registry, Resource, NoSuchResource, DRAFT202012


def _error_path(path):
    result = '$'
    for part in path:
        result += f'[{part}]' if isinstance(part, int) else '[' + json.dumps(str(part), ensure_ascii=False) + ']'
    return result[:320]


def _bounded_validator(base, registry):
    """Keep recursive oneOf failures from blocking the native UI thread.

    A shared budget follows every evolved validator through the offline
    registry. No worker, background thread, or unfinished validation remains.
    """
    from jsonschema.validators import extend
    deadline = time.monotonic() + MAX_VALIDATION_SECONDS
    remaining = MAX_VALIDATION_STEPS

    def guarded(keyword, validate):
        def check(validator, value, instance, schema):
            nonlocal remaining
            remaining -= 1
            if remaining < 0 or time.monotonic() > deadline:
                raise DocumentError('too_complex', _locale.text('native.p2.analysis.task_documents.f244f6aa5d', fallback='This document requires too many checks. Reduce the conditions or include only the necessary parts.'))
            # uniqueItems falls back to pairwise comparison for complex values;
            # contain that single keyword too, before it starts an O(n²) scan.
            if (keyword == 'uniqueItems' and value and isinstance(instance, list) and len(instance) > 256
                    and any(isinstance(item, (dict, list)) for item in instance)):
                raise DocumentError('too_complex', _locale.text('native.p2.analysis.task_documents.0eb429ae1d', fallback='Too many compound items require duplicate checking. Include only the necessary parts.'))
            yield from validate(validator, value, instance, schema)
        return check

    bounded = extend(type(base), {name: guarded(name, validate) for name, validate in base.VALIDATORS.items()})
    return bounded(base.schema, registry=registry, format_checker=base.format_checker)


class TaskDocumentReader:
    """Pure reader also used by the Qt bridge; never starts or writes a run."""
    def __init__(self, contract_root=None):
        self.root = Path(contract_root) if contract_root is not None else contract_directory()
        self._validators = None
        self._registry = None

    def _asset(self, relative):
        path = self.root / relative
        try:
            if not path.resolve().is_relative_to(self.root.resolve()):
                raise OSError('asset outside contract directory')
            with path.open('rb') as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise OSError('oversized contract asset')
            return _json_document(raw.decode('utf-8'))
        except (OSError, UnicodeError, DocumentError):
            raise DocumentError('assets_unavailable',
                                _locale.text('native.p2.analysis.task_documents.3d87f8eb7b', fallback='The common-task documents are missing or damaged. Reinstall the app.')) from None

    def _examples(self):
        manifest = self._asset('examples/index.json')
        if not isinstance(manifest, dict) or manifest.get('synthetic') is not True or manifest.get('not_execution_evidence') is not True:
            raise DocumentError('assets_unavailable', _locale.text('native.p2.analysis.task_documents.60b434f517', fallback="The example's source information could not be verified. Reinstall the app."))
        entries = manifest.get('fixtures')
        if not isinstance(entries, list):
            raise DocumentError('assets_unavailable', _locale.text('native.p2.analysis.task_documents.11e6361ba6', fallback='The example list is damaged. Reinstall the app.'))
        result, seen = [], set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise DocumentError('assets_unavailable', _locale.text('native.p2.analysis.task_documents.451ed5c11c', fallback='The example list is damaged.'))
            name, kind, title = entry.get('path'), entry.get('schema'), entry.get('purpose')
            if (not isinstance(name, str) or '/' in name or '\\' in name or name in ('', '.', '..', 'index.json')
                    or not name.endswith('.json') or name in seen or kind not in KINDS or not isinstance(title, str)):
                raise DocumentError('assets_unavailable', _locale.text('native.p2.analysis.task_documents.451ed5c11c', fallback='The example list is damaged.'))
            seen.add(name)
            key = 'c187.contract.example.' + name[:-5]
            authored = _locale.catalog()['messages'].get(key, {})
            # Translate only the exact bundled title; arbitrary document data
            # and edited examples remain in their original language.
            if authored.get('en') == title:
                title = _locale.text(key, fallback=title)
            result.append({'id': name, 'kind': kind, 'title': title})
        return result

    def _validator(self, kind):
        if self._validators is None:
            try:
                Validator, FormatChecker, Registry, Resource, NoSuchResource, draft = _load_validation_dependencies()
            except ImportError:
                raise DocumentError('dependency_unavailable',
                                    _locale.text('native.p2.analysis.task_documents.43886d3490', fallback='A package needed for document validation is missing. Reinstall the app or install desktop_preview/requirements.txt.')) from None

            def reject_reference(uri):
                raise NoSuchResource(ref=uri)

            schemas = {name: self._asset(name + '.schema.json') for name in ('common', *KINDS)}
            try:
                for name, schema in schemas.items():
                    if not isinstance(schema, dict) or schema.get('$id') != URN_PREFIX + name:
                        raise ValueError('unexpected schema identifier')
                    Validator.check_schema(schema)
                # All seven trusted roots were checked against Draft 2020-12
                # above. Exclude only the dialect annotation in these in-memory
                # views so evolved validators retain the bounded class instead
                # of switching back to the library's unbounded global class.
                # The shared files and every validation constraint stay intact.
                schemas = {name: {key: value for key, value in schema.items() if key != '$schema'}
                           for name, schema in schemas.items()}
                registry = Registry(retrieve=reject_reference).with_resources(
                    (schema['$id'], Resource.from_contents(schema, default_specification=draft))
                    for schema in schemas.values())
                self._validators = {
                    name: Validator(schema, registry=registry, format_checker=FormatChecker())
                    for name, schema in schemas.items() if name in KINDS}
                self._registry = registry
            except Exception:
                raise DocumentError('assets_unavailable',
                                    _locale.text('native.p2.analysis.task_documents.baba6df5d5', fallback='The common-task schemas could not be read. Reinstall the app.')) from None
        return _bounded_validator(self._validators[kind], self._registry)

    def _inspect(self, document, source, expected_kind=None):
        if not isinstance(document, dict):
            raise DocumentError('invalid_document', _locale.text('native.p2.analysis.task_documents.84b6e2f454', fallback='The top-level value must be a JSON object.'))
        version = document.get('spec_version')
        versions = {'efantas.' + name + '/v0': name for name in KINDS}
        if not isinstance(version, str) or version not in versions:
            raise DocumentError('unsupported_version', _locale.text('native.p2.analysis.task_documents.ed6bbc4ca7', fallback='Check spec_version to confirm that this is a supported common-task v0 document.'),
                                [{'path': '$["spec_version"]', 'message': _locale.text('native.p2.analysis.task_documents.0f4cd215b4', fallback='Supports v0 task, plan, run, block, data and evidence formats.')}])
        kind = versions[version]
        if expected_kind is not None and expected_kind != kind:
            raise DocumentError('assets_unavailable', _locale.text('native.p2.analysis.task_documents.0dd9211b91', fallback='The example does not match its format information.'))
        validator = self._validator(kind)
        details = []
        try:
            for error in validator.iter_errors(document):
                details.append({'path': _error_path(error.absolute_path), 'message': error.message[:320]})
                if len(details) >= MAX_ERRORS:
                    break
        except DocumentError:
            raise
        except Exception:
            raise DocumentError('validation_unavailable',
                                _locale.text('native.p2.analysis.task_documents.d221ee4186', fallback='The document could not be checked with the bundled schemas. Check the app installation.')) from None
        if details:
            raise DocumentError('schema_validation_failed', _locale.text('native.p2.analysis.task_documents.d110c168fc', fallback='The document format is invalid. Review the indicated items.'), details)
        return {'ok': True, 'kind': kind, 'document': document, 'source': source,
                'validation': {'schema': version, 'structural_only': True}}

    def examples(self):
        try:
            return {'ok': True, 'examples': self._examples()}
        except DocumentError as error:
            return error.response()

    def openExample(self, example_id):
        try:
            entry = next((entry for entry in self._examples() if entry['id'] == example_id), None)
            if entry is None:
                raise DocumentError('unknown_example', _locale.text('native.p2.analysis.task_documents.8b8ba192bd', fallback='Select an example from the list.'))
            document = self._asset('examples/' + entry['id'])
            return self._inspect(document, {'kind': 'example', 'label': entry['id'], 'synthetic': True}, entry['kind'])
        except DocumentError as error:
            return error.response()

    def inspect(self, raw):
        try:
            return self._inspect(_json_document(raw), {'kind': 'paste', 'label': _locale.text('native.p2.analysis.task_documents.db9eccfc21', fallback='Pasted JSON')})
        except DocumentError as error:
            return error.response()


try:
    from PySide6.QtCore import QObject, Slot
except ImportError:
    # Pure parsing tests do not require the native GUI runtime.
    TaskDocuments = None
else:
    class TaskDocuments(QObject):
        def __init__(self, parent=None, *, contract_root=None):
            super().__init__(parent)
            self.reader = TaskDocumentReader(contract_root)

        @Slot(result=str)
        def examples(self):
            return json.dumps(self.reader.examples(), ensure_ascii=False)

        @Slot(str, result=str)
        def openExample(self, example_id):
            return json.dumps(self.reader.openExample(example_id), ensure_ascii=False)

        @Slot(str, result=str)
        def inspect(self, raw):
            return json.dumps(self.reader.inspect(raw), ensure_ascii=False)
