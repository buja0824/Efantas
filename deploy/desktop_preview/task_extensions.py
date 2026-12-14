"""User operated model and identity controls for the common task API.

Admin tokens, private person metadata and reference JPEGs stay in native dialogs.
The renderer receives anonymous status and model cards only. No request is retried
after an uncertain POST, and redirects are never followed with credentials.
"""
from __future__ import annotations

import json
import copy
import math
import hashlib
import os
from pathlib import Path, PureWindowsPath, PurePosixPath
import re
import shutil
import sys
from urllib.parse import urlencode, urlsplit
from uuid import uuid4


from importlib.util import module_from_spec as _module_from_spec, spec_from_file_location as _spec_from_file_location
from pathlib import Path as _Path
_inline_spec = _spec_from_file_location('efantas_inline_ui', _Path(__file__).with_name('inline_dialogs.py'))
_inline = _module_from_spec(_inline_spec)
_inline_spec.loader.exec_module(_inline)

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, QProcess, QTimer, QUrl, Qt, Signal, Slot, QRectF, QSize
from PySide6.QtGui import QDesktopServices, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QGridLayout, QHBoxLayout,
                              QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
                              QSpinBox, QTextEdit, QVBoxLayout, QWidget)

from importlib.util import module_from_spec, spec_from_file_location
_server_spec = spec_from_file_location('efantas_task_extensions_server_llm', Path(__file__).with_name('server_llm.py'))
_server_llm = module_from_spec(_server_spec)
_server_spec.loader.exec_module(_server_llm)
local_token, ssh_token_args, valid_token = _server_llm.local_token, _server_llm.ssh_token_args, _server_llm.valid_token
_setup_spec = spec_from_file_location('efantas_task_extensions_first_setup', Path(__file__).with_name('first_setup.py'))
_first_setup = module_from_spec(_setup_spec)
_setup_spec.loader.exec_module(_first_setup)
_locale_spec = spec_from_file_location('efantas_task_extensions_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

progress_view = _first_setup.progress_view                            # Read download progress with the same rules as analysis preparation.

API_VERSION = 'efantas.api/v0'
SOURCES = ('hf', 'kaggle', 'roboflow')
ACTIVE = ('queued', 'preparing', 'running', 'cancelling')
MODEL_FIELDS = ('card_id', 'source', 'title', 'hf_id', 'url', 'license', 'commercial_use',
                'runnable', 'installed', 'why_not', 'format', 'weights_mb', 'labels',
                'generic_labels', 'label_map_suggestion', 'label_map_basis', 'revision',
                'classes', 'score_min', 'weights_cached', 'quality', 'installed_at',
                'author', 'type', 'images', 'class_count', 'license_tag', 'obligations',
                'license_note', 'has_hosted_model', 'model_count', 'latest_version',
                'stars', 'downloads', 'updated', 'runtime', 'onnx', 'license_notice',
                'license_notice_after_download', 'export_hint', 'name', 'file', 'sha256',
                'license_ack', 'replaced', 'execution')
IDENTITY_SWITCHES = (('enabled', 'identity'), ('realtime_enabled', 'realtime'),
                     ('collect_enabled', 'collect'), ('collected_realtime_enabled', 'collected_realtime'),
                     ('person_phrases_enabled', 'person_phrases'))
IDENTITY_PREREQUISITES = {'realtime_enabled': ('enabled',), 'collect_enabled': ('enabled',),
                          'collected_realtime_enabled': ('realtime_enabled',)}
FACE_BLUR_CATEGORIES = ('app_others', 'app_target', 'app_general', 'out_identity', 'out_general')
FACE_BLUR_CONSENTS = {key: ('face_unblur_identity_out' if key == 'out_identity' else 'face_unblur')
                      for key in FACE_BLUR_CATEGORIES if key != 'app_target'}
FACE_BLUR_LABELS = {
    'app_others': 'Other faces in identification results', 'app_target': 'Target face in identification results',
    'app_general': 'Faces in other analysis results', 'out_identity': 'Faces in identification images sent externally',
    'out_general': 'Faces in other images sent externally'}


def face_blur_status(value):
    """Validate the advertised policy without inferring permissions for old servers."""
    raw = value.get('face_blur')
    if raw is None:
        return None
    if (not isinstance(raw, dict) or not isinstance(raw.get('categories'), dict)
            or any(type(raw.get(key)) is not bool for key in ('needs_reconsent', 'detector_ready'))):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.26a97c9497', fallback='The face-blurring settings could not be verified.'))
    categories = {}
    for key in FACE_BLUR_CATEGORIES:
        row = raw['categories'].get(key)
        if not isinstance(row, dict) or any(type(row.get(field)) is not bool for field in ('blur', 'stored_blur', 'pending', 'default', 'typed')):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.26a97c9497', fallback='The face-blurring settings could not be verified.'))
        version = row.get('consented_version')
        if (row.get('consent_key') != FACE_BLUR_CONSENTS.get(key)
                or row['typed'] != (key == 'out_identity')
                or row['default'] != (key != 'app_target')
                or version is not None and (not isinstance(version, str) or not 1 <= len(version) <= 120)
                or row['pending'] and (row['stored_blur'] or not row['blur'])
                or not row['pending'] and row['stored_blur'] != row['blur']
                or key == 'app_target' and (row['pending'] or version is not None)):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.26a97c9497', fallback='The face-blurring settings could not be verified.'))
        categories[key] = {field: row[field] for field in ('blur', 'stored_blur', 'pending', 'default', 'typed', 'consent_key', 'consented_version')}
    if raw['needs_reconsent'] != any(row['pending'] for row in categories.values()):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.08d98397f4', fallback='The face-blurring consent status could not be verified.'))
    result = {'categories': categories, 'needs_reconsent': raw['needs_reconsent'], 'detector_ready': raw['detector_ready']}
    for field in ('scope', 'not_covered'):
        if field in raw:
            if not isinstance(raw[field], str) or len(raw[field]) > 20000:
                raise ValueError(_locale.text('native.p2.analysis.task_extensions.2d09b1021d', fallback='The face-blurring guidance could not be verified.'))
            result[field] = raw[field]
    return result


def face_blur_image_signature(value):
    """Image policy depends on effective categories, not translated descriptions."""
    policy = value.get('face_blur') or {}
    categories = policy.get('categories') or {}
    if categories:
        return tuple(categories[key]['blur'] for key in FACE_BLUR_CATEGORIES) + (policy.get('detector_ready'),)
    return ('legacy', value.get('blur_target'), value.get('blur_others'))


def identity_switch_states(value):
    """Keep stored intent distinct from effective permission; never infer stale consent."""
    if 'switches' not in value:
        return {key: {'stored': value.get(key) is True, 'effective': value.get(key) is True,
                      'pending': False, 'consented_version': None, 'blocked_by': []}
                for key, _ in IDENTITY_SWITCHES}
    raw = value['switches']
    if not isinstance(raw, dict):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.3a543a137e', fallback='The identification settings could not be verified.'))
    result = {}
    for key, _ in IDENTITY_SWITCHES:
        row = raw.get(key)
        if not isinstance(row, dict) or any(type(row.get(k)) is not bool for k in ('stored', 'effective', 'pending')):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.3a543a137e', fallback='The identification settings could not be verified.'))
        version, blocked = row.get('consented_version'), row.get('blocked_by')
        if (version is not None and (not isinstance(version, str) or not 1 <= len(version) <= 120)
                or not isinstance(blocked, list) or len(blocked) != len(set(str(x) for x in blocked))
                or any(not isinstance(x, str) or x not in IDENTITY_PREREQUISITES.get(key, ()) for x in blocked)
                or row['pending'] and (not row['stored'] or row['effective'])
                or row['effective'] and (not row['stored'] or blocked)):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.3a543a137e', fallback='The identification settings could not be verified.'))
        result[key] = {k: row[k] for k in ('stored', 'effective', 'pending')}
        result[key].update(consented_version=version, blocked_by=list(blocked))
    return result


def identity_settings_revision(value):
    if 'settings_revision' not in value:
        return None
    revision = value['settings_revision']
    if not isinstance(revision, str) or not 1 <= len(revision) <= 64:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.81e40d4937', fallback='The identification settings revision could not be verified.'))
    return revision


def identity_cleanup(value):
    counts = value.get('cleanup_incomplete')
    if counts is None:
        return None
    allowed = ('persons', 'collected_references', 'reference_files', 'collections')
    if (not isinstance(counts, dict) or any(k not in allowed for k in counts)
            or any(type(v) is not int or v < 0 for v in counts.values())):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.76968d352a', fallback='The cleanup status of remaining data could not be verified.'))
    return dict(counts)


def identity_retention(value):
    """Expose only anonymous known counts; tolerate future server count fields."""
    counts = value.get('retention_incomplete')
    if counts is None:
        return None
    if not isinstance(counts, dict):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.ce57545b42', fallback='The cleanup status of expired data could not be verified.'))
    result = {key: counts[key] for key in ('persons', 'runs', 'collections', 'check_failed') if key in counts}
    if any(type(count) is not int or count < 0 for count in result.values()):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.ce57545b42', fallback='The cleanup status of expired data could not be verified.'))
    return result


def identity_retention_text(value, text):
    counts = identity_retention(value)
    if not counts or not any(counts.values()):
        return ''
    lines = [text('retention_pending', 'Some expired data could not be cleaned up. The server will try again.')]
    names = {'persons': ('retention_persons', _locale.text('native.identity.retention_persons', fallback='Expired people: {count}')),
             'runs': ('retention_runs', _locale.text('native.identity.retention_runs', fallback='Identity run results: {count}')),
             'collections': ('retention_collections', _locale.text('native.identity.retention_collections', fallback='Expired collections: {count}')),
             'check_failed': ('retention_checks', _locale.text('native.identity.retention_checks', fallback='Incomplete cleanup steps: {count}. More data may remain.'))}
    for key, count in counts.items():
        if count:
            name, fallback = names[key]
            lines.append(text(name, fallback, {'count': count}))
    return '\n'.join(lines)


def identity_stopping_text(value, text):
    if not isinstance(value, dict):
        return ''
    stopping = value.get('runs_stopping')
    if not isinstance(stopping, list) or not stopping:
        return ''
    # Only the count is presentation data; run identifiers remain native.
    if any(not isinstance(item, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', item) for item in stopping):
        return ''
    return text('runs_stopping', 'Requested a stop for related runs ({count}). Check their final state in the run view.', {'count': len(set(stopping))})


def mutation_kind(path):
    fixed = {'/api/v1/models/extra': 'model.install', '/api/v1/models/extra/remove': 'model.remove',
             '/api/v1/identity/settings': 'identity.settings', '/api/v1/identity/models': 'identity.models',
             '/api/v1/identity/persons': 'identity.person_add', '/api/v1/identity/collections': 'identity.collection_start'}
    if path in fixed:
        return fixed[path]
    if re.fullmatch(r'/api/v1/identity/persons/[A-Za-z0-9_.:-]+/remove', path):
        return 'identity.person_remove'
    match = re.fullmatch(r'/api/v1/identity/collections/[A-Za-z0-9_.:-]+/(confirm|discard)', path)
    if match:
        return 'identity.collection_' + match[1]
    raise ValueError(_locale.text('native.p2.analysis.task_extensions.06b145ba35', fallback='This change request is not supported.'))


def checked_command(value, expected):
    """Validate binding before interpreting a receipt; keep private details native."""
    if not isinstance(value, dict) or not isinstance(expected, dict) or any(value.get(key) != expected.get(key)
                                         for key in ('command_id', 'kind', 'server_instance_id')):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.7bcca684d2', fallback='The command ID and server in the record do not match.'))
    if value.get('state') not in ('started', 'succeeded', 'failed', 'cancelled', 'interrupted'):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.d6ebb72e6a', fallback='The command record status could not be verified.'))
    if any(key in value and not isinstance(value[key], dict) for key in ('receipt', 'error', 'progress', 'cancel')):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.de134564b6', fallback='The command result format could not be verified.'))
    return value


def private_command_error(value):
    """Native identity recovery needs codes and structured facts, never private prose."""
    code = value.get('code')
    result = {'code': code if isinstance(code, str) and re.fullmatch(r'[a-z][a-z0-9_]{0,79}', code) else 'command_failed'}
    if type(value.get('retryable')) is bool:
        result['retryable'] = value['retryable']
    if isinstance(value.get('details'), dict):
        result['details'] = copy.deepcopy(value['details'])
    return result


IDENTITY_ERROR_TEXT = {
    'admin_token_required': 'The admin token could not be verified.',
    'loopback_only': 'Manage this server from the same PC or through the app’s SSH connection.',
    'consent_required': 'Review the consent details again.',
    'source_note_required': 'Enter the source of the reference photo.',
    'reference_face_ambiguous': 'Choose one face to use as a reference.',
    'source_needs_key': 'The selected source requires your API key on the server.',
    'model_artifact_missing': 'The face model files are missing or do not match. Prepare the face models in identity settings.',
    'policy_collect_disabled': 'Internet photo collection is off. Enable it in settings first.',
    'collection_busy': 'Another collection is in progress. Check the collection list.',
    'limit_exceeded': 'Check the limits for collection requests and selected items.',
    'selection_required': 'Choose photos and faces you have reviewed yourself.',
    'collection_not_ready': 'Wait for candidate collection to finish before reviewing.',
    'collection_not_found': 'The collection was deleted or expired. Refresh the list.',
    'policy_identity_realtime_disabled': 'Real-time camera/screen identification is off. Enable it in identification settings first.',
    'policy_identity_collected_realtime_disabled': 'Real-time identification with collected references is off. Give the separate consent or add a reference yourself.',
    'settings_conflict': 'The settings changed elsewhere. Check the latest state.',
    'cleanup_incomplete': 'Some data could not be removed. Check the cleanup status.',
    'person_remove_failed': 'The reference person could not be removed from the list. Check the latest state.',
    'command_conflict': 'This command ID was used for a different request. Check the processing record for the current request.',
    'policy_identity_disabled': 'Person identification is off.',
    'request_rejected': 'The request could not be completed. Check the input and server status.',
}

def identity_error_text(error, *, locale=None):
    code = error.get('code')
    key = code if code in IDENTITY_ERROR_TEXT else 'request_rejected'
    return _locale.text('native.identity.error.' + key, locale=locale, fallback=IDENTITY_ERROR_TEXT[key])


def audit_copy(data, *, allow_private=False):
    """Public responses remain redacted even if a server accidentally includes a query."""
    private = allow_private and data.get('view') == 'private'
    rows = []
    for raw in (data.get('audit') or [])[:100]:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        if not private:
            if row.pop('query', None) is not None:
                row['query_recorded'] = True
            row.pop('sources', None)
        if row.get('query_recorded'):
            row['query'] = _locale.text('native.p2.analysis.task_extensions.cbf1576ece', fallback='View the search query in the administrator panel')
        rows.append(row)
    return private, rows


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', value):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.456ae9c8da', fallback='Check the item ID again.'))
    return value


def search_body(raw):
    value = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(value, dict) or set(value) - {'concept', 'source', 'limit'}:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.d66f0f4f26', fallback='Check the search conditions.'))
    concept = re.sub(r'\s+', ' ', value.get('concept', '').strip())
    if not re.fullmatch(r'[a-z][a-z -]{0,40}', concept):
        raise ValueError(_locale.text('te.native.model.invalid_search', fallback='Enter an English target name to search for, such as pothole.'))
    source = value.get('source', 'hf')
    if source not in SOURCES:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.ed052c1c80', fallback='Choose the search provider again.'))
    concept = concept[:-1] if len(concept) > 3 and concept.endswith('s') and not concept.endswith('ss') else concept
    return {'concept': concept, 'source': source, 'limit': 12}


def model_concept(value):
    """Match the server's model-library normalization before binding its result."""
    if not isinstance(value, str):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.effab7e4bc', fallback='Enter the target name in English.'))
    concept = re.sub(r'\s+', ' ', value.strip().lower())
    concept = concept[:-1] if len(concept) > 3 and concept.endswith('s') and not concept.endswith('ss') else concept
    if not re.fullmatch(r'[a-z][a-z -]{0,40}', concept):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.effab7e4bc', fallback='Enter the target name in English.'))
    return concept


def model_card(value):
    if not isinstance(value, dict) or not isinstance(value.get('card_id'), str) or len(value['card_id']) > 240:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.754042b30e', fallback='The model candidate format is invalid.'))
    result = {k: value[k] for k in MODEL_FIELDS if k in value}
    for field in ('onnx', 'license_notice', 'export_hint', 'license_ack', 'replaced'):
        if field in result and result[field] is not None and not isinstance(result[field], dict):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.379100c873', fallback="The model's additional information format could not be verified."))
    if 'execution' in result:
        execution = result['execution']
        if (not isinstance(execution, dict) or execution.get('basis') not in ('expected', 'unavailable')
                or execution.get('device') not in ('cpu', 'cuda', None)
                or execution.get('provider') not in ('CPUExecutionProvider', 'CUDAExecutionProvider', None)
                or execution['basis'] == 'unavailable' and (execution.get('device') is not None or execution.get('provider') is not None)
                or execution['basis'] == 'expected' and (execution.get('device'), execution.get('provider')) not in
                   (('cpu', 'CPUExecutionProvider'), ('cuda', 'CUDAExecutionProvider'))):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.656bc0cb36', fallback="The model's expected execution device could not be verified."))
        result['execution'] = {key: execution.get(key) for key in ('device', 'provider', 'basis')}
    hint = result.get('export_hint') or {}
    if any(k in hint and not isinstance(hint[k], str) for k in ('what', 'caution', 'example')):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.a434711862', fallback='The model export guidance format could not be verified.'))
    gone = (result.get('replaced') or {}).get('classes_removed')
    if gone is not None and (not isinstance(gone, list) or any(not isinstance(v, str) for v in gone)):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.37a5540cd0', fallback='The updated class list could not be verified.'))
    result['title'] = str(value.get('title') or value.get('name') or value.get('hf_id') or value['card_id'])[:200]
    result['source'] = value.get('source', 'hf')
    url = result.get('url')
    if not isinstance(url, str) or urlsplit(url).scheme != 'https' or urlsplit(url).username or urlsplit(url).password:
        result.pop('url', None)
    use = value.get('commercial_use') or (value.get('license_entry') or {}).get('commercial_use')
    result['commercial_use'] = use if use in ('allowed', 'conditional', 'noncommercial', 'unknown') else 'unknown'
    return result


def anonymous_status(value):
    if not isinstance(value, dict):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.11b57b626f', fallback='The identification status could not be verified.'))
    result = {k: value.get(k) for k in ('enabled', 'realtime_enabled', 'collect_enabled', 'collected_realtime_enabled', 'person_phrases_enabled', 'person_phrases_needs_reconsent', 'needs_reconsent', 'terms_version',
                                      'retention_days', 'blur_target', 'blur_others', 'audit')}
    models = value.get('models') or {}
    result['models_ready'] = models.get('ready') is True
    if 'switches' in value:
        result['switches'] = identity_switch_states(value)
    if 'settings_revision' in value:
        result['settings_revision'] = identity_settings_revision(value)
    if 'cleanup_incomplete' in value:
        result['cleanup_incomplete'] = identity_cleanup(value)
    if 'retention_incomplete' in value:
        result['retention_incomplete'] = identity_retention(value)
    if 'face_blur' in value:
        result['face_blur'] = face_blur_status(value)
    result['persons'] = [{'person_id': identifier(p['person_id']), 'expires_at': p.get('expires_at'),
                          'reference_count': len(p.get('references') or [])}
                         for p in value.get('persons', [])[:50] if isinstance(p, dict)]
    return result


def server_terms(value):
    """Validate server-provided copy without normalizing or rewriting a word."""
    if not isinstance(value, dict) or not isinstance(value.get('terms_version'), str) or not 1 <= len(value['terms_version']) <= 120:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.c2d1484a57', fallback='The consent text could not be verified.'))
    consents = value.get('consents')
    if not isinstance(consents, dict):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.c2d1484a57', fallback='The consent text could not be verified.'))
    result = {'terms_version': value['terms_version'], 'consents': {}}
    for key in ('identity', 'collect', 'realtime', 'collected_realtime', 'person_phrases', 'face_unblur', 'face_unblur_identity_out'):
        item = consents.get(key)
        # Older servers expose three consents. Their existing controls remain
        # usable, while the new switch cannot enable without its own copy.
        if key in ('collected_realtime', 'person_phrases', 'face_unblur', 'face_unblur_identity_out') and item is None:
            continue
        if not isinstance(item, dict) or item.get('consent_key') != key:
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.c2d1484a57', fallback='The consent text could not be verified.'))
        for field in ('title', 'intro', 'checkbox'):
            if not isinstance(item.get(field), str) or not 1 <= len(item[field]) <= 20000:
                raise ValueError(_locale.text('native.p2.analysis.task_extensions.c2d1484a57', fallback='The consent text could not be verified.'))
        for field in ('points', 'responsibility'):
            rows = item.get(field)
            if not isinstance(rows, list) or not 1 <= len(rows) <= 30 or any(not isinstance(row, str) or not 1 <= len(row) <= 20000 for row in rows):
                raise ValueError(_locale.text('native.p2.analysis.task_extensions.c2d1484a57', fallback='The consent text could not be verified.'))
        typed = item.get('typed')
        if typed is not None and (not isinstance(typed, str) or not 1 <= len(typed) <= 120):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.c2d1484a57', fallback='The consent text could not be verified.'))
        if key in ('collected_realtime', 'face_unblur_identity_out') and not typed:
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.b281364bf1', fallback='The confirmation phrase for real-time use of collected references could not be verified.'))
        result['consents'][key] = {field: item[field] for field in ('consent_key', 'appendix', 'title', 'intro', 'points', 'responsibility', 'checkbox', 'typed') if field in item}
    for field in ('document', 'legal_review'):
        if isinstance(value.get(field), str):
            result[field] = value[field]
    if 'typed_confirms' in value:
        confirms = value['typed_confirms']
        if (not isinstance(confirms, dict) or not {'ko', 'en'} <= confirms.keys()
                or any(not isinstance(confirms[k], str) or not 1 <= len(confirms[k]) <= 120 for k in ('ko', 'en'))):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.ecc07a6214', fallback='The consent confirmation phrase could not be verified.'))
        result['typed_confirms'] = {key: confirms[key] for key in ('ko', 'en')}
    if len(json.dumps(result, ensure_ascii=False)) > 100000:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.7a640b8e65', fallback='The consent text is too large.'))
    return result


def _terms_document_lines(content):
    """Strip known document decoration; preserve complete sentences and order."""
    result = []
    for line in content.splitlines():
        line = line.strip()
        line = re.sub(_locale.legacy_text('c187.native.task_extensions.62fa713d1a3c'), '', line)
        line = re.sub(r'^(?:- |☐ )', '', line)
        if line.startswith('**') and line.endswith('**') and len(line) >= 4:
            line = line[2:-2]
        result.append(line)
    return result


def _terms_consent_groups(content):
    groups, current = [], None
    for raw in content.splitlines():
        heading = re.match(r'^###\s+(A-[1-7])\.', raw)
        if heading:
            appendix = heading[1]
            if appendix == 'A-1' or not groups:
                groups.append([])
            current = []
            groups[-1].append((appendix, current))
            continue
        if re.match(r'^#{1,3}\s|^---\s*$|^</details>\s*$', raw):
            current = None
        if current is None or not raw.strip():
            continue
        if raw.strip() in (_locale.legacy_text('c187.native.task_extensions.e5c4285055c1'), '**Responsibility notice**'):
            current.append(('responsibility',))
            continue
        if (raw.startswith('`consent_key:') or re.match(r'^\[[^\]]+\]\s+\[[^\]]+\]\s*$', raw)
                or raw.startswith(_locale.legacy_text('c187.native.task_extensions.1644e5ed6d3b')) or raw.startswith('To confirm, type the confirmation phrase shown,')):
            continue
        current.extend(_terms_document_lines(raw))
    return groups


def bundled_terms(terms, language, *, root=None):
    """Read a known public copy only if its version and consent wording match.

    The server's document path is descriptive, never a local path or fetch URL.
    Missing/mismatched bundled text does not replace the server's consent copy.
    """
    terms = server_terms(terms)
    version = terms['terms_version']
    if not re.fullmatch(r'v\d+\.\d+(?:\.\d+)?', version):
        return None
    base = Path(root) if root is not None else Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[2]))
    base = base.resolve()
    name = 'TERMS.ko.md' if language == 'ko' else 'TERMS.md'
    expected = []
    for index, key in enumerate(('identity', 'collect', 'realtime', 'collected_realtime', 'person_phrases', 'face_unblur', 'face_unblur_identity_out'), 1):
        item = terms['consents'].get(key)
        if item is None: continue
        appendix = 'A-' + str(index)
        if item.get('appendix', appendix) != appendix: return None
        expected.append((appendix, [item['title'], item['intro'], *item['points'], ('responsibility',), *item['responsibility'], item['checkbox']]))
    marker = '<!-- efantas-terms-version: ' + version + ' -->'
    for folder in ('licenses/Efantas', 'docs/public', '.'):
        path = base / folder / name
        try:
            if any(parent.is_symlink() for parent in (path, *path.parents) if parent.is_relative_to(base)):
                continue
            if not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
                continue
            content = path.read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            continue
        if (content.count('<!-- efantas-terms-version:') == 1 and content.count(marker) == 1
                and expected in _terms_consent_groups(content)):
            return content
    return None


def collection_start_body(query, providers, urls, info, person_id=None):
    """Only explicit native selections become an external-search request."""
    query = query.strip()
    if not 2 <= len(query) <= 80 or any(ord(c) < 32 or ord(c) == 127 for c in query):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.9464056d78', fallback="Enter the person's name or search query using 2 to 80 characters."))
    if info.get('enabled') is not True or info.get('identity_enabled') is not True:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.2d602afa63', fallback='Enable internet collection in identification settings first.'))
    ready = {p.get('provider') for p in info.get('providers', []) if p.get('ready') is True}
    selected = list(dict.fromkeys(providers))
    if not selected or any(p not in ready for p in selected):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.b318c2c7cf', fallback='Select an available search provider yourself.'))
    limits = info.get('limits') or {}
    if limits.get('collections_last_24h', 0) >= limits.get('daily_collections', 0):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.a5a0f50d04', fallback="Today's collection limit has been reached."))
    urls = [u.strip() for u in urls if u.strip()]
    if len(urls) > min(20, limits.get('max_urls') or 20):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.d4c40bd8b7', fallback='Check the number of image URLs.'))
    for url in urls:
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or len(url) > 4096:
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.6a445f6612', fallback='Enter an http or https URL for the image.'))
    if 'urls' in selected and not urls:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.1c88dbd26f', fallback='Enter image URLs when using supplied URLs.'))
    if urls and 'urls' not in selected:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.7952045e6a', fallback='Select supplied URLs to submit image URLs.'))
    body = {'query': query, 'providers': selected}
    if urls:
        body['urls'] = urls
    if person_id:
        body['person_id'] = identifier(person_id)
    return body


def collection_selection(candidates, selected):
    if not selected or len(selected) > 10:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.278fa7186b', fallback='Choose 1 to 10 photos and faces you have reviewed yourself.'))
    by = {identifier(c['candidate_id']): c for c in candidates}
    result = []
    for cid, face_index in selected.items():
        candidate = by.get(cid)
        if type(face_index) is not int or not candidate or not any(f.get('face_index') == face_index and f.get('usable') is True for f in candidate.get('faces') or []):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.2f615704af', fallback='Select the reference face in each photo yourself.'))
        result.append({'candidate_id': cid, 'face_index': face_index})
    return result


def valid_notice(value):
    return bool(isinstance(value, dict) and isinstance(value.get('text'), str)
                and 1 <= len(value['text']) <= 100000
                and isinstance(value.get('consent_key'), str)
                and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,127}', value['consent_key'])
                and value['consent_key'] not in ('download', 'register'))


def model_ack_forms(capabilities):
    library = capabilities.get('model_library') if isinstance(capabilities, dict) else None
    notice = library.get('license_notice') if isinstance(library, dict) else None
    ack = notice.get('ack') if isinstance(notice, dict) else None
    forms = ack.get('forms') if isinstance(ack, dict) else None
    return [form for form in ('object', 'list') if isinstance(forms, list) and form in forms]


def notice_identity(notice):
    value = {key: item for key, item in notice.items() if key != 'text'} if isinstance(notice.get('version'), str) else notice
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def bound_model_ack(value, notices, forms):
    rows = value if isinstance(value, list) else [value]
    if not rows or len(rows) > 16 or (isinstance(value, list) and 'list' not in forms):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.78ed994837', fallback='Review the acknowledgement information for the displayed model notice.'))
    expected = [{'version': notice.get('version'), 'target': copy.deepcopy(notice.get('target')),
                 'text_sha256': hashlib.sha256(notice['text'].encode('utf-8')).hexdigest()} for notice in notices]
    if (not expected or any(not isinstance(row, dict) or set(row) != {'version', 'target', 'text_sha256'}
                            or row not in expected for row in rows)
            or any(row not in rows for row in expected)):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.c0812e109e', fallback='The notice version, scope or text you reviewed differs from the current model. Review the notice again.'))
    unique = []
    for row in rows:
        if row not in unique: unique.append(copy.deepcopy(row))
    if len(unique) == 1 and 'object' in forms:
        return unique[0]
    if 'list' not in forms:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.ebebf75d4e', fallback='This server does not support acknowledging multiple notices.'))
    return unique


def model_error_details(error):
    details = error.get('details') if isinstance(error, dict) else None
    if not isinstance(details, dict):
        return {}
    # Preserve the complete notice, including future language/digest fields.
    result = {k: copy.deepcopy(details[k]) for k in ('files', 'more_files', 'default_file',
              'labels', 'generic_labels', 'class_count_candidates', 'output_shape', 'ops',
              'format', 'revision', 'expected_format') if k in details}
    notice = details.get('notice')
    if valid_notice(notice) and details.get('consent_key') == notice['consent_key']:
        result.update(notice=copy.deepcopy(notice), consent_key=details['consent_key'])
    return result


def _model_options(value, *, notices=(), download=False, ack_forms=()):
    consent = value.get('consent') or {}
    groups = {}
    for notice in notices:
        if valid_notice(notice): groups.setdefault(notice['consent_key'], []).append(notice)
    allowed = set(groups)
    if (not isinstance(consent, dict) or set(consent) - allowed - {'download', 'register'}
            or ack_forms and not allowed.issubset(consent)
            or any(type(v) is not bool for key, v in consent.items() if key in ('download', 'register') or not ack_forms)):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.456551aa15', fallback='Review the displayed terms of use.'))
    body = {'consent': {key: bound_model_ack(item, groups[key], ack_forms) if ack_forms and key in allowed else item
                        for key, item in consent.items() if key in allowed or key == 'download'}}
    if download and consent.get('download') is not True:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.9c050c9d45', fallback='Agree to download the model.'))
    if 'score_min' in value:
        score = value['score_min']
        if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.2bf1971e30', fallback='The detection score threshold must be between 0 and 1.'))
        body['score_min'] = score
    if 'labels' in value:
        labels = value['labels']
        if (not isinstance(labels, list) or not 1 <= len(labels) <= 2000
                or any(not isinstance(v, str) or not v.strip() or len(v) > 512 for v in labels)
                or len(set(labels)) != len(labels)):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.81f64fb0bf', fallback='Enter class names in the order defined by the file.'))
        body['labels'] = labels
    mapping = value.get('label_map')
    if mapping is not None:
        if (not isinstance(mapping, dict) or not 1 <= len(mapping) <= 2000
                or any(not isinstance(k, str) or not 1 <= len(k) <= 512 or not isinstance(v, str)
                       for k, v in mapping.items())):
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.7170154570', fallback='Check the mapping between model labels and target names.'))
        mapping = {k: model_concept(v) for k, v in mapping.items()}
        if value.get('concept') not in mapping.values():
            raise ValueError(_locale.text('native.p2.analysis.task_extensions.7170154570', fallback='Check the mapping between model labels and target names.'))
        body['label_map'] = mapping
    return body


def file_body(raw, sid, *, notices=(), ack_forms=()):
    value = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(value, dict) or set(value) - {'path', 'concept', 'label_map', 'score_min', 'labels', 'consent'}:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.0c935408d1', fallback='Review the server file registration details.'))
    path, concept = value.get('path'), value.get('concept')
    if (not isinstance(path, str) or not 1 <= len(path) <= 4096 or any(ord(c) < 32 for c in path)
            or not (PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute() or path.startswith('~/'))
            or not path.lower().endswith('.onnx')):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.77540385ef', fallback='Enter the absolute path of the ONNX file on the connected server.'))
    concept = model_concept(concept)
    value = {**value, 'concept': concept}
    if not isinstance(value.get('consent'), dict) or value['consent'].get('register') is not True:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.6364088d9a', fallback='Confirm that this file may be inspected and registered.'))
    return {**_model_options(value, notices=notices, ack_forms=ack_forms), 'path': path, 'concept': concept,
            'expected_server_instance_id': identifier(sid)}


def install_body(raw, candidates, concept, sid, *, notices=(), ack_forms=()):
    value = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(value, dict) or set(value) - {'card_id', 'concept', 'label_map', 'score_min', 'consent', 'file', 'labels'}:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.5194e5c19a', fallback='Choose the model to install again.'))
    candidate = next((c for c in candidates if c.get('card_id') == value.get('card_id')), None)
    if not candidate or candidate.get('source') != 'hf' or candidate.get('runnable') is not True:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.f199a567cb', fallback='Choose a runnable Hugging Face model from the current search results.'))
    if (value.get('concept') != concept or not isinstance(value.get('consent'), dict)
            or value['consent'].get('download') is not True):
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.48c54ebd26', fallback='Review the target and model, and agree to the download.'))
    options = _model_options(value, notices=notices, download=True, ack_forms=ack_forms)
    # Only the native search result identifies the format the user reviewed.
    # Renderer payloads cannot provide or override this server-side check.
    if candidate.get('format') in ('onnx', 'safetensors'):
        options['expected_format'] = candidate['format']
    if candidate.get('format') == 'onnx':
        if 'file' in value:
            file = value['file']
            if (not isinstance(file, str) or not file.lower().endswith('.onnx') or len(file) > 4096
                    or any(ord(c) < 32 for c in file)):
                raise ValueError(_locale.text('te.native.model.file_required', fallback='Choose the ONNX file to use.'))
            options['file'] = file
        return {'card_id': candidate['card_id'], 'concept': concept, **options,
                'expected_server_instance_id': identifier(sid)}
    if 'file' in value or 'labels' in value:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.794c2f37a1', fallback='File and class names can only be specified for ONNX models.'))
    mapping = options.get('label_map') or candidate.get('label_map_suggestion')
    if not isinstance(mapping, dict) or not mapping or len(mapping) > 256:
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.7170154570', fallback='Check the mapping between model labels and target names.'))
    labels = candidate.get('labels') or []
    if any(not isinstance(k, str) or (k not in labels and not (not labels and re.fullmatch(r'LABEL_\d+', k))) or not isinstance(v, str)
           or not re.fullmatch(r'[a-z][a-z -]{0,40}', v) for k, v in mapping.items()) or concept not in mapping.values():
        raise ValueError(_locale.text('native.p2.analysis.task_extensions.5f0c881b59', fallback='The mapping between model labels and target names is invalid.'))
    return {'card_id': candidate['card_id'], 'concept': concept, 'label_map': mapping,
            **options, 'expected_server_instance_id': identifier(sid)}


class TaskExtensions(QObject):
    stateChanged = Signal(str)

    def __init__(self, api_client, photo_tasks, data_dir=None, parent=None, *, allow_write=False):
        super().__init__(parent)
        self.api_client, self.photos = api_client, photo_tasks
        self.origin = str(getattr(api_client, 'origin', ''))
        self.allow_write = bool(allow_write)
        self.mutation_guard = lambda: False
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self._closed = False
        self._pending = set()
        self._processes = set()
        self._dialogs = set()
        self._sid = None
        self._watched = False
        self._uncertain = False
        self._command = None
        self._command_callback = None
        self._command_failed = None
        self._command_locale = None
        identity = str(getattr(api_client, 'identity', self.origin))
        self._identity_hash = hashlib.sha256(identity.encode()).hexdigest()
        self._journal = Path(data_dir or '/tmp') / ('task-extension-command-' + hashlib.sha256(identity.encode()).hexdigest()[:24] + '.json')
        self._uncertain = self._journal.exists()
        if self._uncertain:
            try:
                if self._journal.stat().st_size > 4096:
                    raise ValueError('journal too large')
                command = json.loads(self._journal.read_text('utf-8'))
                if (set(command) != {'command_id', 'kind', 'server_instance_id', 'origin_hash'}
                        or command['origin_hash'] != self._identity_hash):
                    raise ValueError('legacy or invalid journal')
                identifier(command['command_id']); identifier(command['server_instance_id'])
                if command['kind'] not in ('model.install', 'model.remove', 'identity.settings', 'identity.models',
                                            'identity.person_add', 'identity.person_remove', 'identity.collection_start',
                                            'identity.collection_confirm', 'identity.collection_discard'):
                    raise ValueError('unsupported command')
                self._command = command
            except (OSError, ValueError, KeyError, TypeError):
                # An older journal has no command id. Only explicit inspection can clear it.
                pass
        self._command_timer = QTimer(self)
        self._command_timer.setInterval(1500)
        self._command_timer.timeout.connect(self.checkCommand)
        if hasattr(self.photos, 'confirmation_client'):
            self.photos.confirmation_client.admin = self
        self.state = {'busy': False, 'can_write': False, 'message': '', 'error': None,
                      'sources': [], 'candidates': [], 'detectors': [], 'concept': '',
                      'source': 'hf', 'identity': None, 'supported': None, 'uncertain': False,
                      'command': None}
        self._model_scope = None
        self._model_notices = {}
        self.photos.stateChanged.connect(self._photo_changed)

    @property
    def busy(self):
        return bool(self._pending or self._processes or self._dialogs or self._command_timer.isActive())

    def _photo_changed(self, _=None):
        sid = self.photos.state.get('server_instance_id')
        if self._sid and sid != self._sid:
            self._command_timer.stop()
            if self._command:
                self._uncertain = True
            self._sid = sid
            self.state.update(sources=[], candidates=[], detectors=[], identity=None, supported=None,
                              error=None, model_review=None, model_search=None)
            self._model_scope = None
            self._model_notices.clear()
            for dialog in list(self._dialogs):
                dialog.reject()
        elif not self._sid:
            self._sid = sid
        self._emit()
        if self._watched and self._available() and self.state['supported'] is None:
            QTimer.singleShot(0, self.refresh)

    def _available(self):
        return bool(not self._closed and self.api_client and self.api_client.transport_available
                    and self.origin == self.api_client.origin and self.photos.state.get('connection') == 'ready'
                    and self.photos.state.get('server_instance_id'))

    def _writable(self):
        return bool(self.allow_write and self._available() and not self._pending and not self._uncertain and not self._command
                    and not self.mutation_guard()
                    and not self.photos.busy and not self.photos.unresolved
                    and (self.photos.state.get('run') or {}).get('state') not in ACTIVE)

    def _face_blur_safety_write(self, path, body):
        """A running analysis may only strengthen these privacy settings."""
        if (path != '/api/v1/identity/settings' or not isinstance(body, dict)
                or set(body) - {'face_blur', 'expected_settings_revision'}):
            return False
        changes = body.get('face_blur')
        if (not isinstance(changes, dict) or not changes
                or any(key not in FACE_BLUR_CATEGORIES or value is not True for key, value in changes.items())):
            return False
        revision = body.get('expected_settings_revision')
        if revision is not None and (not isinstance(revision, str) or not 1 <= len(revision) <= 64):
            return False
        return bool(self.allow_write and self._available() and not self._pending and not self._uncertain
                    and not self._command and not self.mutation_guard() and not self.photos.unresolved
                    and not getattr(self.photos, '_posting', None))

    def _emit(self):
        if self._closed:
            return
        progress = self.state.get('command_progress') if self._command else None
        self.state.update(server_instance_id=self.photos.state.get('server_instance_id'),
                          model_ack_forms=model_ack_forms(self.photos.state.get('capabilities')),
                          busy=bool(self._pending or self._command_timer.isActive()), can_write=self._writable(),
                          can_admin=self.allow_write and self._admin_eligible(), can_read=self._available(), uncertain=self._uncertain,
                          can_open_face_blur=bool((self.state.get('identity') is None or isinstance((self.state.get('identity') or {}).get('face_blur'), dict)) and self.allow_write and self._available() and self._admin_eligible()
                                                 and not self._pending and not self.photos.busy and not self.photos.unresolved),
                          face_blur_open_blocker=('unavailable' if not self._available() else 'unsupported' if isinstance(self.state.get('identity'), dict) and not isinstance(self.state['identity'].get('face_blur'), dict) else 'admin_required' if not self.allow_write or not self._admin_eligible()
                                                  else 'request_pending' if self._pending or self.photos.busy else 'unresolved' if self.photos.unresolved else None),
                          can_cancel=bool(self.allow_write and self._available() and not self._pending and isinstance(progress, dict)
                                          and _first_setup.download_support(self.photos.state.get('capabilities'), self._command['kind'])['cancel']
                                          and progress.get('cancellable') and not progress.get('cancel_requested')
                                          and self._command.get('server_instance_id') == self.photos.state.get('server_instance_id')))
        if self._command:
            self.state['command'] = {key: self._command[key] for key in ('command_id', 'kind', 'server_instance_id')}
            self.state['command']['state'] = self.state.get('command_state', 'unconfirmed')
        self.stateChanged.emit(self.getState())

    def _error(self, message, code='request_failed', *, details=None, server_error=None, message_key=None):
        error = {'code': code, 'message': message}
        if details:
            error['details'] = copy.deepcopy(details)
        if server_error is not None:
            error['server_error'] = copy.deepcopy(server_error)
        if message_key is not None:
            error['message_key'] = message_key
        self.state.update(error=error, message=message)
        self._emit()

    def _definite_refusal(self):
        # HTTP status is callback-local native context, never renderer state or
        # an extra private callback field. Receipt/network failures have no
        # synchronous 4xx status and retain reconciliation guidance.
        status = getattr(self, '_failure_status', None)
        return isinstance(status, int) and 400 <= status < 500

    def _model_text(self, key, fallback, values=None, *, locale=None):
        return _locale.text('te.native.model.' + key, values=values,
                            locale=locale or self._command_locale or _locale.language(), fallback=fallback)

    @Slot(result=str)
    def getState(self):
        return json.dumps(self.state, ensure_ascii=False)

    @Slot(bool)
    def watch(self, enabled):
        self._watched = bool(enabled)
        if enabled:
            self.refresh()

    def _clear_command(self):
        self._journal.unlink(missing_ok=True)
        self._command_timer.stop()
        self._command = None
        self._command_callback = self._command_failed = None
        self._command_locale = None
        self._uncertain = False
        self.state['command'] = None
        self.state['command_progress'] = None

    def _command_unknown(self):
        if not self._command:
            return
        self._command_timer.stop()
        self._uncertain = True
        self.state['command_state'] = 'unconfirmed'
        self.state['message'] = self._model_text('unconfirmed', _locale.text('te.native.model.unconfirmed', fallback='The response could not be confirmed. The app checks the command record without sending the request again.')) if self._command.get('kind') == 'model.install' else _locale.text('te.native.model.unconfirmed', fallback='The response could not be confirmed. The app checks the command record without sending the request again.')
        self._emit()

    def _removal_failure_notice(self, error, *, listed=None, identity=None, locale=None):
        """Publish only app-authored status and a stopping count, even with no dialog."""
        code = private_command_error(error)['code']
        def text(key, fallback, values=None):
            return _locale.text('native.identity.' + key, values=values, locale=locale, fallback=fallback)
        parts = []
        if listed is False:
            parts.append(text('person_unlisted', 'This person has been removed from the reference list.'))
        elif listed is True:
            parts.append(text('person_still_listed', 'This person is still in the reference list. Check cleanup and run status.'))
        if code == 'cleanup_incomplete' or identity and identity_cleanup(identity):
            parts.append(text('cleanup_pending', 'Some data could not be removed. Check cleanup separately from whether new use is allowed.'))
        if not parts:
            parts.append(text('person_remove_unconfirmed', 'The removal could not be confirmed. Check the latest list. The removal request will not be sent again automatically.'))
        else:
            parts.append(text('removal_not_replayed', 'The removal request is not sent again automatically. Check the latest references and cleanup status.'))
        stopping = identity_stopping_text(error.get('details') or {}, text)
        if stopping:
            parts.append(stopping)
        self._error('\n'.join(parts), code)

    def _receive_command(self, command, data=None):
        checked = checked_command(command, self._command)
        state = checked['state']
        self.state['command_state'] = state
        if state == 'started':
            self._uncertain = False
            advertised = _first_setup.download_support(self.photos.state.get('capabilities'), self._command['kind'])
            progress = progress_view(checked.get('progress')) if advertised['progress'] else None
            self.state['command_progress'] = progress
            model = self._command['kind'] == 'model.install'
            if progress and progress.get('cancel_requested'):
                self.state['message'] = self._model_text('cancelling', _locale.text('setup.native.cancelling', fallback='Cancellation requested. Stopping the download.')) if model else _locale.text('setup.native.cancelling', fallback='Cancellation requested. Stopping the download.')
            elif progress and progress.get('phase') == 'downloading' and progress.get('percent') is not None:
                self.state['message'] = self._model_text('downloading', _locale.text('te.native.model.downloading', fallback='Downloading the model on the server: {percent}%'), {'percent': progress['percent']}) if model else _locale.text('native.p2.analysis.task_extensions.c3aa5e0a8e', fallback='Downloading a model on the server: ') + str(progress['percent']) + '%'
            else:
                self.state['message'] = self._model_text('processing', _locale.text('te.native.model.processing', fallback='Preparing the model or applying settings on the server. Progress and completion are checked against the server record.')) if model else _locale.text('te.native.model.processing', fallback='Preparing the model or applying settings on the server. Progress and completion are checked against the server record.')
            self._command_timer.start()
            self._emit()
            return
        self._command_timer.stop()
        if state == 'cancelled':
            failed = self._command_failed
            locale = self._command_locale
            model = self._command['kind'] == 'model.install'
            self._clear_command()
            self.state['command'] = {key: checked[key] for key in ('command_id', 'kind', 'state')}
            self.state['message'] = self._model_text('cancelled', _locale.text('te.native.model.cancelled', fallback='Model download cancelled. A new download will start from the beginning.'), locale=locale) if model else _locale.text('native.p2.analysis.task_extensions.7c4a212351', fallback='The model download was cancelled. Partial files were deleted; a new download starts from the beginning.')
            if failed:
                failed({'code': 'command_cancelled'})
            self._emit()
            return
        if state == 'interrupted':
            self._uncertain = True
            self.state['message'] = self._model_text('interrupted', _locale.text('te.native.model.interrupted', fallback='The server stopped during processing. Check the model list to see whether registration completed. The request will not be sent again automatically.')) if self._command['kind'] == 'model.install' else _locale.text('native.p2.analysis.task_extensions.0b458589eb', fallback='The server stopped during processing, so the outcome is unknown. Review the model list or settings yourself. The same request will not be resent.')
            self._emit()
            return
        if state == 'failed':
            failed = self._command_failed
            error = checked.get('error') or {}
            model_failure = checked['kind'] == 'model.install'
            locale = self._command_locale
            self._clear_command()
            self.state['command'] = {key: checked[key] for key in ('command_id', 'kind', 'state')}
            callback_error = copy.deepcopy(error) if model_failure else private_command_error(error)
            if checked['kind'] == 'identity.person_remove' and callback_error['code'] in ('cleanup_incomplete', 'person_remove_failed', 'identity_reference_not_found'):
                self._removal_failure_notice(callback_error, locale=locale)
            else:
                self._error(_locale.text('native.p2.analysis.task_extensions.d006ff6bf2', fallback='The request failed. Check the settings and server status, then retry as a new request.'), 'command_failed')
            if failed:
                failed(callback_error if callback_error else {'code': 'command_failed'})
            elif model_failure:
                self._model_failure(error, locale=locale)
            return
        callback = self._command_callback
        usable_callback = callback if (data is not None or checked['kind'] in ('model.install', 'identity.models')) else None
        if usable_callback:
            payload = data if data is not None else checked.get('receipt') or {}
            if checked['kind'] == 'identity.models' and data is None:
                payload = {'models': {'ready': payload.get('ready') is True}}
            # Async model receipts contain only public model data. Native identity
            # callbacks live in memory and are never serialized into the journal.
            usable_callback(payload)
        self._clear_command()
        self.state['command'] = {key: checked[key] for key in ('command_id', 'kind', 'state')}
        if usable_callback is None:
            self.state['message'] = _locale.text('native.p2.analysis.task_extensions.89ccdf5af5', fallback='The record confirms that the command completed. Refreshing lists and settings. Refresh or reopen administrator panels. The previous request was not resent.')
            QTimer.singleShot(0, self.refresh)
        self._emit()

    @Slot()
    def cancelCommand(self):
        """Stop the download this app started, while the server says it can still be cancelled. The outcome is read
        back from the command record (checkCommand), never assumed; no other request is sent again."""
        self._emit()
        if not self.state.get('can_cancel') or not self._command:
            return
        command, sid = dict(self._command), self.photos.state.get('server_instance_id')
        request = QNetworkRequest(QUrl(self.origin + '/api/v1/commands/' + identifier(command['command_id']) + '/cancel'))
        request.setTransferTimeout(15000)
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setRawHeader(b'Content-Type', b'application/json')
        reply = self.network.post(request, json.dumps({'expected_server_instance_id': sid}).encode())
        self._pending.add(reply)
        self.state['message'] = _locale.text('setup.native.cancel_requesting', fallback='Requesting cancellation.')
        self._emit()
        def done():
            raw = bytes(reply.readAll()) if reply.isOpen() else b''
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0
            self._pending.discard(reply)
            reply.deleteLater()
            if self._closed or self._command != command:
                return
            try:
                envelope = json.loads(raw) if len(raw) <= 64 * 1024 else None
                if not isinstance(envelope, dict) or envelope.get('server_instance_id') != sid:
                    raise ValueError()
                code = (envelope.get('error') or {}).get('code')
                self.state['message'] = (_locale.text('setup.native.cancelling', fallback='Cancellation requested. Stopping the download.') if status == 202 else
                                         _locale.text('native.p2.analysis.task_extensions.248f26be4e', fallback='The current check or registration step cannot be stopped. It will finish shortly.') if code == 'command_not_cancellable' else
                                         _locale.text('setup.native.already_finished', fallback='The request has already finished. Checking the result.') if code == 'command_not_running' else
                                         _locale.text('setup.native.cancel_unverified', fallback='The cancellation response could not be verified. Check the command record.'))
            except (ValueError, TypeError, AttributeError):
                self.state['message'] = _locale.text('setup.native.cancel_unverified', fallback='The cancellation response could not be verified. Check the command record.')
            self._emit()
            QTimer.singleShot(0, self.checkCommand)
        reply.finished.connect(done)

    @Slot()
    def checkCommand(self):
        if not self._command or not self._available():
            return
        if self._pending:
            # A native failure callback can be reading the new identity list.
            # Keep the receipt read scheduled; never resend the original POST.
            self._command_timer.start()
            return
        if self._command.get('origin_hash') != self._identity_hash:
            self._error(_locale.text('native.p2.analysis.task_extensions.c4f471fbd8', fallback='Check the result on the server connection that received this command.'), 'command_server_mismatch')
            return
        command = dict(self._command)
        def received(data):
            if self._command != command:
                return
            self._receive_command(data.get('command'))
        def unavailable(error):
            if self._command != command:
                return
            if error.get('code') == 'command_not_found':
                self._clear_command()
                self.state['command_state'] = 'not_received'
                self.state['command'] = {key: command[key] for key in ('command_id', 'kind')}
                self.state['command']['state'] = 'not_received'
                self.state['error'] = None
                self.state['message'] = _locale.text('native.p2.analysis.task_extensions.09400ebf5a', fallback='The server did not receive this request. It was not resent automatically. Start a new request yourself if needed.')
                self._emit()
            else:
                self._command_unknown()
        self._request('GET', '/api/v1/commands/' + identifier(command['command_id']), received, failed=unavailable)

    def _request(self, method, path, callback, body=None, *, token=None, private=False, image=False, plain=False, failed=None):
        if not self._available() or not path.startswith('/') or path.startswith('//'):
            self._error(_locale.text('native.p2.analysis.task_extensions.ac6319c7bd', fallback='Connect to an analysis server first.'), 'connection_unavailable')
            return
        sid = self.photos.state['server_instance_id']
        request_locale = _locale.language()
        if token and not self._admin_eligible():
            self._error(_locale.text('native.identity.error.loopback_only', fallback='Manage this server from the same PC or through the app’s SSH connection.'), 'loopback_only')
            return
        if method == 'POST':
            if not self._writable() and not self._face_blur_safety_write(path, body):
                self._error(_locale.text('te.native.model.write_unavailable', fallback='Finish the active task or check the unresolved request first.'), 'write_unavailable')
                return
            try:
                kind = mutation_kind(path)
            except ValueError:
                self._error(_locale.text('native.p2.analysis.task_extensions.06b145ba35', fallback='This change request is not supported.'), 'unsupported_mutation')
                return
            privacy_only = (path == '/api/v1/identity/settings' and isinstance(body, dict)
                            and not set(body) - {'face_blur', 'consent', 'expected_settings_revision'}
                            and isinstance(body.get('face_blur'), dict) and bool(body['face_blur'])
                            and all(key in FACE_BLUR_CATEGORIES and type(value) is bool for key, value in body['face_blur'].items()))
            command_id = uuid4().hex
            body = {**(body or {}), 'expected_server_instance_id': sid, 'command_id': command_id}
            declared = (self.photos.state.get('capabilities') or {}).get('commands') or {}
            if kind in (declared.get('async') or {}).get('kinds', []):
                body['async'] = True
            command = {'command_id': command_id, 'kind': kind, 'server_instance_id': sid,
                       'origin_hash': self._identity_hash}
            try:
                self._journal.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._journal.with_suffix('.tmp')
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    json.dump(command, stream)
                    stream.flush(); os.fsync(stream.fileno())
                tmp.replace(self._journal)
            except OSError:
                self._error(_locale.text('native.p2.analysis.task_extensions.8bdc2fcce5', fallback='The request was not sent because its command record could not be saved.'), 'journal_unavailable')
                return
            self._command = command
            self._command_locale = request_locale
            self._command_callback = callback
            self._command_failed = failed
            self.state['command_state'] = 'sending'
            invalidate = getattr(self.photos, 'invalidatePlanning', None)
            if invalidate and not privacy_only:
                invalidate()
        request = QNetworkRequest(QUrl(self.origin + path))
        request.setTransferTimeout(180000 if method == 'POST' else 18000)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
        request.setRawHeader(b'Accept', b'image/jpeg' if image else b'application/json')
        request.setRawHeader(b'Accept-Language', request_locale.encode('ascii'))
        if token:
            request.setRawHeader(b'X-Efantas-Token', token.encode())
        request.setRawHeader(b'Content-Type', b'application/json')
        reply = self.network.sendCustomRequest(request, method.encode(), QByteArray(json.dumps(body or {}, ensure_ascii=False).encode()) if method == 'POST' else QByteArray())
        self._pending.add(reply)
        chunks = bytearray()
        self._emit()
        limit = 2 * 1024 * 1024 if image else 512 * 1024

        def read():
            if reply.isOpen():
                chunks.extend(bytes(reply.readAll()))
            if len(chunks) > limit:
                reply.abort()

        def done():
            read()
            self._pending.discard(reply)
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            ok = reply.error() == QNetworkReply.NetworkError.NoError
            reply.deleteLater()
            if self._closed:
                return
            if not self._available() or sid != self.photos.state.get('server_instance_id'):
                if method == 'POST':
                    self._command_unknown()
                    if self._available():
                        QTimer.singleShot(0, self.checkCommand)
                self._error(_locale.text('native.p2.analysis.task_extensions.182718d4ae', fallback='The server connection changed. The request will not be resent automatically.'), 'server_changed')
                if failed:
                    failed({'code': 'server_changed'})
                return
            try:
                if image:
                    if not ok or status != 200 or len(chunks) > limit:
                        raise ValueError(_locale.text('native.p2.analysis.task_extensions.6b477092ce', fallback='The reference face photo could not be loaded.'))
                    callback(bytes(chunks))
                else:
                    envelope = json.loads(chunks)
                    if not isinstance(envelope, dict) or len(chunks) > limit:
                        raise ValueError(_locale.text('p2.analysis.promotion.2f4ca9d30d8b', fallback='Could not verify the response format.'))
                    if plain:
                        if status != 200 or not ok:
                            raise ValueError(_locale.text('native.p2.analysis.task_extensions.9d94df9174', fallback="The server's administrative capabilities could not be verified."))
                        callback(envelope)
                    else:
                        if envelope.get('api_version') != API_VERSION or envelope.get('server_instance_id') != sid:
                            raise ValueError(_locale.text('native.p2.analysis.task_extensions.3266d91c85', fallback='The server response source does not match.'))
                        if isinstance(envelope.get('error'), dict):
                            if method == 'POST':
                                if isinstance(status, int) and status >= 500:
                                    self._command_unknown()
                                    QTimer.singleShot(0, self.checkCommand)
                                else:
                                    self._clear_command()
                            model_path = path == '/api/v1/models' or path.startswith('/api/v1/models/')
                            error = envelope['error'] if model_path else private_command_error(envelope['error'])
                            if path == '/api/v1/models/sources' and status == 404:
                                self.state['supported'] = False
                            self._error(identity_error_text(error, locale=request_locale), str(error.get('code') or 'server_error'))
                            if failed:
                                self._failure_status = status
                                try:
                                    failed(copy.deepcopy(error))
                                finally:
                                    self._failure_status = None
                            self._emit()
                            return
                        if status not in (200, 201, 202) or not ok or not isinstance(envelope.get('data'), dict):
                            raise ValueError(_locale.text('native.p2.analysis.task_extensions.551ffe9ebd', fallback='The server response could not be verified.'))
                        if method == 'POST':
                            data = envelope['data']
                            if 'command' in data:
                                self._receive_command(data['command'], data)
                            elif 'async' in (body or {}):
                                raise ValueError(_locale.text('native.p2.analysis.task_extensions.4f1d8bfc56', fallback='The asynchronous request has no command record.'))
                            else:
                                # Older servers can still complete synchronous writes.
                                callback(data)
                                self._clear_command()
                        else:
                            callback(envelope['data'])
            except (ValueError, TypeError, KeyError, RecursionError, OSError):
                if method == 'POST':
                    self._command_unknown()
                    QTimer.singleShot(0, self.checkCommand)
                self._error(_locale.text('native.p2.analysis.task_extensions.b3ee0eb87d', fallback='The response could not be verified. Do not resend; refresh and check the outcome.'), 'response_unconfirmed')
                if failed:
                    failed({'code': 'response_unconfirmed'})
            self._emit()
        reply.readyRead.connect(read)
        reply.finished.connect(done)

    @Slot()
    def refresh(self):
        if not self._available() or self._pending:
            return
        self.state['error'] = None
        self._request('GET', '/api/v1/models/sources', self._sources)
        self._request('GET', '/api/v1/models/extra', self._detectors)
        self._request('GET', '/api/v1/identity?view=public', self._identity)
        if self._command:
            QTimer.singleShot(0, self.checkCommand)

    def _sources(self, data):
        self.state['sources'] = [{k: row.get(k) for k in ('source', 'name', 'search', 'install', 'needs', 'note')}
                                 for row in data.get('sources', [])[:3] if row.get('source') in SOURCES]
        self.state['supported'] = True

    def _detectors(self, data):
        previous = {row['card_id']: row for row in self.state['detectors']}
        detectors = [model_card(row) for row in data.get('detectors', [])[:100]]
        for row in detectors:
            old = previous.get(row['card_id'], {})
            concept = old.get('registration_concept')
            if (concept in row.get('classes', []) and
                    all(old.get(key) == row.get(key) for key in ('revision', 'sha256'))):
                row['registration_concept'] = concept
        self.state['detectors'] = detectors
        self._sync_candidate_registration()
        if self._uncertain:
            self.state['message'] = _locale.text('native.p2.analysis.task_extensions.5c68dc0578', fallback='The registered list was refreshed. The previous request was not resent. Review the list and settings yourself.')

    def _sync_candidate_registration(self):
        installed = {row['card_id'] for row in self.state['detectors']}
        self.state['candidates'] = [{**row, 'installed': row['card_id'] in installed}
                                    for row in self.state['candidates']]

    def _identity(self, data):
        previous = self.state.get('identity') or {}
        incoming = anonymous_status(data['identity'])
        if previous and face_blur_image_signature(previous) != face_blur_image_signature(incoming):
            invalidate = getattr(self.photos, 'invalidateFaceBlurImages', None)
            if callable(invalidate): invalidate()
        self.state['identity'] = incoming

    @Slot(str)
    def searchModels(self, raw):
        if not self._available() or self._pending:
            return
        try:
            value = search_body(raw)
        except (ValueError, TypeError):
            self._error(self._model_text('invalid_search', _locale.text('te.native.model.invalid_search', fallback='Enter an English target name to search for, such as pothole.')), 'invalid_search')
            return
        self.state.update(concept=value['concept'], source=value['source'], candidates=[], error=None, model_search=None)
        self.state['model_review'] = None
        self._model_scope = None
        self._model_notices.clear()
        locale = _locale.language()
        def found(data):
            if data.get('concept') != value['concept'] or data.get('source') != value['source']:
                raise ValueError(_locale.text('native.p2.analysis.task_extensions.d0f8807983', fallback='These are different search results.'))
            self.state['candidates'] = [model_card(row) for row in data.get('candidates', [])[:30]]
            self.state['model_search'] = {'concept': value['concept'], 'source': value['source']}
            self.state['message'] = (self._model_text('search_results', _locale.text('te.native.model.search_results', fallback='Choose a model after checking its license and whether it can run.'), locale=locale)
                                     if self.state['candidates'] else self._model_text('search_empty', _locale.text('te.native.model.search_empty', fallback='No model candidates found. Try another English name.'), locale=locale))
        self._request('GET', '/api/v1/models/search?' + urlencode(value), found)

    @Slot(str)
    def installModel(self, raw):
        self._install_model(raw, file_mode=False)

    @Slot(str)
    def registerServerModel(self, raw):
        self._install_model(raw, file_mode=True)

    @Slot(str)
    def copyExportExample(self, card_id):
        candidate = next((c for c in self.state['candidates'] if c.get('card_id') == card_id), {})
        text = (candidate.get('export_hint') or {}).get('example')
        if not isinstance(text, str) or not 1 <= len(text) <= 10000:
            self._error(self._model_text('export_example_unavailable', _locale.text('te.native.model.export_example_unavailable', fallback='The example command is not available to copy.')), 'export_example_unavailable')
            return
        QApplication.clipboard().setText(text)
        self.state['message'] = self._model_text('export_example_copied', _locale.text('te.native.model.export_example_copied', fallback='Example command copied. Review it and check the model source before running it.'))
        self._emit()

    def _model_failure(self, error, *, locale=None):
        code = str(error.get('code') or 'model_registration_failed')
        details = model_error_details(error)
        notice = details.get('notice')
        review = self.state.get('model_review') or {}
        # Older servers can follow a changed repository into another install
        # format. Do not turn its now-incompatible notice into a hidden required
        # acknowledgment for the file the user actually reviewed.
        incompatible = False
        if review.get('mode') == 'hf' and self._model_scope:
            expected = review.get('format')
            target = notice.get('target') if notice else None
            target_file = target.get('file') if isinstance(target, dict) else None
            selected_file = self._model_scope[-2]
            if isinstance(target_file, str):
                incompatible = (expected == 'onnx' and
                                (not target_file.lower().endswith('.onnx') or
                                 isinstance(selected_file, str) and target_file != selected_file)
                                or expected == 'safetensors' and target_file != 'model.safetensors')
            if expected == 'safetensors' and notice and target_file != 'model.safetensors':
                incompatible = True
            incompatible = incompatible or expected == 'safetensors' and code in ('file_required', 'labels_required')
        if incompatible:
            code = 'format_changed'
        elif review.get('mode') == 'hf' and review.get('format') == 'safetensors' and code == 'bad_label_map':
            candidate = next((row for row in self.state['candidates'] if row.get('card_id') == review.get('card_id')), {})
            labels = details.get('labels')
            known_labels = candidate.get('labels') if isinstance(candidate.get('labels'), list) else []
            if (isinstance(labels, list) and labels and all(isinstance(label, str) for label in labels)
                    and any(label not in known_labels for label in labels)):
                code = 'model_search_required'
        if notice and self._model_scope and not incompatible:
            self._remember_model_notice(notice)
        if self.state.get('model_review'):
            self.state['model_review']['notices'] = list(copy.deepcopy(self._model_notices).values())
        messages = {'consent_required': _locale.text('te.native.model.consent_required', fallback='Review the terms, then select Register again.'),
                    'file_required': _locale.text('te.native.model.file_required', fallback='Choose the ONNX file to use.'),
                    'labels_required': _locale.text('te.native.model.labels_required', fallback='Check the model documentation, then enter its class names in the correct order.'),
                    'bad_label_map': _locale.text('te.native.model.bad_label_map', fallback='Check how the model classes map to the target you want to find.'),
                    'model_not_found': _locale.text('te.native.model.model_not_found', fallback='Check that the file exists on the connected server.'),
                    'bad_path': _locale.text('te.native.model.bad_path', fallback='Enter the full path to the file on the connected server.'),
                    'format_changed': _locale.text('te.native.model.format_changed', fallback="Check the repository's current model format. Search for the model again."),
                    'model_search_required': _locale.text('te.native.model.model_search_required', fallback='The model class list changed after the search. Search again, then map the target.'),
                    'format_not_supported': _locale.text('te.native.model.format_not_supported', fallback='This model format or output structure is not supported yet. Check the server message below for details.')}
        key = code if code in messages else 'failed'
        # Model API errors are public; identity errors can contain private person
        # data and continue through the separate redacted path. Keep the original
        # model receipt alongside guidance so the UI never substitutes its cause.
        self._error(self._model_text(key, messages.get(code, _locale.text('te.native.model.failed', fallback='The model could not be registered. Check the server message below.')), locale=locale), code, details=details,
                    server_error=error if isinstance(error.get('message'), str) else None,
                    message_key='te.native.model.' + key)

    def _remember_model_notice(self, notice):
        target = notice.get('target')
        if ((target is not None and any(old.get('target') != target for old in self._model_notices.values()))
                or any(old.get('version') != notice.get('version') for old in self._model_notices.values())):
            self._model_notices.clear()
        self._model_notices[notice_identity(notice)] = copy.deepcopy(notice)

    def _install_model(self, raw, *, file_mode):
        locale = _locale.language()
        if not self._writable() or self._pending or self._command:
            self._error(self._model_text('write_unavailable', _locale.text('te.native.model.write_unavailable', fallback='Finish the active task or check the unresolved request first.'), locale=locale), 'write_unavailable')
            return
        try:
            value = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(value, dict):
                raise ValueError()
            if file_mode:
                value = {**value, 'concept': model_concept(value.get('concept'))}
            candidate = next((c for c in self.state['candidates'] if c.get('card_id') == value.get('card_id')), {})
            selected_file = value.get('file') or (candidate.get('onnx') or {}).get('file')
            # A newer repository revision may choose a different default. Pin
            # the reviewed file and validate it through the normal install body.
            if not file_mode and candidate.get('format') == 'onnx' and 'file' not in value and selected_file is not None:
                value = {**value, 'file': selected_file}
            scope = (self.photos.state['server_instance_id'], file_mode,
                     value.get('path') if file_mode else value.get('card_id'), value.get('concept'),
                     selected_file, candidate.get('revision'))
            # Validate the proposed selection with a private notice set first.
            # A rejected path/label/consent must not discard the notices still
            # displayed for the previous, valid selection.
            notices = copy.deepcopy(self._model_notices) if scope == self._model_scope else {}
            if not file_mode and valid_notice(candidate.get('license_notice')):
                notice = candidate['license_notice']
                target_file = (notice.get('target') or {}).get('file') if isinstance(notice.get('target'), dict) else None
                applicable = candidate.get('format') != 'onnx' or target_file is None or target_file == selected_file
                superseded = any(old.get('version') != notice.get('version') or old.get('target') != notice.get('target')
                                 for old in notices.values())
                if applicable and not superseded:
                    notices[notice_identity(notice)] = copy.deepcopy(notice)
            forms = model_ack_forms(self.photos.state.get('capabilities'))
            body = (file_body(value, self.photos.state['server_instance_id'], notices=notices.values(), ack_forms=forms) if file_mode else
                    install_body(value, self.state['candidates'], self.state['concept'], self.photos.state['server_instance_id'],
                                 notices=notices.values(), ack_forms=forms))
        except (ValueError, TypeError):
            self._error(self._model_text('invalid_install', _locale.text('te.native.model.invalid_install', fallback='Check the model, target, label mapping, and download consent.'), locale=locale), 'invalid_install')
            return
        self._model_scope, self._model_notices = scope, notices
        self.state['error'] = None
        self.state['model_review'] = {'mode': 'file' if file_mode else 'hf',
                                     'format': candidate.get('format') if not file_mode else None,
                                     'path': body.get('path'), 'card_id': body.get('card_id'),
                                     'concept': body['concept'],
                                     'file': selected_file if not file_mode and candidate.get('format') == 'onnx' else body.get('file'),
                                     'notices': list(copy.deepcopy(self._model_notices).values())}
        def installed(data):
            card = model_card(data['detector'])
            identity_ok = (card.get('source') == 'file' and re.fullmatch(r'file:[a-f0-9]{16}', card['card_id'])
                           if file_mode else card['card_id'] == body['card_id'])
            if not identity_ok or body['concept'] not in card.get('classes', []):
                raise ValueError(_locale.text('native.p2.analysis.task_extensions.14a9f2f212', fallback='The registration result does not match the selected model.'))
            card['registration_concept'] = body['concept']
            self.state['detectors'] = [c for c in self.state['detectors'] if c['card_id'] != card['card_id']] + [card]
            self._sync_candidate_registration()
            self.state['message'] = self._model_text('registered', _locale.text('te.native.model.registered', fallback='Model registered. Return to analysis and review a new plan.'), locale=locale)
            removed = (card.get('replaced') or {}).get('classes_removed') or []
            if removed:
                self.state['message'] += ' ' + self._model_text('replaced', _locale.text('te.native.model.replaced', fallback='Targets removed from the previous registration: {classes}. Create a new plan.'), {'classes': ', '.join(removed)}, locale=locale)
            self.state['model_review'] = None
            self.state['error'] = None
            self._model_notices.clear()
            self._model_scope = None
            QTimer.singleShot(0, self.photos.refresh)
        self._request('POST', '/api/v1/models/extra', installed, body,
                      failed=lambda error: self._model_failure(error, locale=locale))

    @Slot(str)
    def removeModel(self, raw):
        if not self._writable():
            return
        try:
            value = json.loads(raw)
            card_id = value['card_id']
            if value.get('confirmed') is not True or not any(c['card_id'] == card_id for c in self.state['detectors']):
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            self._error(self._model_text('invalid_remove', _locale.text('te.native.model.invalid_remove', fallback='Choose a registered model to remove.')), 'invalid_remove')
            return
        locale = _locale.language()
        def removed(data):
            if data.get('removed') != card_id:
                raise ValueError()
            self.state['detectors'] = [c for c in self.state['detectors'] if c['card_id'] != card_id]
            self._sync_candidate_registration()
            self.state['message'] = self._model_text('removed', _locale.text('te.native.model.removed', fallback='Registration removed. The stored ONNX copy was also deleted. Original files and the download cache were kept.'), locale=locale)
            QTimer.singleShot(0, self.photos.refresh)
        self._request('POST', '/api/v1/models/extra/remove', removed, {'card_id': card_id})

    def _admin_eligible(self):
        host = urlsplit(self.origin).hostname
        parent = self.parent()
        profile = getattr(parent, 'connection_profile', None) or {'method': 'local'}
        return bool(self._available() and host in ('localhost', '127.0.0.1', '::1')
                    and profile.get('method') in ('local', 'ssh')
                    and not getattr(parent, 'transport_failed', False)
                    and (profile.get('method') != 'ssh' or getattr(parent, 'connection_transport', None)))

    def _with_token(self, callback):
        if not self._admin_eligible():
            self._error(_locale.text('native.p2.analysis.task_extensions.fb1f700973', fallback="Identification can be managed only on a server on this PC or through the app's SSH connection."), 'loopback_only')
            return
        sid = self.photos.state['server_instance_id']
        def discovered(data):
            auth = data.get('auth') or {}
            if auth.get('header') != 'X-Efantas-Token' or not isinstance(auth.get('token_file'), str):
                raise ValueError(_locale.text('native.p2.analysis.task_extensions.0dbebc36b9', fallback='Administrator tokens are not supported.'))
            if not self._admin_eligible() or sid != self.photos.state.get('server_instance_id'):
                return
            parent = self.parent()
            profile = getattr(parent, 'connection_profile', None) or {'method': 'local'}
            if profile.get('method') == 'local':
                try:
                    token = local_token(auth['token_file'])
                except (OSError, ValueError, UnicodeError):
                    self._error(_locale.text('native.p2.analysis.task_extensions.7b00012bc2', fallback='Check the administrator-token file owner and permissions.'), 'admin_token_unavailable')
                    return
                callback(token)
                return
            executable = shutil.which('ssh')
            if not executable:
                self._error(_locale.text('native.p2.analysis.task_extensions.3cab4e4534', fallback='The SSH executable could not be found.'), 'admin_token_unavailable')
                return
            transport = parent.connection_transport
            try:
                args = ssh_token_args(profile, auth['token_file'], transport)
            except (ValueError, TypeError):
                self._error(_locale.text('native.p2.analysis.task_extensions.84d4830fa8', fallback='The administrator-token location could not be verified.'), 'admin_token_unavailable')
                return
            process = QProcess(self)
            self._processes.add(process)
            process.setProcessEnvironment(transport.ssh_environment())
            buffer = bytearray()
            settled = [False]
            def read():
                buffer.extend(bytes(process.readAllStandardOutput()))
                process.readAllStandardError()
                if len(buffer) > 513:
                    process.kill()
            def finish(*_):
                if settled[0]:
                    return
                settled[0] = True
                read()
                try:
                    if process.exitCode() != 0 or process.exitStatus() != QProcess.ExitStatus.NormalExit:
                        raise ValueError()
                    token = valid_token(buffer.decode().strip())
                    if self._admin_eligible() and sid == self.photos.state.get('server_instance_id'):
                        callback(token)
                except (ValueError, UnicodeError):
                    self._error(_locale.text('native.p2.analysis.task_extensions.2a0f31b38f', fallback='The SSH administrator token could not be read.'), 'admin_token_unavailable')
                finally:
                    buffer.clear()
                    self._processes.discard(process)
                    process.deleteLater()
            process.readyReadStandardOutput.connect(read)
            process.finished.connect(finish)
            process.errorOccurred.connect(lambda *_: finish() if process.state() == QProcess.ProcessState.NotRunning else None)
            process.start(executable, args)
            QTimer.singleShot(15000, self, lambda: process.kill() if process.state() != QProcess.ProcessState.NotRunning else None)
        self._request('GET', '/api/llm/credentials', discovered, plain=True)

    def _dialog(self, title):
        dialog = QDialog(self.parent() if isinstance(self.parent(), QWidget) else None)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.setWindowTitle(title)
        dialog.resize(700, 760)
        self._dialogs.add(dialog)
        dialog.finished.connect(lambda *_: self._dialogs.discard(dialog))
        layout = QVBoxLayout(dialog)
        return dialog, layout

    def _native_identity(self, callback):
        # Read-only inspection remains possible when a previous POST is uncertain.
        if not self.allow_write or not self._available() or self._pending or self.photos.busy or self.photos.unresolved:
            self._error(_locale.text('native.p2.analysis.task_extensions.640c767d92', fallback='Finish the current request before checking identification status.'), 'write_unavailable')
            return
        self._with_token(lambda token: self._request('GET', '/api/v1/identity', lambda data: callback(token, data['identity']), token=token, private=True))

    @Slot()
    def openIdentitySettings(self):
        def opened(token, status):
            bound_sid = self.photos.state.get('server_instance_id')
            states = identity_switch_states(status)
            identity_settings_revision(status)
            identity_cleanup(status)
            identity_retention(status)
            opened_language = _inline.dialog_language(self.parent())
            def text(key, fallback, values=None):
                return _locale.text('native.identity.' + key, values, locale=opened_language, fallback=fallback)
            dialog, layout = self._dialog(_locale.text('te.identity.settings', fallback='Person identification settings'))
            dialog.setProperty('efantas_language', opened_language)
            note = QLabel(_locale.text('native.identity.safety_blur', fallback='Face identification can be wrong. Do not take adverse action based only on results. Audit logging is always on. Review face blurring in its separate settings.'))
            note.setWordWrap(True); layout.addWidget(note)
            form = QFormLayout(); layout.addLayout(form)
            enabled = QCheckBox(text('switch.enabled', 'Person identification')); enabled.setObjectName('identity-enabled'); enabled.setChecked(states['enabled']['stored'])
            realtime = QCheckBox(text('switch.realtime', 'Real-time camera/screen identification')); realtime.setObjectName('identity-realtime'); realtime.setChecked(states['realtime_enabled']['stored'])
            collect = QCheckBox(text('switch.collect', 'Internet photo collection for a person')); collect.setObjectName('identity-collect'); collect.setChecked(states['collect_enabled']['stored'])
            collected_realtime = QCheckBox(text('switch.collected_realtime', 'Real-time identification with collected references')); collected_realtime.setObjectName('identity-collected-realtime'); collected_realtime.setChecked(states['collected_realtime_enabled']['stored'])
            phrases = QCheckBox(text('switch.person_phrases', 'Free-phrase conditions about people')); phrases.setObjectName('identity-person-phrases'); phrases.setChecked(states['person_phrases_enabled']['stored'])
            days = QSpinBox(); days.setRange(1, 365); days.setValue(status.get('retention_days') or 7)
            blur = QCheckBox(_locale.text('native.identity.target_blur', fallback='Also blur the target face in identification results')); blur.setChecked(status.get('blur_target') is True)
            form.addRow(enabled); form.addRow(realtime); form.addRow(collect); form.addRow(collected_realtime); form.addRow(phrases); form.addRow(_locale.text('native.p2.analysis.task_extensions.3b17f2db68', fallback='Retention period (days)'), days); form.addRow(blur)
            collected_note = QLabel(); collected_note.setObjectName('identity-collected-realtime-note'); collected_note.setWordWrap(True); layout.addWidget(collected_note)
            notice = QLabel(_locale.text('native.p2.analysis.task_extensions.5b3386009d', fallback='Consent has expired. New consent is required to enable this feature again.') if status.get('needs_reconsent') else _locale.text('native.identity.retention_schedule', fallback='Expired references and identification results are deleted when the server runs cleanup. Some data may remain if cleanup is delayed or fails.'))
            notice.setWordWrap(True); layout.addWidget(notice)
            phrases_note = QLabel(_locale.text('native.p2.analysis.task_extensions.ead484d35b', fallback='Conditions not in the list, such as a striped top, only narrow down candidates. Review the match yourself or with a model after the run.') + (_locale.text('native.p2.analysis.task_extensions.1fa0407813', fallback=' You must consent to the new terms again.') if status.get('person_phrases_needs_reconsent') else '')); phrases_note.setWordWrap(True); layout.addWidget(phrases_note)
            terms_note = QLabel(_locale.text('native.p2.analysis.task_extensions.e271490514', fallback="Loading the server's consent text.")); terms_note.setWordWrap(True); layout.addWidget(terms_note)
            terms = [None]
            controls = {'enabled': enabled, 'realtime_enabled': realtime, 'collect_enabled': collect,
                        'collected_realtime_enabled': collected_realtime, 'person_phrases_enabled': phrases}
            state_labels, reconfirm_buttons = {}, {}
            for key, kind in IDENTITY_SWITCHES:
                row = QHBoxLayout()
                label = QLabel(); label.setTextFormat(Qt.TextFormat.PlainText); label.setWordWrap(True); label.setObjectName('identity-state-' + key)
                button = QPushButton(text('reconfirm', 'Review consent again'))
                button.setObjectName('identity-reconfirm-' + key)
                button.clicked.connect(lambda _checked=False, k=key, c=kind: reconfirm(k, c))
                row.addWidget(label, 1); row.addWidget(button)
                layout.addLayout(row); state_labels[key] = label; reconfirm_buttons[key] = button
            cleanup_note = QLabel(); cleanup_note.setWordWrap(True); cleanup_note.setObjectName('identity-cleanup-status'); layout.addWidget(cleanup_note)
            retention_note = QLabel(); retention_note.setWordWrap(True); retention_note.setTextFormat(Qt.TextFormat.PlainText)
            retention_note.setObjectName('identity-retention-status'); layout.addWidget(retention_note)
            check_cleanup = QPushButton(text('check_cleanup', 'Check cleanup status'))
            check_cleanup.setObjectName('identity-check-cleanup'); layout.addWidget(check_cleanup)
            cascaded_choices = {}
            def update_checks():
                # Restore the user's draft after a temporary parent off/on. A saved
                # off response resets this cache, so a later enable never revives it.
                for key in ('realtime_enabled', 'collect_enabled', 'collected_realtime_enabled'):
                    control = controls[key]
                    blocked_by_parent = any(not controls[parent].isChecked() for parent in IDENTITY_PREREQUISITES[key])
                    if blocked_by_parent:
                        cascaded_choices.setdefault(key, control.isChecked())
                        previous = control.blockSignals(True); control.setChecked(False); control.blockSignals(previous)
                    elif key in cascaded_choices:
                        previous = control.blockSignals(True); control.setChecked(cascaded_choices.pop(key)); control.blockSignals(previous)
                phrases.setEnabled(bool(terms[0] and 'person_phrases' in terms[0]['consents']) or states['person_phrases_enabled']['stored'])
                enabled.setEnabled(bool(terms[0]) or states['enabled']['stored'])
                realtime.setEnabled(enabled.isChecked() and (bool(terms[0]) or states['realtime_enabled']['stored']))
                collect.setEnabled(enabled.isChecked() and (bool(terms[0]) or states['collect_enabled']['stored']))
                has_collected_terms = bool(terms[0] and 'collected_realtime' in terms[0]['consents'])
                collected_realtime.setEnabled(enabled.isChecked() and realtime.isChecked() and
                                              (has_collected_terms or states['collected_realtime_enabled']['stored']))
                collected_note.setText(_locale.text('native.p2.analysis.task_extensions.f53e106311', fallback='Collected references will also be used for real-time camera/screen identification. Review the execution plan again after saving.') if collected_realtime.isChecked()
                                       else text('collected_scope', 'When off, camera and screen analysis uses only directly added references. Collected references can be used in images and recorded videos only while collection is effective.'))
                for key, kind in IDENTITY_SWITCHES:
                    item = states[key]
                    name = controls[key].text()
                    if item['pending']:
                        message = text('pending', '{name}: consent is pending. Your saved choice is retained, but the feature cannot run yet.', {'name': name})
                    elif item['blocked_by']:
                        names = ', '.join(controls[k].text() for k in item['blocked_by'])
                        message = text('blocked', '{name}: first check the enabled and consent status of {parents}.', {'name': name, 'parents': names})
                    else:
                        message = text('effective', '{name}: enabled', {'name': name}) if item['effective'] else text('off', '{name}: disabled', {'name': name})
                    state_labels[key].setText(message)
                    reconfirm_buttons[key].setVisible(item['pending'])
                    reconfirm_buttons[key].setEnabled(bool(terms[0] and kind in terms[0]['consents']) and not item['blocked_by'] and controls[key].isChecked())
                remaining = identity_cleanup(status)
                retention_text = identity_retention_text(status, text)
                cleanup_note.setVisible(bool(remaining)); check_cleanup.setVisible(bool(remaining) or bool(retention_text))
                cleanup_note.setText(text('cleanup_pending', 'Some data could not be removed. Check cleanup separately from whether new use is allowed.') if remaining else '')
                retention_note.setText(retention_text); retention_note.setVisible(bool(retention_text))
                if not has_collected_terms and status.get('collected_realtime_enabled') is not True:
                    collected_note.setText(collected_note.text() + _locale.text('native.p2.analysis.task_extensions.8d5cf7e028', fallback='\nThis feature requires separate consent text from the server.'))
            for control in controls.values(): control.toggled.connect(update_checks)
            def loaded_terms(data):
                if dialog not in self._dialogs: return
                terms[0] = server_terms(data['terms'])
                terms_note.setText(_locale.text('native.p2.analysis.task_extensions.306ff2a981', fallback='Server terms version: ') + terms[0]['terms_version'])
                update_checks()
            def unavailable_terms(error):
                if dialog not in self._dialogs: return
                terms[0] = None
                terms_note.setText(_locale.text('native.p2.analysis.task_extensions.f117e173c1', fallback="New features cannot be enabled because the server's consent text could not be verified. Update the server or reconnect. Existing features can still be disabled."))
                update_checks()
            models = status.get('models') or {}
            model_note = QLabel(_locale.text('native.p2.analysis.task_extensions.a5092cefc6', fallback='Face model: ready') if models.get('ready') else _locale.text('native.p2.analysis.task_extensions.39bb599860', fallback='Prepare the face model first. About 39 MB will be downloaded from Hugging Face.'))
            model_note.setWordWrap(True); layout.addWidget(model_note)
            download = QPushButton(_locale.text('native.p2.analysis.task_extensions.ac22406478', fallback='Download face model')); download.setEnabled(not models.get('ready')); layout.addWidget(download)
            feedback = QLabel(_locale.text('native.p2.analysis.task_extensions.e3da3a83e1', fallback='Change the settings before saving.')); feedback.setObjectName('identity-settings-feedback'); feedback.setWordWrap(True); layout.addWidget(feedback)
            def current_for_write():
                if dialog not in self._dialogs or self.photos.state.get('server_instance_id') != bound_sid:
                    feedback.setText(_locale.text('native.p2.analysis.task_extensions.dce034bf33', fallback='The server connection changed. Reopen settings. No request was sent.')); return False
                if not self._writable():
                    feedback.setText(_locale.text('native.p2.analysis.task_extensions.c0d2f4f7b8', fallback='Finish pending requests and resolve unknown outcomes first.')); return False
                return True
            collections = QPushButton(_locale.text('native.p2.analysis.task_extensions.5f9a56bb0c', fallback='Collect and review internet photo candidates')); collections.clicked.connect(self.openCollections); layout.addWidget(collections)
            save = QPushButton(_locale.text('native.face_blur.save', fallback='Save settings')); close = QPushButton(_locale.text('native.llm_connection.close', fallback='Close'))
            row = QHBoxLayout(); row.addWidget(save); row.addWidget(close); layout.addLayout(row); close.clicked.connect(dialog.reject)
            def request_failed(error):
                if dialog not in self._dialogs: return
                stopping_text = identity_stopping_text(error.get('details') or {}, text)
                failure_text = identity_error_text(error, locale=opened_language) if self._definite_refusal() else text('settings_unconfirmed', 'The request could not be confirmed. Reopen settings to check what changed. It will not be sent again automatically.')
                feedback.setText(failure_text + ('\n' + stopping_text if stopping_text else ''))
                check_cleanup.setEnabled(True)
                if error.get('code') == 'settings_conflict':
                    refresh_status(text('settings_conflict', 'Settings changed elsewhere. The latest state has been loaded. Select your changes again.') + ('\n' + stopping_text if stopping_text else ''))
                    return
                if error.get('code') == 'cleanup_incomplete':
                    refresh_status(text('cleanup_pending', 'Some data could not be removed. Check cleanup separately from whether new use is allowed.') + ('\n' + stopping_text if stopping_text else ''))
                    return
                save.setEnabled(not self._uncertain); download.setEnabled(not self._uncertain and not (status.get('models') or {}).get('ready'))
                if error.get('code') == 'consent_required':
                    feedback.setText(_locale.text('native.p2.analysis.task_extensions.112547d6ea', fallback='The server terms changed or consent is required. Review the new text and save again.'))
                    self._request('GET', '/api/v1/identity/terms', loaded_terms, failed=unavailable_terms)
                elif error.get('code') == 'policy_identity_realtime_disabled':
                    feedback.setText(_locale.text('native.p2.analysis.task_extensions.2408e59547', fallback='Real-time identification is off on the server. Reopen settings and enable real-time camera/screen identification first.'))
            def download_models():
                if _inline.question(dialog, _locale.text('native.p2.analysis.task_extensions.ac22406478', fallback='Download face model'), _locale.text('native.p2.analysis.task_extensions.fb9f775ec3', fallback='Download about 39 MB of face models to this server?')) != QMessageBox.StandardButton.Yes or not current_for_write(): return
                download.setEnabled(False)
                def models_ready(data):
                    if dialog in self._dialogs:
                        status['models'] = data['models']; model_note.setText(_locale.text('native.p2.analysis.task_extensions.6ff5bbcf34', fallback='The face model is ready.'))
                    self._identity_refresh()
                self._request('POST', '/api/v1/identity/models', models_ready, {'consent': {'download': True}}, failed=request_failed)
            download.clicked.connect(download_models)
            def apply_status(data, message=None):
                incoming = data['identity']
                new_states = identity_switch_states(incoming)
                identity_settings_revision(incoming); identity_cleanup(incoming); identity_retention(incoming)
                status.clear(); status.update(incoming); states.clear(); states.update(new_states)
                cascaded_choices.clear()
                self._identity(data)
                options = self.photos.state.get('task_options') or {}
                if options.get('identity') and not any(p.get('person_id') == options['identity'] for p in status.get('persons') or []):
                    self.photos.setTaskOptions(json.dumps({**options, 'identity': None}))
                if dialog not in self._dialogs: return
                for key, control in controls.items():
                    blocked = control.blockSignals(True); control.setChecked(states[key]['stored']); control.blockSignals(blocked)
                days.setValue(status.get('retention_days') or 7); blur.setChecked(status.get('blur_target') is True)
                note_text = message or text('saved', 'Settings saved. Review the request and execution plan again.')
                persons_removed = data.get('persons_removed')
                if type(persons_removed) is int and persons_removed >= 0:
                    note_text += '\n' + text('persons_removed', 'Registered people removed: {count}', {'count': persons_removed})
                removed = data.get('collected_removed')
                if isinstance(removed, dict):
                    for key, message_key, fallback in (
                        ('collected_references_removed', 'collected_references_removed', _locale.text('native.identity.collected_references_removed', fallback='Collected references removed: {count}')),
                        ('collected_persons_removed', 'collected_persons_removed', _locale.text('native.identity.collected_persons_removed', fallback='Collected people removed: {count}')),
                        ('collections_removed', 'collections_removed', _locale.text('native.identity.collections_removed', fallback='Collections removed: {count}'))):
                        count = removed.get(key)
                        if type(count) is int and count >= 0:
                            note_text += '\n' + text(message_key, fallback, {'count': count})
                stopping_text = identity_stopping_text(data, text)
                if stopping_text: note_text += '\n' + stopping_text
                if identity_cleanup(status):
                    note_text += '\n' + text('cleanup_pending', 'Some data could not be removed. Check cleanup separately from whether new use is allowed.')
                feedback.setText(note_text); save.setEnabled(not self._uncertain); check_cleanup.setEnabled(True); update_checks()
            def refresh_status(message=None):
                if dialog not in self._dialogs or bound_sid != self.photos.state.get('server_instance_id'): return
                if self._pending: return
                self._request('GET', '/api/v1/identity', lambda data: apply_status(data, message or text('refreshed', 'The latest settings and cleanup status have been checked.')), token=token, private=True)
            check_cleanup.clicked.connect(lambda: refresh_status())
            def send_settings(patch):
                revision = identity_settings_revision(status)
                if revision is not None: patch['expected_settings_revision'] = revision
                save.setEnabled(False); check_cleanup.setEnabled(False)
                for button in reconfirm_buttons.values(): button.setEnabled(False)
                self._request('POST', '/api/v1/identity/settings', apply_status, patch, token=token, private=True, failed=request_failed)
            def reconfirm(key, kind):
                if not current_for_write() or not states[key]['pending'] or states[key]['blocked_by'] or not controls[key].isChecked(): return
                if (any(control.isChecked() != states[k]['stored'] for k, control in controls.items())
                        or days.value() != (status.get('retention_days') or 7) or blur.isChecked() != (status.get('blur_target') is True)):
                    feedback.setText(text('unsaved', 'Save or revert the other changes before reviewing consent again.')); return
                if not terms[0] or kind not in terms[0]['consents']: return
                agreed = self._consent_dialog(dialog, kind, server_terms(terms[0]))
                if agreed is None or not current_for_write(): return
                send_settings({key: True, 'consent': agreed})
            def save_settings():
                if not current_for_write(): return
                patch = {'retention_days': days.value(), 'blur_target': blur.isChecked()}
                consent = {}
                desired_values = {key: control.isChecked() for key, control in controls.items()}
                terms_snapshot = server_terms(terms[0]) if terms[0] else None
                for key, kind in IDENTITY_SWITCHES:
                    desired = desired_values[key]
                    # Unchanged stored intent, including pending consent, is omitted.
                    if desired == states[key]['stored']: continue
                    if desired:
                        if not terms_snapshot or kind not in terms_snapshot['consents']:
                            feedback.setText(_locale.text('native.p2.analysis.task_extensions.1da2902beb', fallback="Enable after reviewing the server's consent text.")); return
                        agreed = self._consent_dialog(dialog, kind, terms_snapshot)
                        if agreed is None or not current_for_write(): return
                        consent.update(agreed)
                    elif key in ('enabled', 'collect_enabled') and not (key == 'collect_enabled' and desired_values['enabled'] is False):
                        message = (_locale.text('native.p2.analysis.task_extensions.496cd3f51a', fallback='All reference faces, features and collection candidates will be deleted. Disable identification?') if key == 'enabled' else _locale.text('native.p2.analysis.task_extensions.63b40399ea', fallback='Internet collection candidates and references/features registered from collections will be deleted. References you supplied directly will remain. Disable collection?'))
                        if _inline.question(dialog, _locale.text('native.p2.analysis.task_extensions.c8377ba300', fallback='Disable identification') if key == 'enabled' else _locale.text('native.p2.analysis.task_extensions.d659d2690a', fallback='Disable internet collection'), message) != QMessageBox.StandardButton.Yes or not current_for_write(): return
                    patch[key] = desired
                if any(controls[key].isChecked() != desired for key, desired in desired_values.items()):
                    feedback.setText(_locale.text('native.p2.analysis.task_extensions.77c0657abb', fallback='Settings changed during consent. Review the updated settings before saving again.')); return
                # Validate only changes; unchanged blocked/pending choices must survive unrelated saves.
                for key, _ in IDENTITY_SWITCHES:
                    if patch.get(key) is True:
                        for parent in IDENTITY_PREREQUISITES.get(key, ()):
                            if not (patch.get(parent) is True or states[parent]['effective'] and desired_values[parent]):
                                feedback.setText(text('prerequisite', 'Check the prerequisite feature and its consent first.')); return
                if not current_for_write(): return
                if consent: patch['consent'] = consent
                send_settings(patch)
            save.clicked.connect(save_settings)
            update_checks(); _inline.present_dialog(dialog, self.parent())
            self._request('GET', '/api/v1/identity/terms', loaded_terms, failed=unavailable_terms)
        self._native_identity(opened)

    @Slot()
    def openFaceBlurSettings(self):
        def opened(token, status):
            policy = face_blur_status(status)
            if policy is None:
                self._error(_locale.text('native.face_blur.unsupported', fallback='The connected server does not provide face blurring settings. Update the server and check again.'), 'face_blur_unsupported')
                return
            identity_settings_revision(status)
            bound_sid = self.photos.state.get('server_instance_id')
            opened_language = _inline.dialog_language(self.parent())
            def text(key, fallback, values=None):
                return _locale.text('native.face_blur.' + key, values, locale=opened_language, fallback=fallback)
            dialog, layout = self._dialog(text('title', 'Face blurring settings'))
            dialog.setObjectName('face-blur-settings-dialog')
            dialog.setProperty('efantas_language', opened_language)
            self._identity({'identity': status})
            def label(value, name=None):
                item = QLabel(value); item.setWordWrap(True); item.setTextFormat(Qt.TextFormat.PlainText)
                if name: item.setObjectName(name)
                layout.addWidget(item)
                return item
            label(text('help', 'Check a category to blur its faces. The identification target is unblurred by default for review. Other categories are blurred by default.'))
            label(text('result_scope', 'These settings apply to result images. They do not send reference face crops or feature vectors externally.'))
            label(text('limits', 'Undetected faces may remain. Preview, the legacy live monitor, original inputs, internal model processing, reference faces and internet collection candidates are not covered. Blurring can make hats or glasses difficult to review.'))
            controls, state_labels, reconfirm_buttons = {}, {}, {}
            for key in FACE_BLUR_CATEGORIES:
                if key in ('app_others', 'out_identity'):
                    heading = label(text('app_group', 'Images displayed in the app') if key == 'app_others' else text('out_group', 'Images sent externally'))
                    font = heading.font(); font.setBold(True); heading.setFont(font)
                control = QCheckBox(text('category.' + key, FACE_BLUR_LABELS[key]))
                control.setObjectName('face-blur-' + key); control.setChecked(policy['categories'][key]['stored_blur'])
                layout.addWidget(control); controls[key] = control
                row = QHBoxLayout()
                current = QLabel(); current.setWordWrap(True); current.setTextFormat(Qt.TextFormat.PlainText)
                current.setObjectName('face-blur-state-' + key)
                reconfirm = QPushButton(text('reconfirm', 'Consent again and disable blurring'))
                reconfirm.setObjectName('face-blur-reconfirm-' + key)
                row.addWidget(current, 1); row.addWidget(reconfirm); layout.addLayout(row)
                state_labels[key] = current; reconfirm_buttons[key] = reconfirm
            label(text('history', 'Identification results use the stricter of the run-time and current settings. Other stored images and outbound use follow current settings. Re-enabling blurring cannot recall images already sent.'))
            model_note = label('', 'face-blur-model-status')
            download = QPushButton(text('download', 'Download face detector (about 0.2 MB)'))
            download.setObjectName('face-blur-download'); layout.addWidget(download)
            feedback = label(text('no_changes', 'Select changes and save. Opening this screen does not change settings or download models.'), 'face-blur-feedback')
            save = QPushButton(text('save', 'Save settings')); save.setObjectName('face-blur-save')
            refresh = QPushButton(text('refresh', 'Check latest status')); refresh.setObjectName('face-blur-refresh')
            close = QPushButton(text('close', 'Close')); close.clicked.connect(dialog.reject)
            row = QHBoxLayout(); row.addWidget(refresh); row.addWidget(save); row.addWidget(close); layout.addLayout(row)
            terms = [None]
            def present():
                return dialog in self._dialogs and bound_sid == self.photos.state.get('server_instance_id')
            def current_write(changes=None):
                permitted = self._writable() or self._face_blur_safety_write('/api/v1/identity/settings', {'face_blur': changes})
                if not present() or not permitted:
                    feedback.setText(text('blocked', 'Check the connection and pending requests. During analysis, only re-enabling blurring is allowed. Stop analysis before disabling it. No request was sent.'))
                    return False
                return True
            def dirty():
                return any(control.isChecked() != policy['categories'][key]['stored_blur'] for key, control in controls.items())
            def update():
                for key, item in policy['categories'].items():
                    state_labels[key].setText(text('pending', 'Consent pending: the stored choice is to disable blurring, but faces remain blurred until you consent again.') if item['pending']
                                              else text('on', 'Current: face blurring on') if item['blur'] else text('off', 'Current: face blurring off'))
                    button = reconfirm_buttons[key]
                    button.setVisible(item['pending'])
                    button.setEnabled(bool(terms[0] and item['consent_key'] in terms[0]['consents']) and not controls[key].isChecked() and not self._pending and not self._uncertain)
                model_note.setText(text('model_ready', 'Face detector: ready') if policy['detector_ready'] else text('model_missing', 'The face detector is missing. Images requiring blurring cannot be displayed or sent.'))
                download.setVisible(not policy['detector_ready']); download.setEnabled(not self._pending and not self._uncertain)
                save.setEnabled(not self._pending and not self._uncertain); refresh.setEnabled(not self._pending)
            def apply_status(data, message):
                if bound_sid != self.photos.state.get('server_instance_id') or not self._available(): return
                incoming = data['identity']; new_policy = face_blur_status(incoming)
                if new_policy is None: raise ValueError(_locale.text('native.p2.analysis.task_extensions.c52c98e304', fallback='Face-blurring status is unavailable.'))
                identity_settings_revision(incoming)
                self._identity(data)
                if not present():
                    self._emit(); return
                status.clear(); status.update(incoming); policy.clear(); policy.update(new_policy)
                for key, control in controls.items():
                    previous = control.blockSignals(True); control.setChecked(policy['categories'][key]['stored_blur']); control.blockSignals(previous)
                feedback.setText(message); update(); self._emit()
            def request_failed(error):
                if not present(): return
                feedback.setText(identity_error_text(error, locale=opened_language) if self._definite_refusal() else text('unconfirmed', 'The result could not be confirmed. Check the latest status. Changes will not be resent automatically.'))
                update()
                if error.get('code') == 'settings_conflict':
                    refresh_status(text('conflict', 'Settings changed elsewhere. Check the latest status and select your changes again.'))
                elif error.get('code') == 'consent_required':
                    terms[0] = None
                    self._request('GET', '/api/v1/identity/terms', loaded_terms, failed=terms_failed)
            def refresh_status(message=None):
                if not present() or self._pending: return
                self._request('GET', '/api/v1/identity', lambda data: apply_status(data, message or text('refreshed', 'The latest face-blurring settings were checked.')), token=token, private=True, failed=request_failed)
            def loaded_terms(data):
                if not present(): return
                terms[0] = server_terms(data['terms']); update()
            def terms_failed(error):
                if not present(): return
                terms[0] = None
                feedback.setText(text('terms_missing', 'Consent text is unavailable, so blurring cannot be newly disabled. You can still re-enable blurring.')); update()
            def send(changes, consent=None):
                if not current_write(changes): return
                body = {'face_blur': changes}
                revision = identity_settings_revision(status)
                if revision is not None: body['expected_settings_revision'] = revision
                if consent: body['consent'] = consent
                save.setEnabled(False); refresh.setEnabled(False); download.setEnabled(False)
                for button in reconfirm_buttons.values(): button.setEnabled(False)
                self._request('POST', '/api/v1/identity/settings', lambda data: apply_status(data, text('saved', 'Face-blurring settings were saved. Images already sent externally are unaffected.')), body, token=token, private=True, failed=request_failed)
            def consent_for(changes):
                required = {}
                for key, blur_value in changes.items():
                    if not blur_value and key in FACE_BLUR_CONSENTS:
                        required.setdefault(FACE_BLUR_CONSENTS[key], []).append(key)
                consent = {}
                snapshot = server_terms(terms[0]) if terms[0] else None
                for kind, keys in required.items():
                    if snapshot is None or kind not in snapshot['consents']:
                        feedback.setText(text('terms_missing', 'Consent text is unavailable, so blurring cannot be newly disabled. You can still re-enable blurring.')); return None
                    scope = text('selected', 'Categories whose blurring will be disabled: {names}', {'names': ', '.join(controls[key].text() for key in keys)})
                    agreed = self._consent_dialog(dialog, kind, snapshot, scope_note=scope)
                    if agreed is None or not current_write(): return None
                    consent.update(agreed)
                return consent
            def save_changes():
                chosen = {key: control.isChecked() for key, control in controls.items()}
                changes = {key: value for key, value in chosen.items() if value != policy['categories'][key]['stored_blur']}
                if not current_write(changes): return
                if not changes:
                    feedback.setText(text('unchanged', 'No settings changed. Consent again to disable blurring for a pending category.')); return
                agreed = consent_for(changes)
                if agreed is None: return
                if any(control.isChecked() != chosen[key] for key, control in controls.items()):
                    feedback.setText(text('changed_during_consent', 'Selections changed during consent. Review your changes again.')); return
                send(changes, agreed)
            def reconfirm(key):
                if not current_write() or not policy['categories'][key]['pending'] or controls[key].isChecked(): return
                if dirty():
                    feedback.setText(text('save_first', 'Save your changes first or restore the original selections.')); return
                chosen = {name: control.isChecked() for name, control in controls.items()}
                agreed = consent_for({key: False})
                if agreed is None or any(control.isChecked() != chosen[name] for name, control in controls.items()): return
                send({key: False}, agreed)
            def download_detector():
                if not current_write(): return
                if dirty():
                    feedback.setText(text('save_first', 'Save your changes first or restore the original selections.')); return
                if _inline.question(dialog, text('download_title', 'Download face detector'), text('download_confirm', 'Download the YuNet face detector (about 0.2 MB) to this analysis server? This does not add the face identification model or enable identification.')) != QMessageBox.StandardButton.Yes or not current_write(): return
                download.setEnabled(False)
                self._request('POST', '/api/v1/identity/models', lambda data: refresh_status(text('downloaded', 'The face detector is ready. The latest status was checked.')), {'consent': {'download': True}, 'only': 'detector'}, token=token, private=True, failed=request_failed)
            for key, button in reconfirm_buttons.items(): button.clicked.connect(lambda _checked=False, key=key: reconfirm(key))
            for control in controls.values(): control.toggled.connect(update)
            save.clicked.connect(save_changes); refresh.clicked.connect(lambda: refresh_status()); download.clicked.connect(download_detector)
            update(); _inline.present_dialog(dialog, self.parent())
            self._request('GET', '/api/v1/identity/terms', loaded_terms, failed=terms_failed)
        self._native_identity(opened)

    def _identity_refresh(self):
        QTimer.singleShot(0, self.refresh)
        callback = getattr(self.photos, 'refreshCapabilities', None)
        if callback: QTimer.singleShot(0, callback)

    @staticmethod
    def _consent_dialog(parent, kind, terms, scope_note=None):
        validated = server_terms(terms)
        item = validated['consents'][kind]
        required_typed = item.get('typed')
        if required_typed and 'typed_confirms' in validated:
            required_typed = validated['typed_confirms'][_inline.dialog_language(parent)]
        dialog = QDialog(parent); dialog.setWindowTitle(item['title']); dialog.resize(700, 720)
        layout = QVBoxLayout(dialog)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); body = QWidget(); lines = QVBoxLayout(body); scroll.setWidget(body); layout.addWidget(scroll)
        def add_line(text, bold=False):
            label = QLabel(text); label.setTextFormat(Qt.TextFormat.PlainText); label.setWordWrap(True)
            if bold:
                font = label.font(); font.setBold(True); label.setFont(font)
            lines.addWidget(label)
        add_line(item['title']); add_line(item['intro'])
        if scope_note: add_line(scope_note, True)
        for text in item['points']: add_line(text)
        for text in item['responsibility']: add_line(text, True)
        if terms.get('legal_review'): add_line(terms['legal_review'])
        language = _inline.dialog_language(parent)
        full_text = bundled_terms(validated, language)
        full_button = QPushButton(_locale.text('native.terms.open_full', locale=language, fallback='Read full Terms'))
        full_button.setObjectName('consent-full-terms'); full_button.setEnabled(full_text is not None)
        lines.addWidget(full_button)
        if full_text is None:
            add_line(_locale.text('native.terms.copy_unavailable', locale=language, fallback="This app has no full copy matching the server's Terms version. The consent wording below is shown exactly as received. Check the latest app or the analysis server's documentation for the full Terms."))
        def show_full():
            if full_text is None: return
            view_dialog = QDialog(dialog)
            view_dialog.setWindowTitle(_locale.text('native.terms.full_title', locale=language, fallback='Full Terms of Use') + ' (' + validated['terms_version'] + ')')
            view_dialog.resize(800, 760)
            full_layout = QVBoxLayout(view_dialog)
            note = QLabel(_locale.text('native.terms.read_only', locale=language, fallback='Read-only document. Opening it does not register consent or enable any feature.'))
            note.setWordWrap(True); full_layout.addWidget(note)
            view = QTextEdit(); view.setReadOnly(True); view.setObjectName('consent-full-terms-text')
            # Plain text cannot load remote images or follow document links.
            view.setPlainText(full_text); full_layout.addWidget(view)
            close = QPushButton(_locale.text('native.terms.close', locale=language, fallback='Close'))
            close.clicked.connect(view_dialog.reject); full_layout.addWidget(close)
            _inline.exec_dialog(view_dialog, dialog)
        full_button.clicked.connect(show_full)
        check = QCheckBox(); check.setObjectName('consent-checkbox'); check.setAccessibleName(item['checkbox'])
        check_text = QLabel(item['checkbox']); check_text.setTextFormat(Qt.TextFormat.PlainText); check_text.setWordWrap(True)
        check_row = QHBoxLayout(); check_row.addWidget(check); check_row.addWidget(check_text, 1); layout.addLayout(check_row)
        typed = QLineEdit(); typed.setObjectName('consent-typed'); typed.setMaxLength(120)
        if required_typed:
            prompt = QLabel(_locale.text('native.terms.typed_prompt', {'phrase': required_typed}, locale=language, fallback='To confirm, type the confirmation phrase shown, {phrase}, in the box below, exactly as shown:'))
            prompt.setObjectName('consent-typed-prompt'); prompt.setTextFormat(Qt.TextFormat.PlainText); prompt.setWordWrap(True); layout.addWidget(prompt); layout.addWidget(typed)
        apply = QPushButton(_locale.text('native.face_blur.agree', locale=language, fallback='Agree and turn off blurring') if kind in ('face_unblur', 'face_unblur_identity_out') else _locale.text('native.terms.agree_and_enable', locale=language, fallback='Agree and turn on'))
        apply.setObjectName('consent-accept'); apply.setEnabled(False)
        cancel = QPushButton(_locale.text('native.terms.cancel', locale=language, fallback='Cancel')); cancel.setObjectName('consent-cancel')
        def typed_value():
            return typed.text().strip() if 'typed_confirms' in validated else typed.text()
        def enable(): apply.setEnabled(check.isChecked() and (not required_typed or typed_value() == required_typed))
        check.toggled.connect(enable); typed.textChanged.connect(enable); apply.clicked.connect(dialog.accept); cancel.clicked.connect(dialog.reject)
        row = QHBoxLayout(); row.addWidget(cancel); row.addWidget(apply); layout.addLayout(row)
        if _inline.exec_dialog(dialog, parent) != QDialog.DialogCode.Accepted or not check.isChecked() or (required_typed and typed_value() != required_typed): return None
        result = {'terms_version': terms['terms_version'], kind: True}
        if required_typed: result['typed'] = typed_value()
        return result

    @Slot()
    def openReferences(self):
        def opened(token, status):
            bound_sid = self.photos.state.get('server_instance_id')
            opened_language = _inline.dialog_language(self.parent())
            def text(key, fallback, values=None):
                return _locale.text('native.identity.' + key, values, locale=opened_language, fallback=fallback)
            dialog, layout = self._dialog(_locale.text('te.identity.references', fallback='Manage reference people'))
            dialog.setProperty('efantas_language', opened_language)
            models = status.get('models')
            model_readiness = models.get('ready') if isinstance(models, dict) and type(models.get('ready')) is bool else None
            # Missing metadata on old servers is unknown; their face query still
            # validates readiness. A blur-only detector does not establish it.
            dialog.setProperty('efantas_reference_models_ready', model_readiness)
            missing_models = identity_error_text({'code': 'model_artifact_missing'}, locale=opened_language)
            note = QLabel(_locale.text('native.p2.analysis.task_extensions.d55d22bf11', fallback='Photos you supplied are distinguished from photos collected online and reviewed. Select the reference faces yourself.\nPhoto inputs registered as references may be deleted from the server. Face crops are discarded by the app when this panel closes.'))
            note.setWordWrap(True); layout.addWidget(note)
            feedback = QLabel(); feedback.setWordWrap(True); feedback.setTextFormat(Qt.TextFormat.PlainText)
            feedback.setObjectName('identity-reference-feedback'); layout.addWidget(feedback)
            if model_readiness is False: feedback.setText(missing_models)
            scroll = QScrollArea(); scroll.setWidgetResizable(True); body = QWidget(); inner = QVBoxLayout(body); scroll.setWidget(body); layout.addWidget(scroll)
            persons = status.get('persons') or []
            for person in persons:
                pid = identifier(person['person_id'])
                card = QWidget(); lines = QVBoxLayout(card)
                card.setObjectName('identity-reference-' + pid)
                title = QLabel(str(person.get('label') or pid) + _locale.text('native.p2.analysis.task_extensions.433f59d065', fallback='\nExpires: ') + str(person.get('expires_at') or _locale.text('native.local_llm.confirmation.license_unknown', fallback='Needs checking'))); title.setTextFormat(Qt.TextFormat.PlainText); lines.addWidget(title)
                for ref in (person.get('references') or [])[:10]:
                    rid = identifier(ref['ref_id'])
                    origin = _locale.text('native.p2.analysis.task_extensions.7301089923', fallback='Collected online') if ref.get('origin') == 'collected' else _locale.text('native.p2.analysis.task_extensions.c6c70d4627', fallback='Supplied directly')
                    info = QLabel(origin + (': ' + str(ref.get('provider')) if ref.get('provider') else '') + _locale.text('native.p2.analysis.task_extensions.553f3a8cd0', fallback='\nSource: ') + str(ref.get('source_note') or _locale.text('native.p2.analysis.task_extensions.72a886e22c', fallback='No note'))); info.setTextFormat(Qt.TextFormat.PlainText); info.setWordWrap(True); lines.addWidget(info)
                    self._source_link(lines, _locale.text('native.p2.analysis.task_extensions.a34cd818dd', fallback='Open source page'), ref.get('source_url'))
                    picture = QLabel(_locale.text('native.p2.analysis.task_extensions.c1dd51072d', fallback='Click to open the face crop.')); lines.addWidget(picture)
                    load = QPushButton(_locale.text('native.p2.analysis.task_extensions.7673483ef0', fallback='Review face crop')); lines.addWidget(load)
                    def show_reference(_=False, pid=pid, rid=rid, picture=picture, load=load):
                        if dialog not in self._dialogs:
                            return
                        load.setEnabled(False)
                        def shown(data):
                            if dialog not in self._dialogs:
                                return
                            buffer = QBuffer(); buffer.setData(QByteArray(data)); buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                            reader = QImageReader(buffer, b'JPEG')
                            if reader.size() != QSize(112, 112):
                                raise ValueError()
                            image = reader.read(); buffer.close()
                            if image.isNull():
                                raise ValueError()
                            pixmap = QPixmap.fromImage(image)
                            picture.setPixmap(pixmap)
                        self._request('GET', f'/api/v1/identity/persons/{pid}/references/{rid}.jpg', shown, token=token, private=True, image=True)
                    load.clicked.connect(show_reference)
                    dialog.finished.connect(lambda *_, picture=picture: picture.clear())
                pick = QPushButton(_locale.text('native.p2.analysis.task_extensions.869f3de2f0', fallback='Create a request for this person')); remove = QPushButton(_locale.text('native.p2.analysis.task_extensions.53aacf735d', fallback='Delete reference person')); add = QPushButton(_locale.text('native.p2.analysis.task_extensions.a7781a48b5', fallback='Add photos to this person'))
                add.setObjectName('identity-reference-add-' + pid)
                remove.setEnabled(self._writable()); add.setEnabled(self._writable() and model_readiness is not False)
                if model_readiness is False: add.setToolTip(missing_models)
                lines.addWidget(pick); lines.addWidget(add); lines.addWidget(remove)
                pick.clicked.connect(lambda _=False, pid=pid: (self.selectIdentity(pid), dialog.accept()))
                add.clicked.connect(lambda _=False, pid=pid: self._reference_add(dialog, token, pid))
                def remove_person(_=False, pid=pid, card=card):
                    if not self._writable() or _inline.question(dialog, _locale.text('native.p2.analysis.task_extensions.53aacf735d', fallback='Delete reference person'), _locale.text('native.p2.analysis.task_extensions.86c1c79d89', fallback='Delete all reference faces and features for this person?')) != QMessageBox.StandardButton.Yes:
                        return
                    if not self._writable() or dialog not in self._dialogs or bound_sid != self.photos.state.get('server_instance_id'):
                        return
                    def current_dialog():
                        return dialog in self._dialogs and bound_sid == self.photos.state.get('server_instance_id')
                    def clear_person():
                        if current_dialog():
                            card.setEnabled(False); card.hide()
                        if (self.photos.state.get('task_options') or {}).get('identity') == pid:
                            self.photos.setTaskOptions(json.dumps({**(self.photos.state.get('task_options') or {}), 'identity': None}))
                    def removed(data):
                        if data.get('removed') != pid:
                            raise ValueError()
                        if bound_sid != self.photos.state.get('server_instance_id'): return
                        clear_person()
                        if current_dialog():
                            stopping = identity_stopping_text(data, text)
                            feedback.setText(text('person_removed', 'The reference person was removed.') + ('\n' + stopping if stopping else ''))
                        self._identity_refresh()
                    def remove_failed(error):
                        if bound_sid != self.photos.state.get('server_instance_id') or not self._available(): return
                        receipt = self.state.get('command') or {}
                        if error.get('code') not in ('cleanup_incomplete', 'person_remove_failed', 'identity_reference_not_found', 'response_unconfirmed') and not (receipt.get('kind') == 'identity.person_remove' and receipt.get('state') == 'failed'):
                            if current_dialog():
                                feedback.setText(identity_error_text(error, locale=opened_language))
                            return
                        self._removal_failure_notice(error, locale=opened_language)
                        stopping = identity_stopping_text(error.get('details') or {}, text)
                        message = text('person_remove_unconfirmed', 'The removal could not be confirmed. Check the latest list. The removal request will not be sent again automatically.')
                        if current_dialog():
                            feedback.setText(message + ('\n' + stopping if stopping else ''))
                        if error.get('code') not in ('cleanup_incomplete', 'person_remove_failed', 'identity_reference_not_found'): return
                        def checked(data):
                            if bound_sid != self.photos.state.get('server_instance_id') or not self._available(): return
                            incoming = data['identity']
                            self._identity(data)
                            present = any(person.get('person_id') == pid for person in incoming.get('persons') or [])
                            if not present:
                                clear_person()
                            self._removal_failure_notice(error, listed=present, identity=incoming, locale=opened_language)
                            if not current_dialog(): return
                            if not present:
                                message = text('person_unlisted', 'This person has been removed from the reference list.')
                                if error.get('code') == 'cleanup_incomplete' or identity_cleanup(incoming):
                                    message += '\n' + text('cleanup_pending', 'Some data could not be removed. Check cleanup separately from whether new use is allowed.')
                                feedback.setText(message + ('\n' + stopping if stopping else ''))
                            else:
                                feedback.setText(text('person_still_listed', 'This person is still in the reference list. Check cleanup and run status.') + ('\n' + stopping if stopping else ''))
                        self._request('GET', '/api/v1/identity', checked, token=token, private=True)
                    self._request('POST', f'/api/v1/identity/persons/{pid}/remove', removed, {}, token=token, private=True, failed=remove_failed)
                remove.clicked.connect(remove_person)
                inner.addWidget(card)
            add_new = QPushButton(_locale.text('native.p2.analysis.task_extensions.c54ab8f633', fallback='Register a new person from the current reference photo')); add_new.setObjectName('identity-reference-add-new')
            add_new.setEnabled(self._writable() and status.get('enabled') is True and model_readiness is not False and bool((self.photos.state.get('reference_input') or {}).get('input_id')))
            if model_readiness is False: add_new.setToolTip(missing_models)
            add_new.clicked.connect(lambda: self._reference_add(dialog, token)); layout.addWidget(add_new)
            collection = QPushButton(_locale.text('native.p2.analysis.task_extensions.5f9a56bb0c', fallback='Collect and review internet photo candidates')); collection.clicked.connect(self.openCollections); layout.addWidget(collection)
            close = QPushButton(_locale.text('native.llm_connection.close', fallback='Close')); close.clicked.connect(dialog.reject); layout.addWidget(close)
            _inline.present_dialog(dialog, self.parent())
        self._native_identity(opened)

    def _reference_add(self, parent, token, person_id=None):
        if parent.property('efantas_reference_models_ready') is False:
            self._error(identity_error_text({'code': 'model_artifact_missing'}, locale=_inline.dialog_language(parent)), 'model_artifact_missing')
            return
        reference = self.photos.state.get('reference_input') or {}
        if reference.get('kind') != 'image' or not self._writable():
            self._error(_locale.text('native.p2.analysis.task_extensions.c03c55f40a', fallback='Select a reference photo first.'), 'reference_required'); return
        input_id = identifier(reference.get('input_id'))
        def found(data):
            if parent not in self._dialogs:
                return
            if data.get('input_id') != input_id or (self.photos.state.get('reference_input') or {}).get('input_id') != input_id:
                raise ValueError()
            faces = data.get('faces') or []
            dialog, layout = self._dialog(_locale.text('native.p2.analysis.task_extensions.3147bb81c9', fallback='Choose a reference face'))
            dialog.setProperty('efantas_language', _inline.dialog_language(parent))
            path = getattr(self.photos, '_reference_path', None)
            if path:
                image_reader = QImageReader(str(path))
                original = image_reader.size()
                if original.isValid() and original.width() * original.height() <= 16000000 and original.width() == (reference.get('probe') or {}).get('width') and original.height() == (reference.get('probe') or {}).get('height'):
                    image_reader.setScaledSize(original.scaled(QSize(650, 400), Qt.AspectRatioMode.KeepAspectRatio))
                    image = image_reader.read()
                    if not image.isNull():
                        preview = ReferenceRegion(QPixmap.fromImage(image), original.width(), original.height(), dialog)
                        preview.face_boxes = faces
                        layout.addWidget(preview)
                        dialog.finished.connect(lambda *_: preview.clear())
            select = QComboBox(); usable = []
            for face in faces:
                idx = face.get('face_index')
                if type(idx) is not int or idx < 0:
                    raise ValueError()
                reason = _locale.text('native.p2.analysis.task_extensions.9a1a616927', fallback='Available for selection') if face.get('usable') is True else (_locale.text('native.p2.analysis.task_extensions.e8998a3bfc', fallback='Cut off at the edge') if face.get('clipped') else _locale.text('native.p2.analysis.task_extensions.4759fed5ea', fallback='Too small or low detection score'))
                select.addItem(str(idx + 1) + _locale.text('native.p2.analysis.task_extensions.53cb516184', fallback=', face ') + str(face.get('px')) + 'px: ' + reason + _locale.text('native.p2.analysis.task_extensions.27d58eb844', fallback=', position ') + str(face.get('bbox')), idx)
                select.model().item(select.count() - 1).setEnabled(face.get('usable') is True)
                if face.get('usable') is True:
                    usable.append(idx)
            if usable:
                select.setCurrentIndex(select.findData(usable[0]))
            form = QFormLayout(); form.addRow(_locale.text('native.p2.analysis.task_extensions.4981282160', fallback='Reference face'), select)
            label = QLineEdit(); source = QTextEdit(); source.setMaximumHeight(140)
            if not person_id:
                form.addRow(_locale.text('native.p2.analysis.task_extensions.3aed84f072', fallback='Label'), label)
            form.addRow(_locale.text('native.p2.analysis.task_extensions.c699df6e9f', fallback='Photo source (required)'), source); layout.addLayout(form)
            note = QLabel(_locale.text('native.p2.analysis.task_extensions.7d648794d2', fallback='Check the face index and coordinates in the original photo. Registration may delete the photo input.')); note.setWordWrap(True); layout.addWidget(note)
            submit = QPushButton(_locale.text('native.p2.analysis.task_extensions.f3d75c1074', fallback='Register this face as a reference')); submit.setEnabled(bool(usable)); layout.addWidget(submit)
            cancel = QPushButton(_locale.text('native.llm_connection.cancel', fallback='Cancel')); cancel.clicked.connect(dialog.reject); layout.addWidget(cancel)
            def add():
                text = source.toPlainText().strip()
                if not self._writable() or len(text) < 3 or len(text) > 1000 or (not person_id and not 1 <= len(label.text().strip()) <= 64) or select.currentData() not in usable or (self.photos.state.get('reference_input') or {}).get('input_id') != input_id:
                    note.setText(_locale.text('native.p2.analysis.task_extensions.60b84d6255', fallback='Review the selected face and photo source again.')); return
                body = {'input_id': input_id, 'source_note': text, 'face_index': select.currentData()}
                if person_id:
                    body['person_id'] = person_id
                else:
                    body['label'] = label.text().strip()
                submit.setEnabled(False)
                def registered(data):
                    pid = identifier(data['person']['person_id'])
                    if person_id and pid != person_id:
                        raise ValueError()
                    if data.get('input_removed') is True:
                        self.photos.clearReference()
                    self.photos.setTaskOptions(json.dumps({**(self.photos.state.get('task_options') or {}), 'identity': pid, 'example': None}))
                    if dialog in self._dialogs:
                        dialog.accept()
                    if parent in self._dialogs:
                        parent.accept()
                    self._identity_refresh()
                self._request('POST', '/api/v1/identity/persons', registered, body, token=token, private=True)
            submit.clicked.connect(add); _inline.present_dialog(dialog, self.parent())
        def failed(error):
            if parent not in self._dialogs: return
            message = identity_error_text(error, locale=_inline.dialog_language(parent))
            feedback = parent.findChild(QLabel, 'identity-reference-feedback')
            if feedback is not None: feedback.setText(message)
            if error.get('code') == 'model_artifact_missing':
                parent.setProperty('efantas_reference_models_ready', False)
                for button in parent.findChildren(QPushButton):
                    if button.objectName().startswith('identity-reference-add-'):
                        button.setEnabled(False); button.setToolTip(message)
        self._request('GET', '/api/v1/identity/faces?' + urlencode({'input_id': input_id}), found, token=token, private=True, failed=failed)

    @Slot(str)
    def selectIdentity(self, person_id):
        try:
            identifier(person_id)
            status = self.state.get('identity') or {}
            if not status.get('enabled') or not any(p['person_id'] == person_id for p in status.get('persons', [])):
                raise ValueError()
        except ValueError:
            self._error(_locale.text('native.p2.analysis.task_extensions.ef831079e8', fallback='Choose an available reference person again.'), 'identity_unavailable'); return
        self.photos.setTaskOptions(json.dumps({**(self.photos.state.get('task_options') or {}), 'identity': person_id, 'example': None}))

    @staticmethod
    def _source_link(layout, title, url):
        if not isinstance(url, str) or len(url) > 4096: return
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password: return
        text = QLabel(url); text.setTextFormat(Qt.TextFormat.PlainText); text.setWordWrap(True); layout.addWidget(text)
        button = QPushButton(title); button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url))); layout.addWidget(button)

    @Slot()
    def openCollections(self):
        # Everything in this window, including search query and source links,
        # is native-only. Nothing is stored in state or renderer context.
        def opened(token, identity):
            dialog, layout = self._dialog(_locale.text('te.collection.title', fallback='Find person reference photos online'))
            opened_language = _inline.dialog_language(self.parent())
            dialog.setProperty('efantas_language', opened_language)
            dialog.resize(980, 850)
            note = QLabel(_locale.text('native.p2.analysis.task_extensions.9ad8cadf45', fallback="Collect candidates for one person at a time. The query is sent to the selected external providers and recorded in this server's audit log.\nCandidates may include different people with the same name. A wrong selection can identify the wrong person. A similarity recommendation does not confirm identity.\nCandidates are not references yet. Approve only photos and faces you have reviewed yourself. Other candidates are deleted on approval."))
            note.setTextFormat(Qt.TextFormat.PlainText); note.setWordWrap(True); layout.addWidget(note)
            info_note = QLabel(_locale.text('native.p2.analysis.task_extensions.6b18f9043d', fallback='Checking collection settings and providers.')); info_note.setWordWrap(True); layout.addWidget(info_note)
            provider_box = QWidget(); providers_layout = QVBoxLayout(provider_box)
            provider_scroll = QScrollArea(); provider_scroll.setWidgetResizable(True); provider_scroll.setMaximumHeight(160); provider_scroll.setWidget(provider_box); layout.addWidget(provider_scroll)
            exclusion = QLabel(); exclusion.setTextFormat(Qt.TextFormat.PlainText); exclusion.setWordWrap(True)
            exclusions_details = QScrollArea(); exclusions_details.setWidgetResizable(True); exclusions_details.setMaximumHeight(100); exclusions_details.setWidget(exclusion); layout.addWidget(exclusions_details)
            form = QFormLayout(); layout.addLayout(form)
            query = QLineEdit(); query.setMaxLength(80); query.setObjectName('collection-query'); form.addRow(_locale.text('native.p2.analysis.task_extensions.501e805c9c', fallback="Person's name or search query"), query)
            urls = QTextEdit(); urls.setObjectName('collection-urls'); urls.setMaximumHeight(75); urls.setPlaceholderText(_locale.text('native.p2.analysis.task_extensions.cf0ac9ba4c', fallback='Enter one image URL per line. URLs are sent when you select supplied URLs.')); form.addRow(_locale.text('native.p2.analysis.task_extensions.bac183bdb7', fallback='Image URLs (optional)'), urls)
            destination = QComboBox(); destination.setObjectName('collection-person'); destination.addItem(_locale.text('native.p2.analysis.task_extensions.72913c617b', fallback='Register as a new reference person'), None)
            for person in identity.get('persons') or []:
                destination.addItem(str(person.get('label') or person['person_id']), identifier(person['person_id']))
            form.addRow(_locale.text('native.p2.analysis.task_extensions.a9707ed3fc', fallback='Reference person to register'), destination)
            label = QLineEdit(); label.setMaxLength(64); label.setObjectName('collection-label'); form.addRow(_locale.text('native.p2.analysis.task_extensions.67f438ec5d', fallback="New reference person's label (required)"), label)
            destination.currentIndexChanged.connect(lambda: label.setEnabled(destination.currentData() is None))
            start = QPushButton(_locale.text('native.p2.analysis.task_extensions.e9713486ad', fallback='Collect candidates from selected providers')); start.setObjectName('collection-start'); start.setEnabled(False)
            settings = QPushButton(_locale.text('native.p2.analysis.task_extensions.a32fd34c22', fallback='Open collection settings')); settings.clicked.connect(self.openIdentitySettings)
            row = QHBoxLayout(); row.addWidget(start); row.addWidget(settings); layout.addLayout(row)
            listed = QComboBox(); listed.setObjectName('collection-list'); load_list = QPushButton(_locale.text('native.p2.analysis.task_extensions.d88ee643df', fallback='Refresh settings and collections')); view = QPushButton(_locale.text('native.p2.analysis.task_extensions.2bb2d631b2', fallback='Review selected collection'))
            row = QHBoxLayout(); row.addWidget(listed, 1); row.addWidget(load_list); row.addWidget(view); layout.addLayout(row)
            progress = QLabel(_locale.text('native.p2.analysis.task_extensions.c874e4c7a0', fallback='Collect candidates or select an existing collection.')); progress.setObjectName('collection-progress'); progress.setTextFormat(Qt.TextFormat.PlainText); progress.setWordWrap(True); layout.addWidget(progress)
            scroll = QScrollArea(); scroll.setWidgetResizable(True); grid_widget = QWidget(); grid = QGridLayout(grid_widget); scroll.setWidget(grid_widget); layout.addWidget(scroll, 1)
            previous = QPushButton(_locale.text('analysis.confirmation.previous', fallback='Previous candidates')); next_page = QPushButton(_locale.text('analysis.confirmation.next', fallback='Next candidates')); page_note = QLabel()
            row = QHBoxLayout(); row.addWidget(previous); row.addWidget(page_note); row.addWidget(next_page); layout.addLayout(row)
            confirm = QPushButton(_locale.text('native.p2.analysis.task_extensions.6d2fa46ac1', fallback='Register selected faces as references')); confirm.setObjectName('collection-confirm'); confirm.setEnabled(False)
            discard = QPushButton(_locale.text('native.p2.analysis.task_extensions.ad9e9845e3', fallback='Discard all candidates in this collection')); discard.setObjectName('collection-discard'); discard.setEnabled(False)
            close = QPushButton(_locale.text('native.llm_connection.close', fallback='Close')); close.clicked.connect(dialog.reject)
            row = QHBoxLayout(); row.addWidget(confirm); row.addWidget(discard); row.addWidget(close); layout.addLayout(row)
            private = {'info': None, 'providers': {}, 'collection': None, 'selected': {}, 'page': 0, 'images': [],
                       'status_key': (identity.get('enabled'), identity.get('collect_enabled')), 'refresh_info': False}
            timer = QTimer(dialog); timer.setInterval(1800)
            def present(): return dialog in self._dialogs and self._admin_eligible()
            def writable(): return present() and self._writable()
            def feedback(error):
                if not present(): return
                code = error.get('code')
                progress.setText(_locale.text('native.p2.analysis.task_extensions.4d7dc98cc9', fallback='The response could not be verified. Check the collections and reference people for the outcome. The request will not be resent automatically.') if self._uncertain else _locale.text('native.p2.analysis.task_extensions.a892121b1a', fallback='The collection request could not be completed. Check the settings, candidate status and limits.'))
                if code == 'collection_not_found':
                    private.update(collection=None, selected={}); timer.stop(); clear_grid()
                buttons()
            def buttons():
                current = private['collection'] or {}
                available = writable()
                start.setEnabled(available and bool((private['info'] or {}).get('enabled')) and bool((private['info'] or {}).get('identity_enabled')) and current.get('state') != 'running')
                try:
                    collection_selection(current.get('candidates') or [], private['selected']); valid_selection = True
                except ValueError:
                    valid_selection = False
                confirm.setEnabled(available and current.get('state') == 'ready' and valid_selection)
                discard.setEnabled(available and bool(current.get('collection_id')))
                view.setEnabled(present() and not self._pending and bool(listed.currentData()))
                load_list.setEnabled(present() and not self._pending)
            def clear_grid():
                for canvas in private['images']: canvas.clear()
                private['images'] = []
                while grid.count():
                    item = grid.takeAt(0)
                    if item.widget(): item.widget().deleteLater()
            def render_candidates():
                clear_grid()
                current = private['collection'] or {}; cid = current.get('collection_id')
                rows = (current.get('candidates') or [])[:80]
                page = private['page']; page_rows = rows[page * 8:(page + 1) * 8]
                previous.setEnabled(page > 0); next_page.setEnabled((page + 1) * 8 < len(rows)); page_note.setText(str(page + 1) + ' / ' + str(max(1, (len(rows) + 7) // 8)) + _locale.text('native.p2.analysis.task_extensions.a56c423f45', fallback=' pages, manually selected photos: ') + str(len(private['selected'])) + _locale.text('native.p2.analysis.task_extensions.2dfdb43438', fallback=' photos'))
                for index, candidate in enumerate(page_rows):
                    cand = identifier(candidate['candidate_id']); card = QWidget(); lines = QVBoxLayout(card)
                    title = QLabel(str(candidate.get('title') or cand)); title.setTextFormat(Qt.TextFormat.PlainText); title.setWordWrap(True); lines.addWidget(title)
                    source = QLabel(_locale.text('native.p2.analysis.task_extensions.96731155b6', fallback='Provider: ') + str(candidate.get('provider') or '') + _locale.text('native.p2.analysis.task_extensions.a9265c72e7', fallback='\nSite: ') + str(candidate.get('source_host') or '') + _locale.text('native.p2.analysis.task_extensions.73e9be13b8', fallback='\nLicense: ') + str(candidate.get('license') or _locale.text('native.p2.analysis.task_extensions.b03f3ffdee', fallback='Unknown')) + _locale.text('native.p2.analysis.task_extensions.9640228ced', fallback='\nUploader: ') + str(candidate.get('creator') or _locale.text('native.p2.analysis.task_extensions.b03f3ffdee', fallback='Unknown')) + _locale.text('native.p2.analysis.task_extensions.04b7b9d9bd', fallback='\nOriginal size: ') + str(candidate.get('width')) + ' × ' + str(candidate.get('height')))
                    source.setTextFormat(Qt.TextFormat.PlainText); source.setWordWrap(True); lines.addWidget(source)
                    self._source_link(lines, _locale.text('native.p2.analysis.task_extensions.973636d324', fallback='Open original page'), candidate.get('page_url'))
                    self._source_link(lines, _locale.text('native.p2.analysis.task_extensions.6b16471197', fallback='Open original image URL'), candidate.get('image_url'))
                    preview = ReferenceRegion(QPixmap(), 1, 1, dialog); preview.setMinimumSize(260, 190); lines.addWidget(preview); private['images'].append(preview)
                    load = QPushButton(_locale.text('native.p2.analysis.task_extensions.8858e78d21', fallback='Review candidate photo')); load.setObjectName('candidate-image-' + cand); lines.addWidget(load)
                    check = QCheckBox(_locale.text('native.p2.analysis.task_extensions.8048850728', fallback='Select this photo as a reference')); check.setObjectName('candidate-select-' + cand); check.setEnabled(False); lines.addWidget(check)
                    faces = QComboBox(); faces.setObjectName('candidate-face-' + cand); faces.addItem(_locale.text('native.p2.analysis.task_extensions.10623c0fc3', fallback='Select the reference face yourself'), None)
                    usable = []
                    for face in candidate.get('faces') or []:
                        fi = face.get('face_index')
                        if type(fi) is not int or fi < 0: raise ValueError()
                        allowed = face.get('usable') is True
                        summary = str(fi + 1) + _locale.text('native.p2.analysis.task_extensions.54a0136573', fallback=', face: ') + (_locale.text('native.p2.analysis.task_extensions.9a1a616927', fallback='Available for selection') if allowed else _locale.text('native.p2.analysis.task_extensions.94238f856f', fallback='Unavailable')) + ', ' + str(face.get('px')) + 'px'
                        if face.get('support') is not None: summary += _locale.text('native.p2.analysis.task_extensions.49ffe85ba0', fallback=', similar photos: ') + str(face['support']) + _locale.text('native.p2.analysis.task_extensions.2dfdb43438', fallback=' photos')
                        if face.get('in_main_group'): summary += _locale.text('native.p2.analysis.task_extensions.1a33521aa1', fallback=', main group')
                        if face.get('similarity_to_person') is not None: summary += _locale.text('native.p2.analysis.task_extensions.72819856cc', fallback=', similarity to existing reference: ') + str(face['similarity_to_person'])
                        faces.addItem(summary, fi); faces.model().item(faces.count() - 1).setEnabled(allowed)
                        if allowed: usable.append(fi)
                    lines.addWidget(faces)
                    recommendation = candidate.get('suggested_face_index')
                    hint = QLabel((_locale.text('native.p2.analysis.task_extensions.f0f01402db', fallback='Recommendation: ') + str(recommendation + 1) + _locale.text('native.p2.analysis.task_extensions.06fb1c4874', fallback='. Review and select the face yourself.') if type(recommendation) is int else _locale.text('native.p2.analysis.task_extensions.ea819d4ed5', fallback='No recommended face')) + (_locale.text('native.p2.analysis.task_extensions.a87a2de15c', fallback='\nSimilar copies: ') + str(candidate['near_duplicate_of']) if candidate.get('near_duplicate_of') else ''))
                    hint.setWordWrap(True); lines.addWidget(hint)
                    if cand in private['selected']: faces.setCurrentIndex(max(0, faces.findData(private['selected'][cand])))
                    def select_face(_=None, cand=cand, check=check, faces=faces):
                        if check.isChecked(): private['selected'][cand] = faces.currentData()
                        else: private['selected'].pop(cand, None)
                        page_note.setText(str(private['page'] + 1) + _locale.text('native.p2.analysis.task_extensions.a56c423f45', fallback=' pages, manually selected photos: ') + str(len(private['selected'])) + _locale.text('native.p2.analysis.task_extensions.2dfdb43438', fallback=' photos')); buttons()
                    check.toggled.connect(select_face); faces.currentIndexChanged.connect(select_face)
                    def show_image(_=False, cand=cand, preview=preview, load=load, check=check, candidate=candidate, usable=usable):
                        if not present() or (private['collection'] or {}).get('collection_id') != cid: return
                        load.setEnabled(False)
                        def shown(raw):
                            if not present() or preview not in private['images'] or (private['collection'] or {}).get('collection_id') != cid: return
                            buffer = QBuffer(); buffer.setData(QByteArray(raw)); buffer.open(QIODevice.OpenModeFlag.ReadOnly); reader = QImageReader(buffer, b'JPEG'); size = reader.size()
                            if not size.isValid() or size.width() > 640 or size.height() > 640: raise ValueError()
                            advertised = candidate.get('thumb_size')
                            if isinstance(advertised, list) and len(advertised) == 2 and advertised != [size.width(), size.height()]: raise ValueError()
                            image = reader.read(); buffer.close()
                            if image.isNull(): raise ValueError()
                            preview.image = QPixmap.fromImage(image); preview.source_width = size.width(); preview.source_height = size.height(); preview.face_boxes = candidate.get('faces') or []; preview.update()
                            check.setEnabled(bool(usable)); check.setChecked(cand in private['selected']); buttons()
                        self._request('GET', f'/api/v1/identity/collections/{cid}/candidates/{cand}.jpg', shown, token=token, private=True, image=True, failed=feedback)
                    load.clicked.connect(show_image); grid.addWidget(card, index // 2, index % 2)
                buttons()
            def loaded_collection(data):
                if not present(): return
                value = data['collection']; cid = identifier(value['collection_id'])
                old = private['collection'] or {}
                if old.get('collection_id') != cid: private.update(selected={}, page=0)
                if value.get('state') not in ('running', 'ready', 'failed'): raise ValueError()
                private['collection'] = value
                stats = '\n'.join(str(provider) + _locale.text('native.p2.analysis.task_extensions.2d4b8c0e9d', fallback=': found ') + str(counts.get('found', 0)) + _locale.text('native.p2.analysis.task_extensions.b84e9effcf', fallback=', retrieved: ') + str(counts.get('fetched', 0)) + _locale.text('native.p2.analysis.task_extensions.e848db03c1', fallback=', with faces: ') + str(counts.get('with_face', 0)) + (_locale.text('native.p2.analysis.task_extensions.ae550f8e13', fallback=', error: ') + str(counts['error']) if counts.get('error') else '') for provider, counts in (value.get('progress') or {}).items())
                state_text = {'running': _locale.text('native.p2.analysis.task_extensions.7444785acc', fallback='Collecting candidates.'), 'ready': _locale.text('native.p2.analysis.task_extensions.02a381dc5c', fallback='Open and review each photo, then select one face to use.'), 'failed': _locale.text('native.p2.analysis.task_extensions.61a35e3702', fallback='Collection did not finish. Check the error and provider status.')}[value['state']]
                progress.setText(str(value.get('query') or '') + ': ' + state_text + '\n' + stats + _locale.text('native.p2.analysis.task_extensions.67d21b9360', fallback='\nExpiry time: ') + str(value.get('expires_at') or _locale.text('native.local_llm.confirmation.license_unknown', fallback='Needs checking')) + _locale.text('native.p2.analysis.task_extensions.c990a548b5', fallback='\nCandidates: ') + str(value.get('candidate_count', 0)) + _locale.text('native.p2.analysis.task_extensions.6cd024e4cd', fallback=' photos, recommended: ') + str(value.get('suggested_count', 0)) + _locale.text('native.p2.analysis.task_extensions.2dfdb43438', fallback=' photos'))
                if value['state'] == 'running': timer.start()
                else: timer.stop()
                render_candidates()
            def poll():
                if not present(): timer.stop(); return
                current = private['collection'] or {}
                if self._pending or not current.get('collection_id'): return
                self._request('GET', '/api/v1/identity/collections/' + identifier(current['collection_id']), loaded_collection, token=token, private=True, failed=feedback)
            timer.timeout.connect(poll)
            def listed_collections(data):
                if not present(): return
                previous_id = listed.currentData(); listed.clear(); listed.addItem(_locale.text('native.p2.analysis.task_extensions.33b03dd1d0', fallback='Select collection'), None)
                for item in data.get('collections') or []:
                    listed.addItem(str(item.get('query') or '') + ': ' + str(item.get('state') or '') + _locale.text('native.p2.analysis.task_extensions.cc39148330', fallback=', expires: ') + str(item.get('expires_at') or ''), identifier(item['collection_id']))
                if previous_id: listed.setCurrentIndex(max(0, listed.findData(previous_id)))
                buttons()
            def get_list():
                if present() and not self._pending: self._request('GET', '/api/v1/identity/collections', listed_collections, token=token, private=True, failed=feedback)
            def view_collection():
                cid = listed.currentData()
                if present() and not self._pending and cid: self._request('GET', '/api/v1/identity/collections/' + identifier(cid), loaded_collection, token=token, private=True, failed=feedback)
            view.clicked.connect(view_collection); listed.currentIndexChanged.connect(buttons)
            def change_page(offset):
                private['page'] += offset; render_candidates()
            previous.clicked.connect(lambda: change_page(-1)); next_page.clicked.connect(lambda: change_page(1))
            def loaded_info(data):
                if not present(): return
                private['info'] = data
                private['refresh_info'] = False
                checked_providers = {p for p, check in private['providers'].items() if check.isChecked()}
                private['providers'].clear()
                while providers_layout.count():
                    item = providers_layout.takeAt(0)
                    if item.widget(): item.widget().deleteLater()
                limits = data.get('limits') or {}
                left = max(0, (limits.get('daily_collections') or 0) - (limits.get('collections_last_24h') or 0))
                info_note.setText((_locale.text('native.p2.analysis.task_extensions.e6d74338ae', fallback='Internet collection enabled') if data.get('enabled') else _locale.text('native.p2.analysis.task_extensions.6caea09ead', fallback='Internet collection disabled: enable it separately in identification settings.')) + _locale.text('native.p2.analysis.task_extensions.95d0b45790', fallback='\n24-hour limit: ') + str(limits.get('daily_collections')) + _locale.text('native.p2.analysis.task_extensions.3c8f60ffd0', fallback=' requests; ') + str(left) + _locale.text('native.p2.analysis.task_extensions.d997cdae93', fallback=' requests left; maximum candidates: ') + str(limits.get('max_candidates')) + _locale.text('native.p2.analysis.task_extensions.009680ce9d', fallback=' photos; unselected candidates: ') + str(limits.get('candidate_ttl_hours')) + _locale.text('native.p2.analysis.task_extensions.11b4e6647d', fallback=' hours before deletion.'))
                info_note.setToolTip(str(data.get('policy') or ''))
                for item in data.get('providers') or []:
                    provider = identifier(item['provider']); check = QCheckBox(str(item.get('name') or provider) + ': ' + (_locale.text('setup.state.ready', fallback='Ready') if item.get('ready') else _locale.text('te.library.needs_setup', fallback='Setup needed')) + _locale.text('native.p2.analysis.task_extensions.75ecf82d1e', fallback=', maximum: ') + str(item.get('max')) + _locale.text('native.p2.analysis.task_extensions.2dfdb43438', fallback=' photos'))
                    check.setObjectName('collection-provider-' + provider); check.setEnabled(item.get('ready') is True); check.setChecked(provider in checked_providers and item.get('ready') is True); providers_layout.addWidget(check); private['providers'][provider] = check
                    details = QLabel(str(item.get('note') or '') + (_locale.text('native.p2.analysis.task_extensions.f5c06e1a62', fallback='\nRequired settings: ') + str(item['needs']) if item.get('needs') else '') + (_locale.text('native.p2.analysis.task_extensions.b8e5eb387b', fallback='\nBefore checking the actual response') if item.get('verified') is False else '')); details.setTextFormat(Qt.TextFormat.PlainText); details.setWordWrap(True); providers_layout.addWidget(details)
                exclusion.setText(_locale.text('native.p2.analysis.task_extensions.4560f39316', fallback='Unsupported providers and reasons\n') + '\n'.join(str(item.get('name')) + ': ' + str(item.get('why')) for item in data.get('not_included') or []))
                buttons(); QTimer.singleShot(0, get_list)
            def get_info():
                if present() and not self._pending:
                    private['refresh_info'] = False
                    self._request('GET', '/api/v1/identity/collect', loaded_info, private=True, failed=feedback)
            load_list.clicked.connect(get_info)
            def start_collection():
                if not writable(): return
                try: body = collection_start_body(query.text(), [p for p, check in private['providers'].items() if check.isChecked()], urls.toPlainText().splitlines(), private['info'] or {}, destination.currentData())
                except ValueError as error: progress.setText(str(error)); return
                if _inline.question(dialog, _locale.text('native.p2.analysis.task_extensions.a23ea352d0', fallback='Start candidate collection'), _locale.text('native.p2.analysis.task_extensions.42cc04e5ee', fallback='Send the query to the providers you selected to retrieve candidate photos? Each collection covers one person and the query is recorded in the audit log.')) != QMessageBox.StandardButton.Yes: return
                self._request('POST', '/api/v1/identity/collections', loaded_collection, body, token=token, private=True, failed=feedback)
            start.clicked.connect(start_collection)
            def confirm_collection():
                current = private['collection'] or {}
                if not writable() or current.get('state') != 'ready': return
                try:
                    selected = collection_selection(current.get('candidates') or [], private['selected'])
                    target = destination.currentData()
                    if target:
                        original = next(p for p in identity.get('persons') or [] if p['person_id'] == target)
                        if len(original.get('references') or []) + len(selected) > 10: raise ValueError(_locale.text('native.p2.analysis.task_extensions.4b6ce21ee3', fallback='A person can have up to 10 reference photos.'))
                        body = {'select': selected, 'person_id': identifier(target)}
                    else:
                        if not 1 <= len(label.text().strip()) <= 64: raise ValueError(_locale.text('native.p2.analysis.task_extensions.c25ebcaad1', fallback='Enter a label for the new reference person.'))
                        body = {'select': selected, 'label': label.text().strip()}
                except (ValueError, StopIteration) as error: progress.setText(str(error) or _locale.text('native.p2.analysis.task_extensions.6432f22aa2', fallback='Choose the reference person again.')); return
                if _inline.question(dialog, _locale.text('native.p2.analysis.task_extensions.c294f43738', fallback='Register selected reference faces'), _locale.text('native.identity.confirm_selected', {'count': len(selected)}, locale=opened_language, fallback='Have you checked that all {count} selected faces are the same person? After registration, deletion of the remaining collection candidates will be attempted.')) != QMessageBox.StandardButton.Yes: return
                cid = identifier(current['collection_id'])
                def confirmed(data):
                    pid = identifier(data['person']['person_id'])
                    if type(data.get('collection_removed')) is not bool or data.get('selected') != len(selected) or (body.get('person_id') and body['person_id'] != pid): raise ValueError()
                    if present():
                        timer.stop(); clear_grid(); private.update(collection=None, selected={})
                    identity['persons'] = [p for p in identity.get('persons') or [] if p.get('person_id') != pid] + [data['person']]
                    self.photos.setTaskOptions(json.dumps({**(self.photos.state.get('task_options') or {}), 'identity': pid, 'example': None}))
                    if present():
                        progress.setText(_locale.text('native.identity.collection_registered', locale=opened_language, fallback='The selected faces were registered and removed from the collection list. Check cleanup for any remaining data, then review the request and plan.') if data['collection_removed']
                                         else _locale.text('native.identity.collection_remaining', locale=opened_language, fallback='The selected faces were registered as references. Some collection data remains for cleanup. Check cleanup instead of registering them again.'))
                        buttons()
                    self._identity_refresh(); QTimer.singleShot(100, get_list)
                self._request('POST', '/api/v1/identity/collections/' + cid + '/confirm', confirmed, body, token=token, private=True, failed=feedback)
            confirm.clicked.connect(confirm_collection)
            def discard_collection():
                cid = (private['collection'] or {}).get('collection_id')
                if not writable() or not cid or _inline.question(dialog, _locale.text('native.p2.analysis.task_extensions.c56897707a', fallback='Discard collection candidates'), _locale.text('native.p2.analysis.task_extensions.9b51a08eab', fallback='Delete all candidates in this collection? This cannot be undone.')) != QMessageBox.StandardButton.Yes: return
                def discarded(data):
                    if data.get('discarded') != cid: raise ValueError()
                    if present():
                        timer.stop(); clear_grid(); private.update(collection=None, selected={})
                    if present():
                        progress.setText(_locale.text('native.identity.discard_remaining', locale=opened_language, fallback='Removed from the collection list, but some data still needs cleanup.') if data.get('removal_incomplete') is True else _locale.text('native.p2.analysis.task_extensions.f05b47210c', fallback='Collection candidates were deleted.'))
                        buttons()
                    QTimer.singleShot(0, get_list)
                self._request('POST', '/api/v1/identity/collections/' + identifier(cid) + '/discard', discarded, {}, token=token, private=True, failed=feedback)
            discard.clicked.connect(discard_collection)
            def finished(*_):
                timer.stop(); clear_grid(); private['selected'].clear(); private['providers'].clear(); private['collection'] = private['info'] = None
                query.clear(); urls.clear(); label.clear()
                identity.clear()
                try: self.stateChanged.disconnect(state_update)
                except (RuntimeError, TypeError): pass
            dialog.finished.connect(finished)
            def state_update(*_):
                if not present(): return
                buttons()
                latest = self.state.get('identity') or {}
                key = (latest.get('enabled'), latest.get('collect_enabled'))
                if key != private['status_key']:
                    private['status_key'] = key; private['refresh_info'] = True
                if private['refresh_info'] and not self._pending:
                    QTimer.singleShot(0, get_info)
            self.stateChanged.connect(state_update)
            _inline.present_dialog(dialog, self.parent()); get_info()
        self._native_identity(opened)

    @Slot()
    def openAudit(self):
        def loaded(data, authorized=False):
            dialog, layout = self._dialog(_locale.text('native.p2.analysis.task_extensions.9c471f1c09', fallback='Identification audit log'))
            private, rows = audit_copy(data, allow_private=authorized and self._admin_eligible())
            note = QLabel(_locale.text('native.p2.analysis.task_extensions.81dd1bbdc4', fallback='Audit logging is always on. Collection queries and processing details appear only in this app panel after administrator-token verification; they are not sent to the LLM or renderer app state.') if private else _locale.text('native.p2.analysis.task_extensions.dedc3c2ae3', fallback='Queries can be reviewed in the administrator panel. This response does not display queries or photo sources.')); note.setWordWrap(True); layout.addWidget(note)
            view = QTextEdit(); view.setReadOnly(True)
            view.setObjectName('identity-audit-records')
            view.setPlainText('\n\n'.join(str(row.get('at') or '') + ': ' + str(row.get('event') or '') + '\n' + json.dumps({k:v for k,v in row.items() if k not in ('at','event')}, ensure_ascii=False) for row in rows[:100]))
            layout.addWidget(view); close = QPushButton(_locale.text('native.llm_connection.close', fallback='Close')); close.clicked.connect(dialog.reject); layout.addWidget(close); _inline.present_dialog(dialog, self.parent())
        if self.allow_write and self._admin_eligible():
            self._native_identity(lambda token, _: self._request('GET', '/api/v1/identity/audit?limit=100', lambda data: loaded(data, True), token=token, private=True))
        elif self._available() and not self._pending:
            self._request('GET', '/api/v1/identity/audit?limit=100', loaded, private=True)

    @Slot()
    def acknowledgeUncertain(self):
        # This acknowledges a manual inspection, never resends an action.
        if self._available() and not self._pending and not self._command_timer.isActive():
            try:
                self._clear_command()
            except OSError:
                self._error(_locale.text('native.p2.analysis.task_extensions.d40ef3ecc7', fallback='Previous command records could not be cleared.'), 'journal_unavailable')
                return
            self.state['command'] = None
            self.state['message'] = _locale.text('native.p2.analysis.task_extensions.645da06c8e', fallback='You confirmed the outcome yourself. The previous request was not resent.')
            self._emit()

    def blocker(self):
        if self._pending or self._processes or self._command_timer.isActive():
            return _locale.text('native.p2.analysis.task_extensions.2b1bcfefa0', fallback='A model or identification request is being processed.')
        if self._uncertain:
            return _locale.text('native.p2.analysis.task_extensions.0bbec57a05', fallback='First verify the outcome of the model or identification request whose response was not received.')
        if self._dialogs:
            return _locale.text('native.p2.analysis.task_extensions.650236115c', fallback='Close the model or identification settings panel before changing the connection.')
        return ''

    def close(self):
        self._closed = True
        self._command_timer.stop()
        for reply in list(self._pending):
            reply.abort()
        self._pending.clear()
        for dialog in list(self._dialogs):
            dialog.reject()
        self._dialogs.clear()
        for process in list(self._processes):
            process.kill()

    @Slot()
    def openReferenceRegion(self):
        path = getattr(self.photos, '_reference_path', None)
        reference = self.photos.state.get('reference_input') or {}
        if not self._writable() or not path or reference.get('kind') != 'image':
            self._error(_locale.text('native.p2.analysis.task_extensions.b2ce94c15f', fallback='Drag to select a region in a reference image chosen on this PC. For captured references, enter coordinates under advanced options.'), 'reference_preview_unavailable')
            return
        reader = QImageReader(str(path))
        size = reader.size()
        if not size.isValid() or size.width() * size.height() > 16000000 or size.width() != (reference.get('probe') or {}).get('width') or size.height() != (reference.get('probe') or {}).get('height'):
            self._error(_locale.text('native.p2.analysis.task_extensions.fa1b0d3de9', fallback='The reference image has changed since registration. Select it again.'), 'reference_changed')
            return
        reader.setScaledSize(size.scaled(QSize(1000, 650), Qt.AspectRatioMode.KeepAspectRatio))
        picture = reader.read()
        if picture.isNull():
            self._error(_locale.text('native.p2.analysis.task_extensions.40e853d41b', fallback='The reference image could not be displayed.'), 'reference_preview_unavailable')
            return
        dialog, layout = self._dialog(_locale.text('native.p2.analysis.task_extensions.2c1a024a03', fallback='Select reference region'))
        note = QLabel(_locale.text('native.p2.analysis.task_extensions.cf83f94cd6', fallback='Drag around the object to find. Each side must be at least 16 pixels.'))
        note.setWordWrap(True); layout.addWidget(note)
        canvas = ReferenceRegion(QPixmap.fromImage(picture), size.width(), size.height(), dialog)
        layout.addWidget(canvas)
        use = QPushButton(_locale.text('native.p2.analysis.task_extensions.78b216d5b9', fallback='Use this region as a reference')); layout.addWidget(use)
        cancel = QPushButton(_locale.text('native.llm_connection.cancel', fallback='Cancel')); cancel.clicked.connect(dialog.reject); layout.addWidget(cancel)
        input_id = reference['input_id']
        def selected():
            box = canvas.selection()
            if not box or box[2] - box[0] < 16 or box[3] - box[1] < 16:
                note.setText(_locale.text('native.p2.analysis.task_extensions.e92400ce92', fallback='Select the region again. Each side must be at least 16 pixels.')); return
            if not self._writable() or (self.photos.state.get('reference_input') or {}).get('input_id') != input_id:
                note.setText(_locale.text('native.p2.analysis.task_extensions.055acb83f6', fallback='The reference input changed. Select it again.')); return
            self.photos.setTaskOptions(json.dumps({**(self.photos.state.get('task_options') or {}), 'example': input_id + '#' + ','.join(map(str, box)), 'identity': None}))
            dialog.accept()
        use.clicked.connect(selected)
        dialog.finished.connect(lambda *_: canvas.clear())
        _inline.present_dialog(dialog, self.parent())


class ReferenceRegion(QWidget):
    """Scaled local image; drag coordinates map back to the registered pixels."""
    def __init__(self, image, width, height, parent=None):
        super().__init__(parent)
        self.image, self.source_width, self.source_height = image, width, height
        self.start = self.end = None
        self.face_boxes = []
        self.setMinimumSize(250, 220)

    def image_rect(self):
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(), size.height())

    def paintEvent(self, event):
        if self.image.isNull():
            return
        painter = QPainter(self)
        painter.drawPixmap(self.image_rect().toRect(), self.image)
        rect = self.image_rect()
        for face in self.face_boxes:
            box = face.get('bbox') or []
            if len(box) != 4:
                continue
            x1, y1, x2, y2 = box
            target = QRectF(rect.left() + x1 / self.source_width * rect.width(), rect.top() + y1 / self.source_height * rect.height(), (x2 - x1) / self.source_width * rect.width(), (y2 - y1) / self.source_height * rect.height())
            painter.setPen(QPen(Qt.GlobalColor.green if face.get('usable') else Qt.GlobalColor.red, 2))
            painter.drawRect(target)
            painter.drawText(target.topLeft(), str(face.get('face_index', 0) + 1))
        if self.start is not None and self.end is not None:
            painter.setPen(QPen(Qt.GlobalColor.cyan, 2))
            painter.drawRect(QRectF(self.start, self.end).normalized().intersected(self.image_rect()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.image_rect().contains(event.position()):
            self.start = self.end = event.position(); self.update()

    def mouseMoveEvent(self, event):
        if self.start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.end = event.position(); self.update()

    def mouseReleaseEvent(self, event):
        if self.start is not None:
            self.end = event.position(); self.update()

    def selection(self):
        if self.start is None or self.end is None:
            return None
        rect = self.image_rect()
        selected = QRectF(self.start, self.end).normalized().intersected(rect)
        if selected.isEmpty():
            return None
        return [max(0, round((selected.left() - rect.left()) / rect.width() * self.source_width)),
                max(0, round((selected.top() - rect.top()) / rect.height() * self.source_height)),
                min(self.source_width, round((selected.right() - rect.left()) / rect.width() * self.source_width)),
                min(self.source_height, round((selected.bottom() - rect.top()) / rect.height() * self.source_height))]

    def clear(self):
        self.image = QPixmap(); self.start = self.end = None; self.face_boxes = []; self.update()
