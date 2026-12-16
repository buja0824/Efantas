"""App-owned, asynchronous client for the common photo/video Task/Plan/Run API.

No inference, shell commands, credentials, downloads, or backend imports live here.
A confirmed plan and an explicit start are separate actions. Unanswered execution
commands are journalled before transmission and never automatically re-posted.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4
from time import monotonic

from PySide6.QtCore import QByteArray, QBuffer, QFile, QIODevice, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImageReader
from PySide6.QtNetwork import QHttpMultiPart, QHttpPart, QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QFileDialog, QMessageBox

def _local_module(name):
    # The native host loads bundled modules by file, without a package context.
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('efantas_photo_' + name, Path(__file__).with_name(name + '.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api_origin = _local_module('read_api').api_origin
TaskDocumentReader = _local_module('task_documents').TaskDocumentReader
AppCapture = _local_module('app_capture').AppCapture
_confirmation = _local_module('confirmation')
ConfirmationClient = _confirmation.ConfirmationClient
image_blur_metadata = _confirmation.image_blur_metadata
checked_blur_note = _confirmation.checked_blur_note
_app_locale = _local_module('app_locale')
app_language = _app_locale.language


def _ui(key, fallback, values=None):
    return _app_locale.text('analysis.native.' + key, values, fallback=fallback)

API_VERSION = 'efantas.api/v0'
ACTIVE = frozenset(('queued', 'preparing', 'running', 'cancelling'))
LLM_PROFILES = ('auto', 'local', 'external')
MAX_IMAGE_BYTES = 50 * 1024 * 1024
MAX_VIDEO_UPLOAD_BYTES = 512 * 1024 * 1024
IMAGE_EXTENSIONS = frozenset(('.jpg', '.jpeg', '.png', '.bmp', '.webp'))
VIDEO_EXTENSIONS = frozenset(('.mp4', '.webm', '.mkv', '.avi', '.mov', '.ogv', '.m4v'))
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z')
OBJECT_NOUN = re.compile(r'[a-z][a-z -]{0,40}\Z')
CAMERA_STREAM = re.compile(r'stream:[A-Za-z0-9_-]{1,32}\Z')
IMPROVEMENT_OPTIONS = ('vlm_verify', 'user_review')
IMPROVEMENT_STATES = ('running', 'succeeded', 'failed', 'interrupted')
QUOTE_ID = re.compile(r'[0-9a-f]{64}\Z')
CLARIFICATION_ID = re.compile(r'clar_[0-9a-f]{24}\Z')
OPTION_ID = re.compile(r'opt_[0-9a-f]{12}\Z')


def clarification_choices(capabilities, clarification):
    """Only a declared v1 contract and complete response IDs permit ID replies."""
    source = capabilities.get('interpretation') if isinstance(capabilities, dict) else None
    declaration = source.get('clarification') if isinstance(source, dict) else None
    if (not isinstance(declaration, dict) or type(declaration.get('version')) is not int
            or declaration['version'] != 1 or declaration.get('choices') is not True
            or not isinstance(clarification, dict)
            or not isinstance(clarification.get('clarification_id'), str)
            or not CLARIFICATION_ID.fullmatch(clarification['clarification_id'])):
        return None
    choices = clarification.get('choices')
    if not isinstance(choices, list):
        return None
    seen = set()
    for choice in choices:
        if (not isinstance(choice, dict) or not isinstance(choice.get('option_id'), str)
                or not OPTION_ID.fullmatch(choice['option_id']) or choice['option_id'] in seen
                or not isinstance(choice.get('label'), str) or not choice['label'].strip()):
            return None
        seen.add(choice['option_id'])
    return choices


def _id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError(_ui('error.id_format', 'The server sent an ID in an unexpected format.'))
    return value


def run_labels(value, runs):
    """Read bounded display labels beside immutable run records, never as task data."""
    if not isinstance(value, dict) or len(value) > 50:
        return {}
    known, out = {run['run_id']: run for run in runs}, {}
    for rid, row in value.items():
        if rid not in known or not isinstance(row, dict) or type(row.get('private')) is not bool:
            continue
        request, items = row.get('request'), row.get('inputs')
        if request is not None and (not isinstance(request, str) or len(request) > 200):
            continue
        if not isinstance(items, list) or len(items) > 4:
            continue
        inputs, seen, valid = [], set(), True
        for item in items:
            if not isinstance(item, dict):
                valid = False; break
            iid, name, kind = item.get('input_id'), item.get('name'), item.get('kind')
            if (not isinstance(iid, str) or iid not in known[rid]['input_ids'] or iid in seen
                    or kind not in ('image', 'video', 'camera', 'screen')
                    or name is not None and (not isinstance(name, str) or len(name) > 120)):
                valid = False; break
            seen.add(iid)
            # File names are display text, never paths to read. Keep only the basename.
            name = name.replace('\\', '/').rsplit('/', 1)[-1] if name else None
            inputs.append({'input_id': iid, 'name': name, 'kind': kind})
        if valid:
            action = row.get('action')
            out[rid] = {'request': None if row['private'] else request, 'private': row['private'],
                        'action': action if action in ('count', 'find', 'track') else None, 'inputs': inputs}
    return out


def _attribute_task(input_id, form, capabilities):
    """Use the server's advertised vocabulary exactly; never guess aliases.

    This builds a draft, not a capability or accuracy verdict. The server still
    validates the task and decides readiness when the user requests a plan.
    """
    if set(form) - {'kind', 'target', 'action', 'conditions', 'object_noun', 'domain', 'scope', 'selection', 'example', 'identity'}:
        raise ValueError(_ui('form.unknown_fields', 'The form has unsupported fields. Check the attribute form again.'))
    target, action = form.get('target'), form.get('action')
    if target not in ('person', 'vehicle', 'object') or action not in ('find', 'count'):
        raise ValueError(_ui('form.target_action', 'Choose a person, vehicle or object, and whether to find or count.'))
    noun = form.get('object_noun')
    if target == 'object':
        if not isinstance(noun, str) or not OBJECT_NOUN.fullmatch(noun) or noun in ('person', 'vehicle', 'car', 'truck', 'bus', 'motorcycle'):
            raise ValueError(_ui('form.object_name', "Enter the object's English name, for example tumbler or cup. For people and vehicles, choose that target instead."))
        models = capabilities.get('models') if isinstance(capabilities, dict) else None
        models = models if isinstance(models, list) else []
        declared = any(isinstance(m, dict) and (
            (m.get('block') == 'detect' and noun in (m.get('concepts') or [])) or
            (m.get('block') == 'detect.open' and isinstance(m.get('open_vocabulary'), dict)
             and m['open_vocabulary'].get('language') == 'en'
             and m['open_vocabulary'].get('pattern') == '^[a-z][a-z \\-]{0,40}$')) for m in models)
        if not declared:
            raise ValueError(_ui('form.object_unsupported', "The server offers no way to detect this object. Check the server's capability list again."))
    elif 'object_noun' in form:
        raise ValueError(_ui('form.object_name_only', 'Enter an object name only when Object is selected.'))
    attributes = capabilities.get('attributes') if isinstance(capabilities, dict) else None
    targets = attributes.get('targets') if isinstance(attributes, dict) else None
    vocabulary = targets.get(target) if isinstance(targets, dict) else None
    if form.get('domain') and form['domain'] != (attributes or {}).get('domain'):
        domains = (attributes or {}).get('other_domains', {})
        domain = domains.get(form['domain']) if isinstance(domains, dict) else None
        vocabulary = (domain or {}).get('targets', {}).get(target)
    operators = attributes.get('operators') if isinstance(attributes, dict) else None
    if not isinstance(vocabulary, dict) or not isinstance(operators, list):
        raise ValueError(_ui('form.no_attributes', 'This server does not provide an attribute list. Update the server or describe the request in a sentence.'))
    rows = form.get('conditions')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
        raise ValueError(_ui('form.condition_count', 'You can add 1 to 32 attribute conditions.'))
    conditions, descriptions = [], []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {'attribute', 'operator', 'value'}:
            raise ValueError(_ui('form.condition_fields', 'Check the attribute, comparison and value of condition {index}.', {'index': index}))
        attribute, operator, value = row['attribute'], row['operator'], row['value']
        if not isinstance(attribute, str) or attribute not in vocabulary:
            raise ValueError(_ui('form.attribute_unknown', "Attribute {index} is not in the current server's list. It was not replaced with a different meaning.", {'index': index}))
        values = vocabulary[attribute]
        if not isinstance(value, str) or not isinstance(values, list) or value not in values:
            raise ValueError(_ui('form.value_unknown', "Value {index} is not in that attribute's list. It was not replaced with a different meaning.", {'index': index}))
        if operator not in ('equals', 'not_equals') or operator not in operators:
            raise ValueError(_ui('form.operator_unknown', "Choose the comparison for condition {index} from the server's list.", {'index': index}))
        conditions.append({'condition_id': f'attr_{index}', 'role_id': target, 'kind': 'attribute',
                           'attribute': attribute, 'operator': operator, 'value': value})
        descriptions.append(f'{attribute} {"=" if operator == "equals" else "≠"} {value}')
    target_name = {'person': _app_locale.legacy_text('c187.native.photo_tasks.389e7564ae25'), 'vehicle': _app_locale.legacy_text('c187.native.photo_tasks.02cb09e20c94'), 'object': noun}.get(target)
    task = {'spec_version': 'efantas.task/v0', 'task_id': 'app_' + uuid4().hex,
            'request': (f"{_app_locale.legacy_text('c187.native.photo_tasks.876e71426dff')}{target_name}"
                        + (_app_locale.legacy_text('c187.native.photo_tasks.272920aa0b8e') if action == 'count' else _app_locale.legacy_text('c187.native.photo_tasks.b4872e8bb0ca'))
                        + ', '.join(descriptions)),
            'action': action, 'inputs': [{'input_id': _id(input_id), 'kind': 'image'}],
            'roles': [{'role_id': target, 'concept': noun if target == 'object' else target}], 'conditions': conditions,
            'match': {'semantics': 'strict', 'expr': {'op': 'all', 'args': [
                {'op': 'condition', 'condition_id': condition['condition_id']} for condition in conditions]}},
            'output': {'kind': 'answer', 'evidence': ['boxes', 'crop'], 'role_id': target}}
    if action == 'count':
        task['aggregate'] = {'kind': 'count', 'of': target, 'scope': 'frame'}
    return task


def _video_task(input_id, form, capabilities, *, input_kind='video'):
    if set(form) - {'kind', 'target', 'action', 'scope', 'selection', 'example', 'identity'}:
        raise ValueError(_ui('form.video_fields', 'Check the fields of the video request.'))
    noun, action = form.get('target'), form.get('action', 'count')
    if not isinstance(noun, str) or not OBJECT_NOUN.fullmatch(noun) or action not in ('find', 'count', 'track'):
        raise ValueError(_ui('form.video_target', 'Enter the English name of the target in the video, and choose whether to find it or count distinct tracks.'))
    models = capabilities.get('models', []) if isinstance(capabilities, dict) else []
    declared = any(isinstance(model, dict) and (
        model.get('block') == 'detect' and noun in (model.get('concepts') or []) or
        model.get('block') == 'detect.open' and isinstance(model.get('open_vocabulary'), dict)
        and model['open_vocabulary'].get('language') == 'en'
        and model['open_vocabulary'].get('pattern') == '^[a-z][a-z \\-]{0,40}$') for model in models)
    if not declared or input_kind not in (capabilities or {}).get('inputs', {}).get('kinds', []):
        raise ValueError(_ui('form.video_unsupported', "The server offers no way to detect this target in video. Check the server's capability list."))
    role = 'target'
    task = {'spec_version': 'efantas.task/v0', 'task_id': 'app_' + uuid4().hex,
            'request': f"{_app_locale.legacy_text('c187.native.photo_tasks.7900b8eb8f2e')}{noun}" + (_app_locale.legacy_text('c187.native.photo_tasks.4a775df773eb') if action == 'count' else _app_locale.legacy_text('c187.native.photo_tasks.bda72e7b48a0')),
            'action': action, 'inputs': [{'input_id': _id(input_id), 'kind': 'video'}],
            'roles': [{'role_id': role, 'concept': noun}], 'conditions': [],
            'output': {'kind': 'answer', 'evidence': ['boxes'], 'role_id': role}}
    if action == 'count':
        task['aggregate'] = {'kind': 'count', 'of': role, 'scope': form.get('scope', 'unique_tracks')}
    return task


def _make_task(input_id, form, capabilities=None, *, input_kind='image'):
    """Small explicit forms; the server owns interpretation and semantics."""
    kind = form.get('kind')
    if input_kind in ('video', 'camera', 'screen'):
        if input_kind not in (capabilities or {}).get('inputs', {}).get('kinds', []):
            raise ValueError(_ui('form.input_kind_unsupported', 'The server does not support this input type.'))
        if kind == 'video':
            task = _video_task(input_id, form, capabilities, input_kind=input_kind)
        elif kind in ('attributes', 'plate', 'people', 'reading'):
            task = _make_task(input_id, form, capabilities, input_kind='image')
        else:
            raise ValueError(_ui('form.video_form', 'Choose a supported video request form.'))
        task['inputs'][0]['kind'] = input_kind
        task['request'] = task['request'].replace(_app_locale.legacy_text('c187.native.photo_tasks.bdc317ce908b'), _app_locale.legacy_text('c187.native.photo_tasks.8eac30aeda96') if input_kind == 'video' else _app_locale.legacy_text('c187.native.photo_tasks.d121c22cd042'))
        if input_kind in ('camera', 'screen'):
            task['request'] = task['request'].replace(_app_locale.legacy_text('c187.native.photo_tasks.8eac30aeda96'), _app_locale.legacy_text('c187.native.photo_tasks.d121c22cd042'))
        if task['action'] == 'count':
            scope = form.get('scope', 'unique_tracks')
            allowed = ('frame', 'unique_tracks', 'appearances') if input_kind in ('camera', 'screen') else ('unique_tracks', 'appearances')
            if scope not in allowed or scope not in (capabilities or {}).get('actions', {}).get('count', {}).get('scopes', ['unique_tracks']):
                raise ValueError(_ui('form.video_scope', 'Choose a video counting scope that the server offers.'))
            task['aggregate']['scope'] = scope
            if scope == 'frame':
                task['request'] = task['request'].replace(_app_locale.legacy_text('c187.native.photo_tasks.d121c22cd042'), _app_locale.legacy_text('c187.native.photo_tasks.d568a4b56c42')).replace(_app_locale.legacy_text('c187.native.photo_tasks.c1fb685a59b3'), _app_locale.legacy_text('c187.native.photo_tasks.31781e434960'))
                if _app_locale.legacy_text('c187.native.photo_tasks.d568a4b56c42') not in task['request']:
                    task['request'] = _app_locale.legacy_text('c187.native.photo_tasks.858333a943a2') + task['request']
        if kind == 'reading' and (input_kind == 'video' or form.get('scope', 'frame') != 'frame'):
            raise ValueError(_ui('form.reading_scope', 'Text reading works on an image or on the current frame of a live input.'))
        if kind == 'reading':
            task['request'] = task['request'].replace(_app_locale.legacy_text('c187.native.photo_tasks.d121c22cd042'), _app_locale.legacy_text('c187.native.photo_tasks.d568a4b56c42'))
        if task['action'] == 'track' and not isinstance((capabilities or {}).get('actions', {}).get('track'), dict):
            raise ValueError(_ui('form.track_unsupported', 'The server does not offer tracking.'))
        return task
    if input_kind != 'image' or kind == 'video':
        raise ValueError(_ui('form.kind_mismatch', 'The request form does not match the selected file type.'))
    if kind == 'attributes':
        return _attribute_task(input_id, form, capabilities)
    if kind == 'reading':
        reading = (capabilities or {}).get('reading')
        if (set(form) - {'kind', 'scope'} or form.get('scope', 'frame') != 'frame' or not isinstance(reading, dict)
                or not isinstance(reading.get('what'), str) or not isinstance(reading.get('shapes'), list)):
            raise ValueError(_ui('form.reading_unsupported', 'Available only when the server reports text reading support.'))
        return {'spec_version': 'efantas.task/v0', 'task_id': 'app_' + uuid4().hex,
                'request': _app_locale.legacy_text('c187.native.photo_tasks.ab9e3581d1db'), 'action': 'find',
                'inputs': [{'input_id': _id(input_id), 'kind': 'image'}],
                'roles': [{'role_id': 'text', 'concept': 'text'}], 'conditions': [],
                'output': {'kind': 'answer', 'evidence': ['boxes', 'text'], 'role_id': 'text'}}
    action = form.get('action', 'count' if kind == 'people' else 'find')
    if kind == 'objects':
        noun = form.get('target', 'anything')
        if noun != 'anything' or action != 'find' or not isinstance((capabilities or {}).get('capture'), dict):
            raise ValueError(_ui('form.objects_scope', 'Choose to find all objects in the captured image.'))
        return {'spec_version': 'efantas.task/v0', 'task_id': 'app_' + uuid4().hex,
                'request': _app_locale.legacy_text('c187.native.photo_tasks.bb66148bd715'), 'action': 'find',
                'inputs': [{'input_id': _id(input_id), 'kind': 'image'}], 'roles': [{'role_id': 'thing', 'concept': 'anything'}],
                'conditions': [], 'output': {'kind': 'answer', 'evidence': ['boxes'], 'role_id': 'thing'}}
    if kind not in ('people', 'plate') or action not in ('find', 'count'):
        raise ValueError(_ui('form.people_or_plate', 'Choose a people count or a license plate condition.'))
    role = 'person' if kind == 'people' else 'car'
    task = {'spec_version': 'efantas.task/v0', 'task_id': 'app_' + uuid4().hex,
            'request': _app_locale.legacy_text('c187.native.photo_tasks.d95acc4c2be5'), 'action': 'count' if kind == 'people' else action,
            'inputs': [{'input_id': _id(input_id), 'kind': 'image'}],
            'roles': [{'role_id': role, 'concept': 'person' if kind == 'people' else 'vehicle'}],
            'conditions': [], 'output': {'kind': 'answer', 'evidence': ['boxes'], 'role_id': role}}
    if kind == 'plate':
        value, operator = form.get('text', '').strip(), form.get('operator', 'contains')
        if not value or len(value) > 128 or operator not in ('contains', 'equals'):
            raise ValueError(_ui('form.plate_text', 'Enter the plate text to find and how to compare it.'))
        task['request'] = f"{_app_locale.legacy_text('c187.native.photo_tasks.ce4e93569c19')}{value}{_app_locale.legacy_text('c187.native.photo_tasks.d6a096278e0f')}" if operator == 'equals' else f"{_app_locale.legacy_text('c187.native.photo_tasks.f6bbb6169975')}{value}{_app_locale.legacy_text('c187.native.photo_tasks.f7e11505c3c7')}"
        task['request'] += _app_locale.legacy_text('c187.native.photo_tasks.00edcabd6934') if action == 'count' else _app_locale.legacy_text('c187.native.photo_tasks.bda72e7b48a0')
        task['roles'].append({'role_id': 'plate', 'concept': 'license plate', 'parent_role_id': 'car'})
        task['conditions'] = [{'condition_id': 'plate_text', 'role_id': 'plate', 'kind': 'text',
                               'operator': operator, 'value': value}]
        task['match'] = {'semantics': 'strict', 'expr': {'op': 'condition', 'condition_id': 'plate_text'}}
        task['output']['evidence'] = ['boxes', 'crop', 'text']
    if task['action'] == 'count':
        task['aggregate'] = {'kind': 'count', 'of': role, 'scope': 'frame'}
    return task


def make_task(input_id, form, capabilities=None, *, input_kind='image'):
    """Localize the saved form description without changing the explicit spec."""
    task = _make_task(input_id, form, capabilities, input_kind=input_kind)
    # The server's form path consumes roles/conditions/aggregate, not this
    # descriptive sentence. Never rewrite a loaded task.
    scenes = {'image': 'this photo', 'video': 'this video',
              'camera': 'this live input', 'screen': 'this live input'}
    scope = (task.get('aggregate') or {}).get('scope')
    scene_key = input_kind
    if (scope == 'frame' or form.get('kind') == 'reading') and input_kind in ('camera', 'screen'):
        scene_key = 'frame'
        scenes['frame'] = 'the current frame'
    scene = _ui('form.description.scene.' + scene_key, scenes[scene_key])
    role = next(row for row in task['roles'] if row['role_id'] == task['output']['role_id'])
    concept = role['concept']
    targets = {'person': 'people', 'vehicle': 'vehicles',
               'anything': 'all objects known to the detector'}
    target = (_ui('form.description.target.' + concept, targets[concept]) if concept in targets
              else _ui('form.description.target.other', 'objects of type "{target}"', {'target': concept}))
    conditions = []
    for row in task['conditions']:
        if row['kind'] == 'text':
            comparison = 'equals' if row['operator'] == 'equals' else 'contains'
            comparison = _ui('form.description.plate.' + comparison,
                             'license plate text equals' if comparison == 'equals' else 'license plate text contains')
            conditions.append(comparison + ' ' + json.dumps(row['value'], ensure_ascii=False))
        elif row['kind'] == 'attribute':
            comparison = '=' if row['operator'] == 'equals' else '!='
            conditions.append(f"{row['attribute']} {comparison} {row['value']}")
    action = 'read' if concept == 'text' else task['action']
    if action == 'count':
        action += '.' + (scope or 'frame')
    sentences = {'read': 'Read the visible text in {scene}', 'count.frame': 'Count {target} in {scene}', 'count.unique_tracks': 'Count distinct tracks of {target} in {scene}', 'count.appearances': 'Count appearances of {target} in {scene}', 'track': 'Track {target} in {scene}', 'find': 'Find {target} in {scene}'}
    sentence = _ui('form.description.' + action, sentences[action], {'scene': scene, 'target': target})
    if conditions:
        sentence += _ui('form.description.conditions', ' matching all conditions: {conditions}',
                        {'conditions': '; '.join(conditions)})
    task['request'] = sentence + '.'
    return task


def camera_stream_items(capabilities, sources):
    """Accept only explicitly advertised, listed camera-node identifiers."""
    cap = (capabilities or {}).get('sessions') or {}
    support = cap.get('camera_streams') or {}
    if not isinstance(support, dict) or support.get('supported') is not True:
        return []
    streams = (sources or {}).get('streams')
    if streams is None:
        return []
    if not isinstance(streams, dict) or type(streams.get('available')) is not bool:
        raise ValueError(_ui('session.streams_invalid', 'The camera-node input list could not be verified. Refresh the input list.'))
    items = streams.get('items')
    if not isinstance(items, list) or len(items) > 100:
        raise ValueError(_ui('session.streams_invalid', 'The camera-node input list could not be verified. Refresh the input list.'))
    seen = set()
    for row in items:
        source_id = row.get('source_id') if isinstance(row, dict) else None
        if (not isinstance(source_id, str) or not CAMERA_STREAM.fullmatch(source_id)
                or source_id in seen or row.get('name') != source_id[7:] or type(row.get('in_use')) is not bool):
            raise ValueError(_ui('session.streams_invalid', 'The camera-node input list could not be verified. Refresh the input list.'))
        seen.add(source_id)
    return items if streams['available'] else []


def interpretation_profiles(capabilities):
    """The server's explicit declaration owns provider support and readiness."""
    raw = capabilities.get('interpretation') if isinstance(capabilities, dict) else None
    if raw is None:
        return {'declared': False, 'profiles': ['auto'], 'available': {'auto': True}}
    if (not isinstance(raw, dict) or not isinstance(raw.get('profiles'), list)
            or not raw['profiles'] or not all(isinstance(p, str) for p in raw['profiles'])
            or not isinstance(raw.get('available'), dict)):
        return {'declared': True, 'profiles': [], 'available': {}}
    profiles = [p for p in LLM_PROFILES if p in raw['profiles'] and (not raw.get('sample') or p == 'auto')]
    available = {p: raw['available'].get(p) is True if p != 'auto' else raw['available'].get(p) is not False
                 for p in profiles}
    return {'declared': True, 'profiles': profiles, 'available': available}


def improvement_body(body, targets=None, *, legacy=False):
    """Only the two advertised, explicitly chosen improvement commands exist."""
    if not isinstance(body, dict) or set(body) - {'option_id', 'consent', 'labels', 'command_id', 'expected_quote_id', 'expected_server_instance_id'}:
        raise ValueError(_ui('improvement.body_invalid', 'Check the review method and your selections again.'))
    option = body.get('option_id')
    if option not in IMPROVEMENT_OPTIONS:
        raise ValueError(_ui('improvement.option_unsupported', 'Choose a supported review method.'))
    if 'command_id' in body:
        _id(body['command_id'])
    if 'expected_server_instance_id' in body:
        _id(body['expected_server_instance_id'])
    if 'expected_quote_id' in body and (not isinstance(body['expected_quote_id'], str) or not QUOTE_ID.fullmatch(body['expected_quote_id'])):
        raise ValueError(_ui('improvement.quote_id', 'Check the quote ID again.'))
    if option == 'vlm_verify':
        consent = body.get('consent')
        if not isinstance(consent, dict) or set(consent) != {'external_send'} or consent['external_send'] is not True or 'labels' in body:
            raise ValueError(_ui('improvement.external_consent', 'To review again, agree to send the target images and questions to the external provider.'))
        if not legacy and 'expected_quote_id' not in body:
            raise ValueError(_ui('improvement.quote_consent', 'Check the current quote, then agree to the external transfer.'))
    else:
        labels = body.get('labels')
        if 'consent' in body or not isinstance(labels, list) or not 1 <= len(labels) <= 128:
            raise ValueError(_ui('improvement.labels_count', 'Choose at least one condition to check yourself. Up to 128 can be saved at once.'))
        seen = set()
        for row in labels:
            if not isinstance(row, dict) or set(row) != {'object_id', 'condition_id', 'answer'} or row.get('answer') not in ('yes', 'no'):
                raise ValueError(_ui('improvement.label_answer', 'Choose yes or no for each target and condition.'))
            key = (_id(row.get('object_id')), _id(row.get('condition_id')))
            if key in seen or targets is not None and key not in targets:
                raise ValueError(_ui('improvement.label_duplicate', 'A condition cannot be saved twice, and conditions outside the current run cannot be saved.'))
            seen.add(key)
    return body


class PhotoTasks(QObject):
    stateChanged = Signal(str)
    languageDiagnosticsChanged = Signal(str)

    def __init__(self, api_client, data_dir, parent=None, *, allow_search=False, mutation_guard=None, any_write_allowed=None):
        super().__init__(parent)
        self.api_client = api_client
        self.origin = api_origin(api_client.origin) if api_client else ''
        self.identity = str(getattr(api_client, 'identity', self.origin))
        self.allow_search = bool(allow_search)
        # Display metadata only. Individual mutation guards retain their own
        # immutable permission; a stop-only connection cannot start analysis.
        self.any_write_allowed = bool(allow_search) if any_write_allowed is None else bool(any_write_allowed or allow_search)
        self.mutation_guard = mutation_guard
        self.reader = TaskDocumentReader()
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self._closed = False
        # Presentation diagnostics have their own lifetime and ordering. They are
        # never part of Task/Plan/Run state, command journals or consent bindings.
        self._language_generation = 0
        self._language_sequence = 0
        self._language_accepted = 0
        self._language_capabilities_accepted = 0
        self._language_server_id = None
        self._language_connection_status = None
        self._language_diagnostics = {'version': 1, 'revision': 0,
                                      'response_language': None, 'server_languages': None}
        self._language_context = self._language_binding()[:-1]
        connection_signal = getattr(api_client, 'connectionChanged', None)
        if connection_signal is not None:
            connection_signal.connect(self._language_connection_changed)
        self._watched = False
        self._epoch = 0
        self._requests = {}
        self._posting = set()
        self._approval = None
        self._command = None
        self._journal_error = False
        self._journal = Path(data_dir) / ('photo-command-' + hashlib.sha256(self.identity.encode()).hexdigest()[:24] + '.json')
        self._receipt_file = self._journal.with_name(self._journal.stem.replace('photo-command-', 'photo-improvements-') + '.json')
        self._receipts = []
        self._improvement_jobs = {}
        self._improvement_origins = {}
        self._server_records = {}
        self._selection_runs = {}
        self._quick_binding = None
        self._quick_jobs = {}
        self._session_uncertain = False
        self._session_sources_generation = 0
        self._session_command = None
        self._session_journal = self._journal.with_name(self._journal.stem.replace('photo-command-', 'photo-session-') + '.json')
        self._reference_path = None
        self._clarification_binding = None
        self._task_binding_recovery = None
        self._task_binding_expected_sha = None
        self._task_binding_generation = 0
        self.state = {'supported': None, 'connection': 'unavailable' if not api_client else 'checking',
                      'can_write': False, 'busy': False, 'phase': 'input', 'message': '', 'error': None, 'last_read_at': None,
                      'capabilities': None, 'server_instance_id': None, 'input': None, 'request_text': '', 'request_llm': 'auto',
                      'task': None, 'task_sha256': None, 'interpretation': None, 'clarification': None, 'plan': None,
                      'readiness': None, 'run': None, 'runs': [], 'run_labels': {}, 'events': [], 'last_seq': 0,
                      'evidence': [], 'images': {}, 'image_blur': {}, 'pending_command': None,
                      'task_confirmed': False, 'selected_run_id': '',
                      'improvement_options': None, 'improvement': None, 'improvement_history': [],
                      'improvement_images': {}, 'improvement_image_blur': {}, 'improvement_error': None, 'plan_confirmed': False,
                      'input_upload': None, 'reference_input': None, 'task_options': {},
                      'timeline': None, 'progress': None, 'evidence_total': None, 'evidence_next_cursor': None,
                      'session_sources': None, 'session': None, 'sessions': [], 'session_preview': None, 'session_error': None,
                      'session_uncertain': False, 'pending_session_command': None, 'session_command_status': None,
                      'screen_region': None, 'evidence_export': None,
                      'quick_quote': None, 'quick_answer': None, 'quick_answers': [], 'quick_active': [], 'quick_error': None,
                      'confirmation': None, 'confirmation_images': {}, 'confirmation_image_blur': {}, 'confirmation_error': None,
                      'confirmation_command': None, 'confirmation_can_user': False}
        self._face_blur_revision = 0
        self._load_command()
        self._load_session_command()
        self._load_improvement_receipts()
        self.confirmation_client = ConfirmationClient(self)
        self.app_capture = AppCapture(self)
        self.poll = QTimer(self)
        self.poll.setInterval(1500)
        self.poll.timeout.connect(self.refresh)

    @property
    def busy(self):
        return self.state['busy'] or bool(self._posting)

    @property
    def unresolved(self):
        return self._command is not None or self._session_command is not None or self._journal_error or self.confirmation_client.command is not None

    def blocker(self):
        if self._session_command:
            return _ui('blocker.capture_command', 'Check the result of the capture command first. A capture command has not received a response.')
        if self.unresolved:
            return _ui('blocker.analysis_command', 'Check the result of the analysis command first. A command has not received a response.')
        if self.busy:
            return _ui('blocker.busy', 'Processing the analysis request. Please wait.')
        if self._session_uncertain:
            return _ui('blocker.session_uncertain', "No response was received for the capture session start. Check the server's session list.")
        if (self.state.get('session') or {}).get('state') in ('starting', 'active', 'stalled'):
            return _ui('blocker.capture_active', 'Camera or screen capture is on. Turn off capture or minimize the app.')
        if ((self.state.get('confirmation') or {}).get('job') or {}).get('state') == 'running':
            return _ui('blocker.confirmation_running', 'A model is checking candidate conditions. Stop the check or minimize the app.')
        if any(job.get('state') == 'running' for job in self._quick_jobs.values()):
            return _ui('blocker.quick_running', 'The external LLM is preparing an answer. Wait for the result or minimize the app.')
        return ''

    def _available(self):
        return bool(self.api_client and self.api_client.transport_available and not self._closed)

    @Slot(result=str)
    def getLanguageDiagnostics(self):
        """Replay the current small snapshot after the renderer attaches signals."""
        if (self._language_context != self._language_binding()[:-1]
                or not self._available() and (self._language_diagnostics['response_language'] is not None
                                             or self._language_diagnostics['server_languages'] is not None)):
            self._reset_language_diagnostics()
        return json.dumps(self._language_diagnostics)

    def _language_binding(self):
        return (self.api_client, self.origin, self.identity,
                getattr(self.api_client, 'origin', None), getattr(self.api_client, 'identity', None),
                self._language_generation)

    def _reset_language_diagnostics(self):
        self._language_generation += 1
        self._language_accepted = 0
        self._language_capabilities_accepted = 0
        self._language_server_id = None
        self._language_context = self._language_binding()[:-1]
        self._language_diagnostics = {'version': 1, 'revision': self._language_diagnostics['revision'] + 1,
                                      'response_language': None, 'server_languages': None}
        self.languageDiagnosticsChanged.emit(json.dumps(self._language_diagnostics))

    @Slot(str)
    def _language_connection_changed(self, raw):
        try:
            value = json.loads(raw) if isinstance(raw, str) and len(raw) <= 4096 else None
            status = value.get('status') if isinstance(value, dict) else None
        except (ValueError, RecursionError):
            status = None
        if status not in ('ready', 'loading', 'offline', 'error', 'invalid', 'unavailable'):
            return
        # A legacy GET can time out while a long v1 interpretation is healthy.
        # Only the transport owner can declare the tunnel/connection lost;
        # an individual background read failure must not discard a paid reply.
        if (status in ('offline', 'error', 'unavailable') and value.get('reason') == 'transport_error'
                and not self._available()):
            self._finish_interpretation_wait()
            self.state.update(connection='unavailable', connection_reason='transport_error',
                              connection_observed_at=value.get('observedAt'))
            self._emit()
        if status != self._language_connection_status:
            self._language_connection_status = status
            if status != 'ready':
                self._suspend_task_binding(new_connection=True)
                self._reset_language_diagnostics()
            elif self._task_binding_recovery is not None and self._available():
                # The read adapter's connection does not prove the v1 server
                # identity. Revalidate capabilities before refetching the task.
                self.refreshCapabilities()

    def _suspend_task_binding(self, *, new_connection=False):
        task = self.state.get('task')
        if task and (self.state.get('task_sha256') or self._task_binding_recovery is not None):
            if new_connection or self.state.get('task_sha256'):
                self._task_binding_generation += 1
            if self.state.get('task_sha256'):
                self._task_binding_expected_sha = self.state['task_sha256']
            self._task_binding_recovery = (self.state['server_instance_id'], self._epoch, task['task_id'])
        else:
            self._task_binding_recovery = None
            self._task_binding_expected_sha = None
        self.state['task_sha256'] = None

    def _recover_task_binding(self):
        task = self.state.get('task')
        binding = (self.state['server_instance_id'], self._epoch, (task or {}).get('task_id'))
        if not task or self._task_binding_recovery != binding or not self._available():
            return
        generation = self._task_binding_generation
        expected_sha = self._task_binding_expected_sha
        def current():
            return (generation == self._task_binding_generation and self._task_binding_recovery == binding
                    and binding == (self.state['server_instance_id'], self._epoch, (self.state.get('task') or {}).get('task_id'))
                    and self._available() and self.state.get('connection') == 'ready')
        def receive(data):
            if not current():
                return
            restored = self._valid(data.get('task'), 'task')
            # A task ID is immutable. Never replace the visible request or infer
            # a binding from a changed snapshot, even with a matching new hash.
            self._task_binding_recovery = None
            self._task_binding_expected_sha = None
            if restored != task or self.state.get('task') != task:
                return
            digest = self._task_response_sha256(data, restored)
            self.state['task_sha256'] = digest if digest == expected_sha else None
            self._emit()
        self._request('GET', '/api/v1/tasks/' + _id(task['task_id']), receive, epoch=self._epoch,
                      key=f'task-rebind:{task["task_id"]}:{generation}', response_guard=current)

    def _note_language_response(self, reply, *, sequence, binding, server_id, capabilities=None):
        if not self._available() or binding != self._language_binding():
            return
        if self._language_server_id not in (None, server_id):
            self._reset_language_diagnostics()
            return
        response = self._language_diagnostics['response_language']
        if sequence >= self._language_accepted:
            try:
                language_header = next((bytes(value).decode('ascii', 'strict')
                                        for key, value in reply.rawHeaderPairs()
                                        if bytes(key).lower() == b'content-language'), None)
            except UnicodeError:
                language_header = None
            response = _app_locale.response_language({'Content-Language': language_header})
            self._language_accepted = sequence
        languages = self._language_diagnostics['server_languages']
        # A newer ordinary GET can update Content-Language while a capabilities
        # GET is pending. It must not suppress that advertisement altogether.
        if capabilities is not None and sequence >= self._language_capabilities_accepted:
            languages = _app_locale.server_language_codes(capabilities.get('languages'))
            self._language_capabilities_accepted = sequence
        self._language_server_id = server_id
        next_value = {'response_language': response, 'server_languages': languages}
        if any(self._language_diagnostics[key] != value for key, value in next_value.items()):
            self._language_diagnostics = {'version': 1, 'revision': self._language_diagnostics['revision'] + 1,
                                          **next_value}
            self.languageDiagnosticsChanged.emit(self.getLanguageDiagnostics())

    def _snapshot(self):
        if not self._available():
            self._finish_interpretation_wait()
        if not self._available() or self.state.get('connection') != 'ready':
            self._suspend_task_binding()
        self.confirmation_client.snapshot()
        self.state['quick_active'] = [job for job in self._quick_jobs.values() if job.get('state') == 'running']
        # state['busy'] stays the flag the flows set; getState adds the requests in flight. Writing the sum back
        # kept the app busy after a POST whose reply does not clear the flag (stopping a capture session) whenever
        # the state was read while that POST was in flight.
        self.state['write_allowed'] = bool(self.allow_search)
        self.state['any_write_allowed'] = self.any_write_allowed
        self.state['mutation_blocker'] = str(self.mutation_guard() or '') if self.mutation_guard else ''
        self.state['can_write'] = bool(self.allow_search and self._available()
                                       and self.state['connection'] == 'ready' and self.state['supported'] is True
                                       and not self.state['mutation_blocker'])
        plan, task = self.state['plan'], self.state['task']
        self.state['plan_confirmed'] = bool(plan and task and self._approval == (
            task['task_id'], plan['plan_id'], plan['plan_revision'], self.state['server_instance_id'], self._epoch))
        if self._command:
            self.state['pending_command'] = {k: self._command[k] for k in ('kind', 'command_id', 'run_id') if k in self._command}
            self.state['pending_command'].update(uncertain=True, can_resend=bool(
                self.state['can_write'] and not self.busy and self._command['server_instance_id'] == self.state['server_instance_id']
                and self._command['kind'] != 'quick_answer' and not self._legacy_cancel() and not self._legacy_improvement()))
            self.state['pending_command']['legacy_unbound'] = self._legacy_cancel() or self._legacy_improvement()
            self.state['pending_command']['can_recover'] = bool(self._command['kind'] in ('improvement', 'quick_answer')
                and not self.busy and self._command['server_instance_id'] == self.state['server_instance_id'])
            self.state['pending_command']['can_replace'] = bool(self._legacy_cancel() and self.state['can_write'] and not self.busy
                                                               and self._command['server_instance_id'] == self.state['server_instance_id'])
        else:
            self.state['pending_command'] = None
        self.state['pending_session_command'] = ({key: self._session_command[key]
            for key in ('kind', 'command_id', 'server_instance_id')} if self._session_command else None)
        return self.state

    @Slot(result=str)
    def getState(self):
        return json.dumps({**self._snapshot(), 'busy': self.busy}, ensure_ascii=False)

    def _emit(self):
        if not self._closed:
            self.stateChanged.emit(self.getState())

    def _error(self, code, message, *, retryable=False, details=None):
        if (self.state.get('evidence_export') or {}).get('state') == 'checking':
            self.state['evidence_export'] = {**self.state['evidence_export'], 'state': 'failed'}
        self.state['error'] = {'code': code, 'message': message, 'retryable': bool(retryable), 'details': details or {}}
        self.state['message'] = message
        self.state['busy'] = False
        if self.state.get('phase') == 'interpreting' and 'POST/api/v1/tasks' not in self._requests:
            self.state.update(phase='request', interpretation_started_at=None)
        self._emit()

    def _load_command(self):
        if not self._journal.exists():
            return
        try:
            if self._journal.stat().st_size > 65536:
                raise ValueError('large journal')
            command = json.loads(self._journal.read_text('utf-8'))
            if command['identity'] != self.identity or command['kind'] not in ('start', 'cancel', 'improvement', 'quick_answer'):
                raise ValueError('bad journal')
            _id(command['command_id']); _id(command['server_instance_id'])
            if command['body']['command_id'] != command['command_id']:
                raise ValueError('command mismatch')
            if command['kind'] == 'start':
                _id(command['body']['plan_id'])
                if set(command['body']) != {'plan_id', 'expected_plan_revision', 'command_id', 'expected_server_instance_id'}:
                    raise ValueError('body fields')
                if command['body']['expected_server_instance_id'] != command['server_instance_id']:
                    raise ValueError('server mismatch')
                if type(command['body']['expected_plan_revision']) is not int or command['body']['expected_plan_revision'] < 1:
                    raise ValueError('revision')
                if command['path'] != '/api/v1/runs':
                    raise ValueError('path')
            elif command['kind'] == 'quick_answer':
                body = command['body']
                if (command['path'] != '/api/v1/quick_answers' or set(body) != {'input_id', 'text', 'consent', 'expected_quote_id', 'command_id', 'expected_server_instance_id'}
                        or body.get('consent') != {'external_send': True}
                        or body.get('expected_server_instance_id') != command['server_instance_id']
                        or not isinstance(body.get('text'), str) or not 1 <= len(body['text']) <= 500
                        or not isinstance(body.get('expected_quote_id'), str) or not QUOTE_ID.fullmatch(body['expected_quote_id'])):
                    raise ValueError('quick answer receipt')
                _id(body['input_id'])
            elif command['kind'] == 'improvement':
                if command['path'] != '/api/v1/runs/' + _id(command['run_id']) + '/improvements':
                    raise ValueError('path')
                improvement_body(command['body'], legacy=True)
                if 'expected_server_instance_id' in command['body'] and command['body']['expected_server_instance_id'] != command['server_instance_id']:
                    raise ValueError('server mismatch')
            else:
                if command['path'] != '/api/v1/runs/' + _id(command['run_id']) + '/cancel':
                    raise ValueError('path')
                legacy_body = {'command_id': command['command_id'], 'reason': _app_locale.legacy_text('c187.native.photo_tasks.b0e657b2b811')}
                bound_body = dict(legacy_body, expected_server_instance_id=command['server_instance_id'])
                if command['body'] not in (legacy_body, bound_body):
                    raise ValueError('cancel fields')
            self._command = command
        except (OSError, ValueError, KeyError, TypeError):
            self._journal_error = True
            self.state['error'] = {'code': 'journal_invalid', 'message': _ui('journal.invalid', 'New runs are blocked because the previous analysis command record could not be verified.'), 'retryable': False, 'details': {}}

    def _legacy_cancel(self):
        return bool(self._command and self._command['kind'] == 'cancel'
                    and 'expected_server_instance_id' not in self._command['body'])

    def _legacy_improvement(self):
        return bool(self._command and self._command['kind'] == 'improvement' and (
            'expected_server_instance_id' not in self._command['body'] or
            self._command['body'].get('option_id') == 'vlm_verify' and 'expected_quote_id' not in self._command['body']))

    def _save_command(self, command):
        try:
            self._journal.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._journal.with_suffix('.tmp')
            with temporary.open('w', encoding='utf-8') as stream:
                os.chmod(temporary, 0o600)
                json.dump(command, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(self._journal)
        except OSError:
            self._error('journal_unavailable', _ui('journal.save_failed', 'The command record could not be saved, so nothing was run. Check the app data folder.'))
            return False
        self._command = command
        return True

    def _clear_command(self):
        try:
            self._journal.unlink(missing_ok=True)
        except OSError:
            self._error('journal_unavailable', _ui('journal.clear_failed', 'The finished command record could not be cleared. Check the app data folder.'))
            return False
        self._command = None
        return True

    def _load_session_command(self):
        if not self._session_journal.exists():
            return
        try:
            if self._session_journal.stat().st_size > 16384:
                raise ValueError('large session journal')
            row = json.loads(self._session_journal.read_text('utf-8'))
            body = row['body']
            if (not isinstance(body, dict) or row['identity'] != self.identity or row['kind'] not in ('session.start', 'session.stop')
                    or body.get('command_id') != _id(row['command_id'])
                    or body.get('expected_server_instance_id') != _id(row['server_instance_id'])):
                raise ValueError('session journal mismatch')
            if row['kind'] == 'session.start':
                minimal = row.get('journal_version') == 2
                if (row['path'] != '/api/v1/sessions' or body.get('kind') not in ('screen', 'camera')
                        or minimal and (set(body) != {'kind', 'command_id', 'expected_server_instance_id'}
                                        or not QUOTE_ID.fullmatch(str(row.get('request_sha256', ''))))
                        or not minimal and (body.get('consent') != {'capture': True} or not isinstance(body.get('source'), dict)
                            or set(body) - {'kind', 'source', 'consent', 'fps', 'buffer_s', 'command_id', 'expected_server_instance_id'})):
                    raise ValueError('session start journal')
            elif (row['path'] != '/api/v1/sessions/' + _id(row['session_id']) + '/stop'
                  or set(body) != {'command_id', 'expected_server_instance_id'}):
                raise ValueError('session stop journal')
            self._session_command = row
            self._session_uncertain = True
            self.state['session_uncertain'] = True
        except (OSError, ValueError, KeyError, TypeError):
            self._journal_error = True
            self._error('journal_invalid', _ui('journal.session_invalid', 'New captures are blocked because the previous capture command record could not be verified.'))

    def _save_session_command(self, row):
        try:
            self._session_journal.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._session_journal.with_suffix('.tmp')
            # Recovery is GET-only; the source URL/window/device and old capture
            # consent are not needed on disk. Keep ids plus a payload digest.
            journal = {**row, 'journal_version': 2,
                       'request_sha256': hashlib.sha256(json.dumps(row['body'], sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
                       'body': {key: value for key, value in row['body'].items()
                                if key in ('kind', 'command_id', 'expected_server_instance_id')}}
            with tmp.open('w', encoding='utf-8') as stream:
                os.chmod(tmp, 0o600)
                json.dump(journal, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            tmp.replace(self._session_journal)
        except OSError:
            self._error('journal_unavailable', _ui('journal.session_save_failed', 'The capture command record could not be saved, so no request was sent.'))
            return False
        self._session_command = row
        self._session_uncertain = True
        self.state.update(session_uncertain=True, session_command_status=None)
        return True

    def _clear_session_command(self):
        try:
            self._session_journal.unlink(missing_ok=True)
        except OSError:
            self._error('journal_unavailable', _ui('journal.session_clear_failed', 'The capture command record could not be cleared. No new command was sent.'))
            return False
        self._session_command = None
        self._session_uncertain = False
        self.state['session_uncertain'] = False
        return True

    def _session_receipts_supported(self, kind):
        commands = (self.state.get('capabilities') or {}).get('commands')
        return isinstance(commands, dict) and kind in commands.get('kinds', [])

    @Slot()
    def recoverSessionCommand(self):
        row = self._session_command
        if not row or row['identity'] != self.identity or not self.state['server_instance_id'] or not self._available():
            self._error('command_server_mismatch', _ui('session.original_server', 'Check the result on the original server that received the capture request.'))
            return
        def receive(data):
            command = data.get('command')
            if (not isinstance(command, dict) or command.get('command_id') != row['command_id']
                    or command.get('kind') != row['kind'] or command.get('server_instance_id') != row['server_instance_id']
                    or command.get('state') not in ('started', 'succeeded', 'failed', 'interrupted')):
                raise ValueError(_ui('session.command_mismatch', "The capture command's server, type or ID does not match."))
            self.state['session_command_status'] = {'state': command['state'], 'command_id': row['command_id'], 'kind': row['kind']}
            if command['state'] == 'succeeded':
                receipt = command.get('receipt') or {}
                sid = _id(receipt.get('session_id'))
                if row['kind'] == 'session.stop' and (sid != row['session_id'] or command.get('target') != sid):
                    raise ValueError(_ui('session.stop_mismatch', 'The stop command does not match the capture session.'))
                if row['server_instance_id'] != self.state['server_instance_id']:
                    if self._clear_session_command():
                        self.state.update(busy=False,
                            session_command_status={'state': 'succeeded', 'command_id': row['command_id'], 'kind': row['kind'], 'previous_server': True},
                            message=_ui('session.previous_server_done', 'The capture command on the previous server finished. The server restarted, so check the current capture state in the session list.'))
                        self.refreshSessions()
                        self._emit()
                    return
                def session_received(data):
                    session = self._checked_session(data.get('session'), row['server_instance_id'], sid)
                    if (row['kind'] == 'session.start' and (session.get('input_id') != receipt.get('input_id') or session['kind'] != row['body']['kind'])
                            or row['kind'] == 'session.stop' and session['state'] not in ('stopped', 'failed')):
                        raise ValueError(_ui('session.receipt_mismatch', 'The receipt does not match the current capture state.'))
                    if self._session_command is not row or not self._clear_session_command():
                        return
                    self._remember_session(session)
                    self.state.update(busy=False, session_preview=None, error=None,
                                      message=_ui('session.command_checked_stop', 'Checked the result of the request to stop capture. The capture request was not sent again.')
                                      if row['kind'] == 'session.stop' else
                                      _ui('session.command_checked_start', 'Checked the result of the request to start capture. The capture request was not sent again.'))
                    self._emit()
                self._request('GET', '/api/v1/sessions/' + sid, session_received, key='session-command-detail')
            elif command['state'] == 'failed':
                if self._clear_session_command():
                    self.state['busy'] = False
                    self._error('session_command_failed', _ui('session.command_failed', 'The capture command failed. Check the settings and request again.'))
            elif command['state'] == 'interrupted':
                self.state.update(busy=False, message=_ui('session.command_interrupted', 'The server shut down during processing, so the capture result is unknown. Check the session list. The request will not be sent again automatically.'))
                self.refreshSessions()
            else:
                self.state.update(busy=False, message=_ui('session.command_running', 'The server is processing the capture request. Only its result is checked, by command ID.'))
            self._emit()
        def rejected(error):
            if error.get('code') == 'command_not_found':
                if self._clear_session_command():
                    self.state.update(busy=False, error=None,
                        session_command_status={'state': 'not_received', 'command_id': row['command_id'], 'kind': row['kind']},
                        message=_ui('session.command_not_received', 'The server did not receive this command. It was not resent automatically. Make a new request if needed.'))
                    self._emit()
                return True
            return False
        self._request('GET', '/api/v1/commands/' + row['command_id'], receive, key='session-command-recovery', on_error=rejected)

    @Slot()
    def acknowledgeInterruptedSessionCommand(self):
        row = self._session_command
        status = self.state.get('session_command_status') or {}
        if (not row or status.get('state') != 'interrupted' or status.get('command_id') != row['command_id']
                or row['identity'] != self.identity or not self.state['server_instance_id']):
            return
        current_server = self.state['server_instance_id']
        answer = _local_module('inline_dialogs').question(self.parent(), _app_locale.text('analysis.session.check', fallback='Check capture status'),
            _ui('session.acknowledge_body', "It is unknown whether this command was processed. Have you checked the server's session list and current capture state?\nClearing the record does not turn capture on or off."), QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes or self._session_command is not row or current_server != self.state['server_instance_id']:
            return
        if self._clear_session_command():
            self.state.update(message=_ui('session.acknowledged', 'Cleared the pending command record. Capture keeps its current state on the server.'))
            self._emit()

    def _load_improvement_receipts(self):
        try:
            if not self._receipt_file.exists():
                return
            if self._receipt_file.stat().st_size > 131072:
                raise ValueError('large history')
            rows = json.loads(self._receipt_file.read_text('utf-8'))
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError('history')
            for row in rows:
                if not isinstance(row, dict) or set(row) != {'server_instance_id', 'run_id', 'improvement_id', 'command_id', 'option_id'}:
                    raise ValueError('receipt')
                for key in ('server_instance_id', 'run_id', 'improvement_id', 'command_id'):
                    _id(row[key])
                if row['option_id'] not in IMPROVEMENT_OPTIONS:
                    raise ValueError('option')
            self._receipts = rows
        except (OSError, ValueError, TypeError):
            self.state['error'] = {'code': 'improvement_history_invalid', 'message': _ui('improvement.history_unreadable', 'The saved review record list could not be read. The original analysis result is still available on the server.'), 'retryable': False}

    def _remember_improvement(self, job):
        row = {key: job[key] for key in ('run_id', 'improvement_id', 'command_id', 'option_id')}
        row['server_instance_id'] = self.state['server_instance_id']
        rows = [r for r in self._receipts if r['improvement_id'] != row['improvement_id'] or r['server_instance_id'] != row['server_instance_id']]
        rows = (rows + [row])[-100:]
        try:
            self._receipt_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._receipt_file.with_suffix('.tmp')
            with tmp.open('w', encoding='utf-8') as stream:
                os.chmod(tmp, 0o600)
                json.dump(rows, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            tmp.replace(self._receipt_file)
        except OSError:
            self._error('improvement_history_unavailable', _ui('improvement.history_save_failed', "The review record ID could not be saved. Do not create the same command again; check the current command's result."))
            return False
        self._receipts = rows
        self._cache_improvement(job)
        return True

    def _cache_improvement(self, job):
        self._improvement_jobs[job['improvement_id']] = job
        self._improvement_origins[job['improvement_id']] = self.state['server_instance_id']

    def _cached_improvement(self, improvement_id):
        return self._improvement_jobs.get(improvement_id) if self._improvement_origins.get(improvement_id) == self.state['server_instance_id'] else None

    def _improvement_history(self, run_id):
        rows = {row['improvement_id']: dict(row) for row in self._server_records.get((self.state['server_instance_id'], run_id), [])}
        for receipt in self._receipts:
            if receipt['server_instance_id'] != self.state['server_instance_id'] or receipt['run_id'] != run_id:
                continue
            rows[receipt['improvement_id']] = {**rows.get(receipt['improvement_id'], {}), **receipt}
        for iid, row in rows.items():
            job = self._cached_improvement(iid)
            if job and job.get('run_id') == run_id:
                row.update(job)
        return list(rows.values())

    def _valid(self, document, kind):
        checked = self.reader.inspect(json.dumps(document, ensure_ascii=False))
        if not checked.get('ok') or checked.get('kind') != kind:
            error = checked.get('error', {})
            raise ValueError(error.get('message', _ui('error.document_format', 'The task document does not match the common format.')))
        return document

    @staticmethod
    def _task_response_sha256(data, task):
        """Accept only the response's exact immutable TaskSpec byte digest.

        This mirrors the documented snapshot encoding without importing server
        code. Missing/legacy/mismatched bindings hide optional hints, while the
        task and its warnings remain usable and unchanged.
        """
        value = data.get('task_sha256')
        if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{64}', value):
            return None
        raw = (json.dumps(task, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')
        return value if hashlib.sha256(raw).hexdigest() == value else None

    def _write_ready(self, *, resend=False, confirmation=False):
        if self.mutation_guard:
            message = self.mutation_guard()
            if message:
                self._error('setup_in_progress', str(message))
                return False
        self._snapshot()
        if not self.state['can_write']:
            self._error('write_unavailable', _ui('error.write_unavailable', 'Check the analysis permission and server connection.'))
            return False
        if self.busy:
            return False
        own_confirmation = confirmation and resend and self.confirmation_client.command and not self._command and not self._session_command and not self._journal_error
        if self.unresolved and not (resend and self._command) and not own_confirmation:
            self._error('command_unresolved', _ui('error.command_unresolved', 'Check the result of the previous command before continuing.'))
            return False
        self.state['error'] = None
        return True

    def _request(self, method, path, callback, *, body=None, raw=None, content_type=None, multipart=None,
                 key=None, epoch=None, limit=MAX_RESPONSE_BYTES, image=False, image_headers=False, command=False, on_error=None, token=None,
                 face_blur_revision=None, image_purpose='app_result', response_guard=None):
        if not self._available():
            self._reset_language_diagnostics()
            if multipart is not None:
                multipart.deleteLater()
            self._error('connection_unavailable', _ui('error.connect_first', 'Connect to a server and try again.'), retryable=True)
            return
        key = key or method + path
        if image and image_purpose not in ('app_result', 'capture_preview', 'strict_export'):
            raise ValueError(_ui('error.image_purpose', 'The purpose of the image request could not be verified.'))
        if image and image_purpose == 'app_result':
            # App evidence/crops follow the mutable app-screen policy. Source
            # capture previews have separate consent; strict exports validate
            # their own fixed all-face rule and must finish across this change.
            face_blur_revision = self._face_blur_revision
        if key in self._requests:
            previous = self._requests[key]
            if method == 'GET' and (epoch is not None and previous.property('efantas_epoch') != epoch
                    or face_blur_revision is not None and previous.property('efantas_face_blur_revision') != face_blur_revision):
                # A selection can change while the same run GET is still in
                # flight. Replace that stale read so the new selection is not
                # left empty when the older epoch's reply is discarded.
                self._requests.pop(key)
                previous.abort()
            else:
                if multipart is not None:
                    multipart.deleteLater()
                return
        language_binding = self._language_binding()
        self._language_sequence += 1
        language_sequence = self._language_sequence
        request = QNetworkRequest(QUrl(self.origin + path))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        # Interpretation may prepare the local model and make two 180-second
        # LLM attempts. Give that endpoint its own transfer wait; it is not a
        # promised end-to-end deadline for model preparation on every server.
        interpreting = method == 'POST' and path == '/api/v1/tasks' and isinstance(body, dict) and 'text' in body
        request.setTransferTimeout(420000 if interpreting or multipart is not None else 90000 if method == 'POST' else 10000)
        request.setRawHeader(b'Accept', b'image/jpeg' if image else b'application/json')
        request.setRawHeader(b'Accept-Language', app_language().encode('ascii'))
        if token:
            request.setRawHeader(b'X-Efantas-Token', token.encode('utf-8'))
        if method == 'POST':
            if multipart is not None:
                # QNetworkAccessManager reads QFile incrementally. Keep file and
                # multipart alive until completion without duplicating the video
                # into Python bytes or allocating it on the GUI thread.
                reply = self.network.post(request, multipart)
                multipart.setParent(reply)
            else:
                payload = raw if raw is not None else json.dumps(body, ensure_ascii=False).encode('utf-8')
                request.setRawHeader(b'Content-Type', content_type or b'application/json')
                reply = self.network.post(request, QByteArray(payload))
        else:
            reply = self.network.get(request)
        self._requests[key] = reply
        reply.setProperty('efantas_epoch', epoch if epoch is not None else -1)
        reply.setProperty('efantas_interpretation', interpreting)
        reply.setProperty('efantas_face_blur_revision', face_blur_revision)
        if method == 'POST':
            self._posting.add(key)
        chunks = bytearray()
        last_progress = [0.0]
        if multipart is not None:
            def progress(sent, total):
                if self._closed or epoch is not None and epoch != self._epoch:
                    return
                # self.busy counts this upload while it is in flight; the stored flag can be cleared meanwhile by another
                # reply (a confirmation read, a failed background read), which froze the reference upload's progress bar.
                if self.state['input'] is not None and not self.busy:
                    return
                now = monotonic()
                if now - last_progress[0] < .15 and sent != total:
                    return
                last_progress[0] = now
                previous = self.state.get('input_upload') or {}
                self.state['input_upload'] = {**previous, 'sent': sent, 'total': total,
                                              'fraction': min(1.0, sent / total) if total > 0 else None}
                if total > 0 and sent == total:
                    self.state['message'] = _ui('upload_registered','Upload complete. The server is registering the file.')
                self._emit()
            reply.uploadProgress.connect(progress)

        def consume():
            if reply.isOpen():
                chunks.extend(bytes(reply.readAll()))
            if len(chunks) > limit:
                reply.abort()

        def done():
            consume()
            if self._requests.get(key) is reply:
                self._requests.pop(key, None)
                self._posting.discard(key)
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            network_ok = reply.error() == QNetworkReply.NetworkError.NoError
            reply.deleteLater()
            if self._closed or (epoch is not None and epoch != self._epoch):
                return
            if response_guard is not None and not response_guard():
                return
            if face_blur_revision is not None and face_blur_revision != self._face_blur_revision:
                # Both bytes and diagnostics belong to the old policy. A new
                # explicit image request can replace its still-pending key.
                return
            if len(chunks) > limit:
                self._reset_language_diagnostics()
                self._error('response_too_large', _ui('error.response_too_large', 'The server response was too large to display.'))
                return
            if path == '/api/v1/capabilities' and status == 404:
                self._reset_language_diagnostics()
                self.state.update(supported=False, connection='ready', capabilities=None)
                self._error('unsupported_server', _ui('error.unsupported_server', 'This server does not support the image task API. A server update is required.'))
                return
            if image and status == 200 and network_ok:
                try:
                    if image_headers:
                        headers = {bytes(key).decode('ascii').lower(): bytes(value).decode('utf-8', 'strict')
                                   for key, value in reply.rawHeaderPairs()}
                        callback(bytes(chunks), headers)
                    else:
                        callback(bytes(chunks))
                except (ValueError, TypeError, KeyError, RecursionError, UnicodeError) as error:
                    self._error('evidence_invalid', str(error) if isinstance(error, ValueError) else _ui('error.image_unverified', 'The image could not be verified.'))
                return
            if image and not image_headers:
                self._error('evidence_unavailable', _ui('error.evidence_unavailable', 'The evidence image could not be loaded. Refresh to try again.'), retryable=True)
                return
            instance_changed = False
            try:
                envelope = json.loads(chunks)
                if not isinstance(envelope, dict) or envelope.get('api_version') != API_VERSION:
                    raise ValueError(_ui('error.api_format', "The app could not read this server's analysis API response. Check that the address is an Efantas analysis server, then update the server."))
                server_id = _id(envelope.get('server_instance_id'))
                expected = self.state['server_instance_id']
                error = envelope.get('error')
                if expected and expected != server_id:
                    instance_changed = True
                    self._reset_language_diagnostics()
                    self._clear_selection()
                    self.state.update(capabilities=None, runs=[], run_labels={})
                    self.state['connection'] = 'error'
                    self.state['connection_reason'] = 'server_instance_mismatch'
                    if status == 409 and isinstance(error, dict) and error.get('code') == 'server_instance_mismatch':
                        # The bound request was rejected without changing the new server.
                        # Keep the original receipt for explicit recovery on its server.
                        self._error('server_instance_mismatch', _ui('error.server_switched', 'The connection now points to a different server. Reconnect to the original server.'),
                                    details=error.get('details'))
                        return
                    raise ValueError(_ui('error.server_changed', 'The connected server has changed. Check the connection again.'))
                if path == '/api/v1/capabilities' and not expected:
                    self.state['server_instance_id'] = server_id
                if isinstance(error, dict):
                    self._note_language_response(reply, sequence=language_sequence, binding=language_binding,
                                                 server_id=server_id)
                    if command and self._command:
                        # A valid rejection from the expected server is definitive.
                        self._clear_command()
                    code = str(error.get('code', 'server_error'))
                    if on_error is not None and on_error(error):
                        return
                    if code in ('quote_changed', 'quote_required'):
                        self.state['improvement_options'] = None
                        self.state['improvement_error'] = error
                        if path.startswith('/api/v1/quick_answers'):
                            self.state['quick_quote'] = None
                            self._quick_binding = None
                            self.state['quick_error'] = error
                    if path == '/api/v1/plans' and code == 'plan_revision_conflict':
                        self._approval = None
                        self._latest_plan_after_conflict(error.get('details') or {})
                    self._error(code, str(error.get('message', _ui('error.request_failed', 'The request could not be processed.'))),
                                retryable=error.get('retryable') is True, details=error.get('details'))
                    return
                if status not in (200, 201, 202) or not network_ok or not isinstance(envelope.get('data'), dict):
                    raise ValueError(_ui('error.response_unverified', 'The server response could not be verified. Refresh to try again.'))
                previous_read_at = self.state.get('last_read_at')
                if method == 'GET':
                    self.state['last_read_at'] = datetime.now(timezone.utc).isoformat()
                    self.state.update(connection_observed_at=self.state['last_read_at'], connection_reason='ready')
                try:
                    callback(envelope['data'])
                    self._note_language_response(reply, sequence=language_sequence, binding=language_binding,
                                                 server_id=server_id,
                                                 capabilities=envelope['data'] if path == '/api/v1/capabilities' else None)
                except (ValueError, TypeError, KeyError, RecursionError):
                    self.state['last_read_at'] = previous_read_at
                    raise
            except (ValueError, TypeError, KeyError, RecursionError) as error:
                self._reset_language_diagnostics()
                pending_interpretation = self._requests.get('POST/api/v1/tasks')
                background_failure = bool(
                    method == 'GET' and not instance_changed and self._available() and self.state.get('phase') == 'interpreting'
                    and pending_interpretation is not None
                    and pending_interpretation.property('efantas_interpretation') is True
                    and reply is not pending_interpretation)
                # The common API also polls while interpretation runs. A failed
                # background GET is a diagnostic, not proof that its sibling
                # POST or the transport failed. Keep its wait controls usable.
                if not background_failure:
                    self.state['connection'] = 'error'
                    self.state.update(connection_reason='server_instance_mismatch' if instance_changed else 'invalid_response' if status else 'transport_error',
                                      connection_observed_at=datetime.now(timezone.utc).isoformat())
                if not status and not background_failure:
                    self._finish_interpretation_wait()
                self._approval = None
                self._error('invalid_response' if status else 'connection_failed',
                            str(error) if isinstance(error, ValueError) and not isinstance(error, json.JSONDecodeError)
                            else _ui('error.response_unverified', 'The server response could not be verified. Refresh to try again.'), retryable=True)
                if background_failure:
                    # Only this diagnostic belongs to the in-flight interpretation.
                    self._interpretation_poll_error = (self._epoch, self.state['error'])
        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    @Slot(bool)
    def watch(self, enabled):
        self._watched = bool(enabled)
        if self._watched:
            self.poll.start()
            self.refreshCapabilities()
        elif not self._run_in_progress():
            self.poll.stop()

    def _run_in_progress(self):
        """A selected run still in progress stays current on every page: the app bar names it and offers its stop."""
        return (self.state.get('run') or {}).get('state') in ACTIVE

    @Slot()
    def refreshCapabilities(self):
        """Refresh server-advertised LLM availability after setup or re-entry."""
        if not self._available():
            self.refresh()
            return
        self._request('GET', '/api/v1/capabilities', self._capabilities, key='capabilities')

    @Slot()
    def refresh(self):
        if self.sender() is self.poll and not self._watched and not self._run_in_progress():
            self.poll.stop()
            return
        if not self._available():
            self._reset_language_diagnostics()
            self.state['connection'] = 'unavailable'
            self._emit()
            return
        if not self.state['capabilities'] or self.state['connection'] != 'ready':
            self.state['connection'] = 'checking'
            self._request('GET', '/api/v1/capabilities', self._capabilities, key='capabilities')
        else:
            self._list_runs()
            run_id = self.state['selected_run_id']
            if run_id and (self.sender() is not self.poll or not self.state['run'] or self.state['run']['state'] in ACTIVE):
                self._fetch_run(run_id, self._epoch)
            job = self.state['improvement']
            if job and job['state'] == 'running':
                self.getImprovement(job['improvement_id'])
            if (self.state.get('session') or {}).get('state') in ('starting', 'active', 'stalled'):
                self.refreshSession()
            if self._session_command:
                self.recoverSessionCommand()
            for job in list(self._quick_jobs.values()):
                if job.get('state') == 'running':
                    self._refresh_quick(job)
        self._emit()

    def _capabilities(self, data):
        versions = data.get('contracts', {})
        if any(versions.get(kind) != f'efantas.{kind}/v0' for kind in ('task', 'plan', 'run', 'data', 'evidence')):
            self._reset_language_diagnostics()
            self.state.update(supported=False, connection='error')
            self._error('unsupported_contract', _ui('error.unsupported_contract', "This server's task document version is not supported."))
            return
        self.state.update(supported=True, connection='ready', capabilities=data)
        if self.state['error'] and self.state['error']['code'] in ('connection_failed', 'invalid_response', 'connection_unavailable'):
            self.state['error'] = None
        if self._command and self._command['server_instance_id'] != self.state['server_instance_id']:
            self._error('command_server_mismatch', _ui('error.command_other_server', 'This is not the server that received the previous command. Reconnect to the original server to check the result.'))
        self._list_runs()
        self._recover_task_binding()
        self._emit()

    def _list_runs(self):
        def receive(data):
            runs = data.get('runs')
            if not isinstance(runs, list) or len(runs) > 50:
                raise ValueError(_ui('run.list_format', 'The run list has an invalid format.'))
            checked = [self._valid(run, 'run') for run in runs]
            if any(run['server_instance_id'] != self.state['server_instance_id'] for run in checked):
                raise ValueError(_ui('run.list_server', "The run list's server information does not match."))
            self.state['runs'] = checked
            self.state['run_labels'] = run_labels(data.get('labels'), checked)
            pending = self._command
            if pending and pending['kind'] == 'start' and pending['server_instance_id'] == self.state['server_instance_id']:
                matched = next((run for run in checked if run['command_id'] == pending['command_id']
                                and run['plan_id'] == pending['body']['plan_id']
                                and run['plan_revision'] == pending['body']['expected_plan_revision']), None)
                if matched and self._clear_command():
                    self.state['busy'] = False
                    self._select_run(matched['run_id'])
            self._emit()
        self._request('GET', '/api/v1/runs?limit=30', receive, key='runs')

    def _clear_selection(self):
        if self._finish_interpretation_wait():
            self.state['phase'] = 'input'
        self._task_binding_recovery = None
        self._task_binding_expected_sha = None
        self._task_binding_generation += 1
        self.confirmation_client.clear_view()
        self._epoch += 1
        self._approval = None
        self._clarification_binding = None
        self.state.pop('plan_facts', None)
        self.state.update(task=None, task_sha256=None, plan=None, run=None, input=None, readiness=None,
                          interpretation=None, interpretation_started_at=None, clarification=None, clarification_resubmit_required=False, task_confirmed=False,
                          selected_run_id='', events=[], last_seq=0, evidence=[], images={}, request_text='',
                          improvement_options=None, improvement=None, improvement_history=[], improvement_images={}, improvement_error=None, plan_confirmed=False,
                          input_upload=None, task_options={}, timeline=None, progress=None,
                          evidence_total=None, evidence_next_cursor=None, evidence_export=None,
                          quick_quote=None, quick_answer=None, quick_answers=[], quick_error=None)
        self._quick_binding = None

    @Slot()
    def resetDraft(self):
        if self.busy or self.unresolved:
            self._error('command_unresolved', _ui('error.request_unresolved', 'Check the result of the current request first.'))
            return
        self._clear_selection()
        self.state.update(phase='input', error=None, message=_ui('new_request','Choose a photo or video for a new request. Existing runs continue on the server.'))
        self._emit()

    def _checked_input(self, item, *, expected_kind=None):
        kinds = (self.state['capabilities'] or {}).get('inputs', {}).get('kinds', ['image'])
        if (not isinstance(item, dict) or item.get('kind') not in ('image', 'video', 'camera', 'screen') or item['kind'] not in kinds
                or expected_kind is not None and item['kind'] != expected_kind):
            raise ValueError(_ui('input.kind_mismatch', "The registered file type does not match the selected file or the server's supported types."))
        _id(item.get('input_id'))
        if item['kind'] in ('camera', 'screen'):
            _id(item.get('session_id'))
        probe = item.get('probe')
        if not isinstance(probe, dict) or type(probe.get('decodable')) is not bool:
            raise ValueError(_ui('input.probe_missing', "The registered file's read status could not be verified."))
        if probe['decodable']:
            # App-fed sessions are registered before their first frame. Their
            # input record can retain a null size even while the live session
            # has frames. Preserve that unknown size; actual result frame_ref
            # dimensions are still independently validated by the contracts.
            pending_live_size = (item['kind'] in ('camera', 'screen')
                                 and all(key in probe and probe[key] is None for key in ('width', 'height')))
            if not pending_live_size and any(type(probe.get(key)) is not int or probe[key] < 1 for key in ('width', 'height')):
                raise ValueError(_ui('input.resolution_missing', "The registered file's resolution could not be verified."))
            if item['kind'] == 'video':
                fps, duration, frames = probe.get('fps'), probe.get('duration_s'), probe.get('frames')
                if (type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0
                        or type(frames) is not int or frames < 0
                        or duration is not None and (type(duration) not in (int, float) or not math.isfinite(duration) or duration < 0)):
                    raise ValueError(_ui('input.video_info_missing', "The video's duration, frame count or frame rate could not be verified."))
            elif item['kind'] in ('camera', 'screen'):
                fps = probe.get('fps')
                if type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0:
                    raise ValueError(_ui('input.live_fps_missing', "The live input's frame information could not be verified."))
        return item

    def _input_received(self, data, *, expected_kind=None):
        item = data.get('input')
        self._checked_input(item, expected_kind=expected_kind)
        self.state.update(input=item, busy=False, phase='request',
                          message=_ui('input_registered', '{kind} registered. Enter a request.', {'kind': {'video': _ui('video','Video'), 'image': _ui('image','Photo'), 'camera': _ui('camera','Camera input'), 'screen': _ui('screen','Screen input')}[item['kind']]}), error=None)
        if self.state['input_upload']:
            self.state['input_upload']['fraction'] = 1.0
        self._emit()

    @Slot(str)
    def registerServerPath(self, path):
        if not self._write_ready():
            return
        if not isinstance(path, str) or not path.strip() or len(path) > 4096:
            self._error('bad_path', _ui('input.server_path_required', 'Enter the full path of a photo or video on the server PC.'))
            return
        self._clear_selection()
        self.state.update(busy=True, phase='input', message=_ui('registering','Registering the file on the server.'))
        self._emit()
        self._request('POST', '/api/v1/inputs', self._input_received, body={'path': path.strip()}, epoch=self._epoch)

    @Slot(str)
    def registerInputPath(self, path):
        # The path belongs to the server: never check it on the app's PC.
        self.registerServerPath(path)

    def _input_extensions(self):
        inputs = (self.state['capabilities'] or {}).get('inputs', {})
        def advertised(raw, permitted):
            if not isinstance(raw, list):
                return []
            return sorted({ext.lower() for ext in raw if isinstance(ext, str) and ext.lower() in permitted})
        images = advertised(inputs.get('extensions', list(IMAGE_EXTENSIONS)), IMAGE_EXTENSIONS)
        videos = advertised((inputs.get('video') or {}).get('extensions'), VIDEO_EXTENSIONS) if 'video' in inputs.get('kinds', []) else []
        return {'image': images, 'video': videos}

    @Slot()
    def chooseImage(self):
        self.chooseInput()

    @Slot()
    def chooseInput(self):
        if not self._write_ready():
            return
        extensions = self._input_extensions()
        filters = [label + ' (' + ' '.join('*' + ext for ext in extensions[kind]) + ')'
                   for kind, label in (('image', _ui('image','Photo')), ('video', _ui('video','Video'))) if extensions[kind]]
        if not filters:
            self._error('input_not_supported', _ui('input.no_formats', 'The server does not list any file formats it can register.'))
            return
        combined = _ui('input_types', 'Images and videos') + ' (' + ' '.join('*' + ext for values in extensions.values() for ext in values) + ')'
        filename, _ = _local_module('inline_dialogs').get_open_file_name(self.parent(), _ui('file_picker','Choose a file to analyze'), '', ';;'.join([combined, *filters]),
                                                options=QFileDialog.Option.DontUseNativeDialog)
        if filename:
            self._upload_input(filename)

    def _upload_image(self, filename):
        self._upload_input(filename)

    def _upload_input(self, filename, *, reference=False):
        if not self._write_ready():
            return
        multipart = None
        try:
            path = Path(filename)
            extensions = self._input_extensions()
            kind = next((kind for kind, values in extensions.items() if path.suffix.lower() in values), None)
            if kind is None:
                raise ValueError(_ui('input.unsupported_file', 'Choose a photo or video file that the server supports.'))
            if reference and kind != 'image':
                raise ValueError(_ui('input.reference_image_only', 'Choose an image file for the reference image.'))
            inputs = (self.state['capabilities'] or {}).get('inputs', {})
            ceiling = MAX_VIDEO_UPLOAD_BYTES if kind == 'video' else MAX_IMAGE_BYTES
            advertised = (inputs.get('video') or {}).get('upload_max_bytes', ceiling) if kind == 'video' else inputs.get('max_bytes', ceiling)
            maximum = min(ceiling, advertised) if type(advertised) is int and advertised > 0 else ceiling
            size = path.stat().st_size
            if not path.is_file() or not size or size > maximum:
                if kind == 'video' and size > maximum:
                    raise ValueError(_ui('input.video_too_large', 'Video uploads are limited to {max_mb} MB. Place the file on the server PC and register it by its server path.', {'max_mb': maximum // (1024 * 1024)}))
                raise ValueError(_ui('input.image_too_large', 'Images must be {max_mb} MB or smaller.', {'max_mb': maximum // (1024 * 1024)}))
            # Filename is untrusted header data. Preserve only a safe extension;
            # no local path is transmitted or written to the command journal.
            multipart = QHttpMultiPart(QHttpMultiPart.ContentType.FormDataType)
            file = QFile(str(path), multipart)
            if not file.open(QIODevice.OpenModeFlag.ReadOnly):
                raise ValueError(_ui('input.file_unreadable', 'The selected file cannot be read.'))
            part = QHttpPart()
            part.setHeader(QNetworkRequest.KnownHeaders.ContentDispositionHeader,
                           f'form-data; name="file"; filename="{kind}{path.suffix.lower()}"')
            part.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, 'application/octet-stream')
            part.setBodyDevice(file)
            multipart.append(part)
        except (OSError, ValueError) as error:
            if multipart is not None:
                multipart.deleteLater()
            self._error('image_unavailable', str(error) if isinstance(error, ValueError) else _ui('input.read_failed', 'The file cannot be read.'))
            return
        if not reference:
            self._clear_selection()
        else:
            self._reference_path = str(path)
        self.state.update(busy=True, phase=self.state['phase'] if reference else 'input', message=_ui('uploading','Uploading the selected file to the server.'),
                          input_upload={'sent': 0, 'total': size, 'fraction': 0.0, 'kind': kind})
        self._emit()
        self._request('POST', '/api/v1/inputs', lambda data: self._reference_received(data) if reference else self._input_received(data, expected_kind=kind),
                      multipart=multipart, epoch=self._epoch)

    @Slot()
    def chooseReference(self):
        if not self._write_ready():
            return
        extensions = self._input_extensions()['image']
        filename, _ = _local_module('inline_dialogs').get_open_file_name(self.parent(), _ui('reference_picker','Choose a reference image'), '',
            _ui('image', 'Photo') + ' (' + ' '.join('*' + ext for ext in extensions) + ')', options=QFileDialog.Option.DontUseNativeDialog)
        if filename:
            self._upload_input(filename, reference=True)

    def _reference_received(self, data):
        item = self._checked_input(data.get('input'), expected_kind='image')
        if item.get('input_id') == (self.state.get('input') or {}).get('input_id'):
            raise ValueError(_ui('input.reference_same', 'The reference image must be different from the analysis input.'))
        self._approval = None
        self.state.update(reference_input=item, busy=False, input_upload=None, error=None,
                          message=_ui('reference_registered','Reference image registered. The analysis input is unchanged.'))
        self._emit()

    @Slot()
    def clearReference(self):
        self._approval = None
        self.state['reference_input'] = None
        self._reference_path = None
        self.state['task_options'].pop('example', None)
        self._emit()

    @Slot()
    def invalidatePlanning(self):
        self._approval = None
        self.state['task_confirmed'] = False
        self.state['message'] = _ui('settings_changed','A model or reference setting changed. Create and review a new plan.')
        self._emit()

    @Slot(str)
    def setTaskOptions(self, raw):
        try:
            if not isinstance(raw, str) or len(raw) > 4096:
                raise ValueError(_ui('reference.length', 'Check the length of the reference settings.'))
            options = json.loads(raw)
            if not isinstance(options, dict) or set(options) - {'selection', 'example', 'identity'}:
                raise ValueError(_ui('reference.choose', 'Choose a selected target, a reference image or a registered person.'))
            checked = {}
            for key, value in options.items():
                if value in (None, ''):
                    continue
                if not isinstance(value, str) or len(value) > 512:
                    raise ValueError(_ui('reference.id', 'Check the reference ID.'))
                if key == 'identity':
                    _id(value)
                elif key == 'example':
                    match = re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9_.:-]{0,127})(?:#([0-9., ]+))?', value)
                    ref = self.state.get('reference_input') or {}
                    if not match or match.group(1) != ref.get('input_id'):
                        raise ValueError(_ui('reference.app_image', 'Choose a reference image registered in this app.'))
                    if match.group(2):
                        box = [float(v) for v in match.group(2).split(',')]
                        pr = ref.get('probe') or {}
                        if len(box) != 4 or not all(math.isfinite(v) for v in box) or not (0 <= box[0] < box[2] <= pr.get('width', 0) and 0 <= box[1] < box[3] <= pr.get('height', 0)):
                            raise ValueError(_ui('reference.region', 'Choose a valid region within the reference image.'))
                else:
                    if ':' not in value:
                        raise ValueError(_ui('reference.target_id', 'Choose a target ID from a run result.'))
                    rid, oid = value.rsplit(':', 1)
                    _id(rid); _id(oid)
                    run = self._selection_runs.get(rid) or self.state.get('run') or {}
                    items = (run.get('result') or {}).get('data', {}).get('items', [])
                    if run.get('run_id') != rid or run.get('server_instance_id') != self.state['server_instance_id'] or not any(row.get('kind') == 'detection' and (row.get('object_ref') or {}).get('object_id') == oid for row in items):
                        raise ValueError(_ui('reference.verified_target', 'Choose a target from a verified run result.'))
                checked[key] = value
            self._approval = None
            self.state['task_confirmed'] = False
            self.state['task_options'] = checked
            self._emit()
        except (ValueError, TypeError):
            self._error('task_options_invalid', _ui('reference.invalid', 'Check the reference settings. Choose a registered image or a target from a run result.'))

    def _new_task(self, body, text):
        self._task_binding_recovery = None
        self._task_binding_expected_sha = None
        self._task_binding_generation += 1
        self._epoch += 1
        self._approval = None
        message = _ui('request.preparing', 'Turning the request into a task specification.')
        if 'text' in body:
            profile = body.get('llm', 'auto')
            message = (_ui('request.external', 'Interpreting the request with the external LLM.') if profile == 'external' else
                       _ui('request.local', "Interpreting the request with the server's local LLM. This can take longer if the model needs to be prepared.") if profile == 'local' else
                       _ui('request.auto', 'Interpreting the request with an LLM. This can take longer if a local model needs to be prepared.'))
        answering = 'clarification_id' in body or 'reply' in body
        if not answering:
            self._clarification_binding = None
        self.state.pop('plan_facts', None)
        self.state.update(task=None, task_sha256=None, plan=None, run=None, interpretation=None,
                          clarification=self.state.get('clarification') if answering else None,
                          clarification_resubmit_required=False,
                          readiness=None, task_confirmed=False, selected_run_id='', events=[], last_seq=0,
                          evidence=[], images={}, request_text=text, busy=True,
                          phase='interpreting' if 'text' in body else 'request',
                          interpretation_started_at=datetime.now(timezone.utc).isoformat() if 'text' in body else None,
                          message=message, error=None, improvement_options=None, improvement=None, improvement_history=[],
                          timeline=None, progress=None, evidence_total=None, evidence_next_cursor=None, evidence_export=None)
        self.state['improvement_images'] = {}
        self.state['improvement_error'] = None
        self._interpretation_poll_error = None
        submitted_context = self._clarification_context()
        self._emit()
        def receive(data):
            task = data.get('task')
            if task is None:
                clarification = data.get('clarification')
                if not isinstance(clarification, dict) or not isinstance(clarification.get('question'), str):
                    raise ValueError(_ui('request.clarification_format', 'The follow-up question has an invalid format.'))
                self.state.update(clarification=clarification, interpretation=data.get('interpretation'),
                                  readiness=data.get('readiness'), busy=False, phase='clarification', interpretation_started_at=None,
                                  message=_ui('clarification','Answer the question, then submit the request again.'))
                self._clarification_binding = submitted_context
            else:
                self._valid(task, 'task')
                if task['inputs'] != [{'input_id': self.state['input']['input_id'], 'kind': self.state['input']['kind']}]:
                    raise ValueError(_ui('request.task_input_mismatch', "The task's file or file type differs from the selected file."))
                self._clarification_binding = None
                self.state.update(task=task, task_sha256=self._task_response_sha256(data, task),
                                  interpretation=data.get('interpretation'), clarification=None, busy=False,
                                  phase='confirm', interpretation_started_at=None, message=_ui('interpretation_ready','Review the conditions and assumptions, then create a plan.'))
            diagnostic = getattr(self, '_interpretation_poll_error', None)
            if diagnostic and diagnostic[0] == self._epoch and self.state.get('error') is diagnostic[1]:
                self.state['error'] = None
            self._interpretation_poll_error = None
            self._emit()
        def rejected(error):
            if error.get('code') in ('clarification_not_found', 'clarification_expired', 'clarification_mismatch'):
                self._clarification_binding = None
                self.state.update(clarification=None, clarification_resubmit_required=True)
            return False
        self._request('POST', '/api/v1/tasks', receive, body=body, epoch=self._epoch, on_error=rejected)

    @Slot()
    def stopWaitingForInterpretation(self):
        """Stop this client wait; a remote LLM request may still finish remotely."""
        key = 'POST/api/v1/tasks'
        reply = self._requests.get(key)
        if (self._closed or self.state.get('phase') != 'interpreting' or reply is None
                or reply.property('efantas_interpretation') is not True):
            return
        self._finish_interpretation_wait()
        self.state.update(error=None, message=_ui('request.wait_stopped', 'Stopped waiting for interpretation. The server may still be processing the LLM request. Review the request before sending it again.'))
        self._emit()

    def _finish_interpretation_wait(self):
        """Invalidate only the interpretation wait on cancellation or loss."""
        if self.state.get('phase') != 'interpreting':
            return False
        key = 'POST/api/v1/tasks'
        reply = self._requests.get(key)
        # Invalidate callbacks before abort(), which can emit finished inline.
        # Do not cancel a run, model command or capture session.
        self._epoch += 1
        self._task_binding_generation += 1
        self.state.update(busy=False, phase='request', interpretation_started_at=None,
                          message=_ui('request.wait_interrupted', 'The connection changed, so the app stopped waiting for interpretation. Check the connection before sending the request again.'))
        if reply is not None and reply.property('efantas_interpretation') is True:
            self._requests.pop(key, None)
            self._posting.discard(key)
            reply.abort()
        return True

    def _clarification_context(self):
        item = self.state.get('input') or {}
        return json.dumps([self.state.get('server_instance_id'), item.get('input_id'), item.get('kind'),
                           self.state.get('request_text', '').strip(), self.state.get('task_options') or {},
                           (self.state.get('reference_input') or {}).get('input_id')],
                          sort_keys=True, ensure_ascii=True)

    @Slot(str)
    def submitText(self, text):
        self.submitTextWithProfile(text, 'auto')

    @Slot(str, str)
    def submitTextWithProfile(self, text, profile):
        self._submit_interpretation(text, profile)

    @Slot(str, str, str)
    def submitClarificationWithProfile(self, text, reply, profile):
        # Keep the original request intact. The server owns how clarification
        # replies are joined to it, including languages and unsupported parts.
        if (not self.state.get('clarification') or text != self.state.get('request_text')
                or self._clarification_binding is not None and self._clarification_binding != self._clarification_context()
                or self.state.get('clarification_resubmit_required')
                or not isinstance(reply, str) or not reply.strip() or len(reply) > 8000):
            self._error('clarification_invalid', _ui('request.clarification_invalid', 'Check the original request and your explanation, then send it again.'))
            return
        self._submit_interpretation(text, profile, reply=reply.strip())

    @Slot(str, str, str)
    def submitClarificationChoiceWithProfile(self, text, raw, profile):
        try:
            if not isinstance(text, str) or not isinstance(raw, str) or len(raw) > 8192:
                raise ValueError()
            answer = json.loads(raw)
            current = self.state.get('clarification')
            choices = clarification_choices(self.state.get('capabilities'), current)
            if (not isinstance(answer, dict) or set(answer) - {'clarification_id', 'option_id', 'reply'}
                    or choices is None or answer.get('clarification_id') != current['clarification_id']
                    or text.strip() != self.state.get('request_text', '').strip()
                    or self._clarification_binding != self._clarification_context()
                    or self.state.get('clarification_resubmit_required')):
                raise ValueError()
            option = answer.get('option_id')
            reply = answer.get('reply', '')
            if (option is not None and not any(row['option_id'] == option for row in choices)
                    or not isinstance(reply, str) or len(reply) > 500 or not (option or reply.strip())):
                raise ValueError()
            answer = {**answer, 'reply': reply.strip()}
        except (ValueError, TypeError, KeyError, RecursionError):
            self._error('clarification_invalid', _ui('request.clarification_invalid', 'Check the original request and your explanation, then send it again.'))
            return
        self._submit_interpretation(text, profile, answer=answer)

    def _submit_interpretation(self, text, profile, *, reply=None, answer=None):
        if not self._write_ready():
            return
        # Attempting to replace the request revokes prior execution consent,
        # even when local validation rejects the replacement. Keep the old
        # documents visible as context, never as an approved executable plan.
        self._approval = None
        self.state['task_confirmed'] = False
        support = interpretation_profiles(self.state['capabilities'])
        if profile not in LLM_PROFILES or profile not in support['profiles']:
            self._error('llm_profile_not_supported', _ui('request.profile_unsupported', 'Choose an interpretation method that the server reports as supported.'),
                        details={'supported': support['profiles']})
            return
        if not support['available'].get(profile):
            self._error('local_llm_unavailable' if profile == 'local' else 'llm_profile_unavailable',
                        _ui('request.local_unavailable', "Prepare the connected server's local LLM first. You can check it under Local LLM in app settings.") if profile == 'local'
                        else _ui('request.profile_unavailable', 'The server reported that this interpretation method is unavailable. Check the connection settings.'),
                        details={'profile': profile, 'settings_section': 'local-llm' if profile == 'local' else 'llm'})
            return
        if not self.state['input']:
            self._error('input_required', _ui('request.input_required', 'Choose a photo or video first.'))
            return
        text = text.strip()
        if not text or len(text) > 8000:
            self._error('request_invalid', _ui('request.too_long', 'Keep the request within 8,000 characters.'))
            return
        self.state['request_llm'] = profile
        body = {'text': text, 'input_id': self.state['input']['input_id']}
        if reply is not None:
            body['reply'] = reply
        if answer is not None:
            body.update(answer)
        body.update(self.state.get('task_options') or {})
        if support['declared']:
            body['llm'] = profile
        self._new_task(body, text)

    @Slot(str)
    def submitForm(self, raw):
        if not self._write_ready():
            return
        self._approval = None
        self.state['task_confirmed'] = False
        if not self.state['input']:
            self._error('input_required', _ui('request.input_required', 'Choose a photo or video first.'))
            return
        try:
            if len(raw) > 16384:
                raise ValueError(_ui('form.too_long', 'The form content is too long.'))
            form = json.loads(raw)
            if not isinstance(form, dict):
                raise ValueError(_ui('form.invalid', 'Check the form content.'))
            options = dict(self.state.get('task_options') or {})
            options.update({key: form[key] for key in ('selection', 'example', 'identity') if key in form})
            task = make_task(self.state['input']['input_id'], form, self.state['capabilities'], input_kind=self.state['input']['kind'])
            self._task_references(task, options)
            self._valid(task, 'task')
        except (ValueError, TypeError, AttributeError) as error:
            self._error('form_invalid', str(error))
            return
        self._new_task({'task_spec': task}, task['request'])

    def _task_references(self, task, options):
        role = task['output'].get('role_id')
        declarations = (self.state['capabilities'] or {}).get('special_conditions', {})
        additions = []
        for key, value in options.items():
            if not value:
                continue
            attribute = 'selected' if key == 'selection' else key
            if attribute == 'identity':
                if not isinstance((self.state['capabilities'] or {}).get('identity'), dict):
                    raise ValueError(_ui('reference.identity_unsupported', 'The server does not provide person identification settings.'))
                _id(value)
            elif not isinstance(declarations.get(attribute), dict):
                raise ValueError(_ui('reference.condition_unsupported', 'The server does not offer this reference condition.'))
            if not isinstance(value, str) or len(value) > 512:
                raise ValueError(_ui('reference.condition_value', 'Check the reference condition value.'))
            if key == 'selection':
                rid, oid = value.rsplit(':', 1)
                run = self._selection_runs.get(rid) or self.state.get('run') or {}
                if run.get('run_id') != rid or run.get('server_instance_id') != self.state['server_instance_id'] or not any(
                    row.get('kind') == 'detection' and (row.get('object_ref') or {}).get('object_id') == oid
                    for row in (run.get('result') or {}).get('data', {}).get('items', [])):
                    raise ValueError(_ui('reference.current_server_target', 'Choose a target from a run result on the current server.'))
            if key == 'example' and value.split('#', 1)[0] != (self.state.get('reference_input') or {}).get('input_id'):
                raise ValueError(_ui('reference.app_image', 'Choose a reference image registered in this app.'))
            additions.append({'condition_id': 'app_' + attribute, 'role_id': role, 'kind': 'attribute',
                              'attribute': attribute, 'operator': 'equals', 'value': value})
        if additions:
            task['conditions'].extend(additions)
            exprs = [{'op': 'condition', 'condition_id': item['condition_id']} for item in additions]
            if task.get('match'):
                exprs.insert(0, task['match']['expr'])
            task['match'] = {'semantics': 'strict', 'expr': exprs[0] if len(exprs) == 1 else {'op': 'all', 'args': exprs}}

    @Slot()
    def confirmTask(self):
        if not self._write_ready():
            return
        task = self.state['task']
        if not task:
            self._error('task_required', _ui('request.task_required', 'Register a photo and a request first.'))
            return
        self._approval = None
        self.state.pop('plan_facts', None)
        self.state.update(plan=None, busy=True, phase='planning', task_confirmed=True,
                          message=_ui('planning','Creating a plan from the reviewed conditions.'))
        epoch = self._epoch
        task_id = task['task_id']
        def receive(data):
            plan, readiness = data.get('plan'), data.get('readiness')
            if not isinstance(readiness, dict) or readiness.get('state') not in ('ready', 'needs_setup', 'needs_clarification', 'unsupported'):
                raise ValueError(_ui('plan.readiness_invalid', 'The run readiness could not be verified.'))
            if plan is not None:
                self._valid(plan, 'plan')
                if plan['task_id'] != task_id or [{key: item[key] for key in ('input_id', 'kind')} for item in plan['inputs']] != task['inputs']:
                    raise ValueError(_ui('plan.task_mismatch', 'The plan does not match the reviewed request and file type.'))
                if plan['readiness'] != readiness:
                    raise ValueError(_ui('plan.readiness_mismatch', "The plan's readiness does not match."))
                self._approval = (task_id, plan['plan_id'], plan['plan_revision'], self.state['server_instance_id'], epoch)
            self._remember_plan_facts(data, plan)
            self.state.update(plan=plan, readiness=readiness, busy=False, phase='plan',
                              message=_ui('plan_ready','Review the plan and readiness before starting.'))
            self._emit()
        self._emit()
        self._request('POST', '/api/v1/plans', receive, body={'task_id': task_id}, epoch=epoch)

    @Slot(str)
    def editPlan(self, raw):
        if not self._write_ready():
            return
        self._approval = None
        try:
            plan, task = self.state['plan'], self.state['task']
            if not plan or not task or plan['task_id'] != task['task_id']:
                raise ValueError(_ui('plan.create_first', 'Create a plan first.'))
            if self.state['run'] and self.state['run']['state'] in ACTIVE:
                raise ValueError(_ui('plan.edit_after_run', 'Edit the plan after the current analysis finishes.'))
            declaration = (self.state['capabilities'] or {}).get('plan_edits')
            allowed = declaration.get('allowed') if isinstance(declaration, dict) else None
            if not isinstance(allowed, dict):
                raise ValueError(_ui('plan.edit_unsupported', 'This server does not support plan edits.'))
            if not isinstance(raw, str) or len(raw) > 8192:
                raise ValueError(_ui('plan.edit_too_long', 'The edit is too long.'))
            overrides = json.loads(raw)
            if not isinstance(overrides, dict) or not overrides or set(overrides) - {'detector', 'score_min', 'verifier', 'duration_s'} or set(overrides) - set(allowed):
                raise ValueError(_ui('plan.edit_allowed_only', 'Edit only the settings that the server allows.'))
            detector = next((node for node in plan['nodes'] if node.get('block') in ('detect', 'detect.open', 'detect.hf', 'detect.example', 'track.video')), None)
            current = {'detector': (detector or {}).get('params', {}).get('detector') if detector and detector['block'] == 'track.video'
                       else {'detect.open': 'open', 'detect.hf': 'hf', 'detect.example': 'example'}.get((detector or {}).get('block'), 'coco'),
                       'score_min': (detector or {}).get('params', {}).get('score_min'),
                       'verifier': any(node.get('block') == 'attribute.clip' and node.get('params', {}).get('verifier') for node in plan['nodes'])}
            if any(ref.get('kind') in ('video', 'camera', 'screen') for ref in plan['inputs']):
                if 'verifier' in overrides:
                    raise ValueError(_ui('plan.video_verifier', 'Attribute verification is not yet supported for video. Edit only the detection method and score threshold.'))
                current.pop('verifier')
            source = next((node for node in plan['nodes'] if node.get('block') == 'source.session'), None)
            if source:
                current['duration_s'] = source.get('params', {}).get('duration_s', allowed.get('duration_s', {}).get('default', 20))
            elif 'duration_s' in overrides:
                raise ValueError(_ui('plan.duration_live_only', 'The watch duration can be edited only for live session inputs.'))
            if 'detector' in overrides and overrides['detector'] != current['detector'] and 'score_min' not in overrides:
                defaults = (allowed.get('score_min') or {}).get('defaults', {})
                if not isinstance(defaults, dict) or overrides['detector'] not in defaults:
                    raise ValueError(_ui('plan.score_defaults', 'This server does not provide a default score for each detection method. Choose the score threshold as well.'))
                overrides['score_min'] = defaults[overrides['detector']]
            # Backend rebuilds from defaults; send current selections together
            # so changing one control never re-enables another one silently.
            overrides = {**{key: value for key, value in current.items() if key in allowed
                             and (key != 'detector' or value in allowed[key].get('values', []))}, **overrides}
            for key, value in overrides.items():
                spec = allowed[key]
                if not isinstance(spec, dict):
                    raise ValueError(_ui('plan.edit_spec', "The server's editable settings could not be verified."))
                if key == 'detector' and (value not in ('coco', 'open', 'hf', 'example') or value not in spec.get('values', [])):
                    raise ValueError(_ui('plan.detector', 'Choose a registered model or open vocabulary as the detection method.'))
                if key == 'verifier' and (type(value) is not bool or value not in spec.get('values', [])):
                    raise ValueError(_ui('plan.verifier', 'Choose whether to use condition verification.'))
                if key == 'score_min' and (type(value) not in (int, float) or not max(.1, spec.get('min', .1)) <= value <= min(.9, spec.get('max', .9))):
                    raise ValueError(_ui('plan.score_range', 'Enter a detection score threshold from 0.1 to 0.9.'))
                if key == 'duration_s' and (type(value) not in (int, float) or not math.isfinite(value) or not spec.get('min', 5) <= value <= spec.get('max', 600)):
                    raise ValueError(_ui('plan.duration_range', 'Enter a watch duration within the range that the server allows.'))
        except (ValueError, TypeError, KeyError) as error:
            self._error('plan_edit_invalid', str(error))
            return
        epoch, revision, plan_id, task_id = self._epoch, plan['plan_revision'], plan['plan_id'], task['task_id']
        self.state.update(busy=True, phase='planning', message=_ui('plan_updating','Updating the plan with the edited settings.'), error=None)
        self._emit()
        def receive(data):
            value, readiness = data.get('plan'), data.get('readiness')
            if not isinstance(readiness, dict) or readiness.get('state') not in ('ready', 'needs_setup', 'needs_clarification', 'unsupported'):
                raise ValueError(_ui('plan.edit_readiness', "The updated plan's readiness could not be verified."))
            if value is not None:
                self._valid(value, 'plan')
                if (value['plan_id'] != plan_id or value['plan_revision'] != revision + 1 or value['task_id'] != task_id
                        or value['inputs'] != plan['inputs'] or value['readiness'] != readiness):
                    raise ValueError(_ui('plan.edit_mismatch', 'The updated plan does not match the original request and image, or the new version.'))
            self._remember_plan_facts(data, value)
            self.state.update(plan=value, readiness=readiness, busy=False, phase='plan', run=None,
                              selected_run_id='', events=[], last_seq=0, evidence=[], images={},
                              improvement_options=None, improvement=None, improvement_history=[], improvement_images={}, improvement_error=None,
                              message=_ui('plan_updated','Review and approve the updated plan.') if value else _ui('plan_unavailable','This proposed plan cannot run. Check readiness and create a new plan.'))
            self._emit()
        self._request('POST', '/api/v1/plans', receive, body={'task_id': task_id, 'plan_id': plan_id,
                      'expected_base_revision': revision, 'expected_server_instance_id': self.state['server_instance_id'],
                      'overrides': overrides}, epoch=epoch)

    def _latest_plan_after_conflict(self, details):
        plan, task = self.state['plan'], self.state['task']
        latest = details.get('latest_revision')
        if not plan or not task or type(latest) is not int or latest <= plan['plan_revision']:
            return
        def receive(data):
            value = self._valid(data.get('plan'), 'plan')
            if value['plan_id'] != plan['plan_id'] or value['plan_revision'] != latest or value['task_id'] != task['task_id'] or value['inputs'] != plan['inputs']:
                raise ValueError(_ui('plan.latest_mismatch', 'The new plan does not match the selected request and image.'))
            self._approval = None
            self._remember_plan_facts(data, value)
            self.state.update(plan=value, readiness=value['readiness'], busy=False, phase='plan', run=None,
                              selected_run_id='', events=[], last_seq=0, evidence=[], images={},
                              improvement_options=None, improvement=None, improvement_history=[], improvement_images={}, improvement_error=None,
                              message=_ui('plan_other_update','A newer plan was loaded from another screen. Review it before selecting it again.'))
            self._emit()
        self._request('GET', f'/api/v1/plans/{_id(plan["plan_id"])}?revision={latest}', receive, epoch=self._epoch)

    def _remember_plan_facts(self, data, plan):
        # Absence means an older server. A present but invalid/unknown value
        # must stay distinct so display code cannot revive a prose heuristic.
        self.state.pop('plan_facts', None)
        if 'plan_facts' not in data:
            return
        facts = data['plan_facts']
        valid = (isinstance(plan, dict) and isinstance(facts, dict)
                 and facts.get('plan_id') == plan.get('plan_id')
                 and type(facts.get('plan_revision')) is int
                 and facts['plan_revision'] == plan.get('plan_revision')
                 and type(facts.get('excluded_references')) is int and facts['excluded_references'] >= 0)
        self.state['plan_facts'] = dict(facts) if valid else None
        if valid and 'excluded_by' in facts and facts['excluded_by'] not in ('collect_enabled', 'collected_realtime_enabled'):
            # Keep the measured exclusion count but never assign an old-server
            # cause to a new, unknown or malformed reason. Presence is significant.
            self.state['plan_facts']['excluded_by'] = None

    @Slot()
    def confirmPlan(self):
        if not self._write_ready():
            return
        plan, task = self.state['plan'], self.state['task']
        if not plan or not task or plan['task_id'] != task['task_id'] or plan['readiness']['state'] != 'ready':
            self._error('plan_not_ready', _ui('plan.not_ready', 'Create a runnable plan first.'))
            return
        self._approval = (task['task_id'], plan['plan_id'], plan['plan_revision'], self.state['server_instance_id'], self._epoch)
        self.state.update(message=_ui('plan_approved','Plan approved. Start analysis when ready.'), error=None)
        self._emit()

    @Slot()
    def startRun(self):
        if not self._write_ready():
            return
        plan, task = self.state['plan'], self.state['task']
        if not plan or not task or plan['readiness']['state'] != 'ready' or self._approval != (
                task['task_id'], plan['plan_id'], plan['plan_revision'], self.state['server_instance_id'], self._epoch):
            self._error('plan_not_confirmed', _ui('plan.not_confirmed', 'Review the request and create a runnable plan first.'))
            return
        if self.state['run'] and self.state['run']['state'] in ACTIVE:
            self._error('run_active', _ui('run.active', 'Run again after the current analysis finishes.'))
            return
        command_id = uuid4().hex
        command = {'kind': 'start', 'identity': self.identity, 'server_instance_id': self.state['server_instance_id'],
                   'command_id': command_id, 'path': '/api/v1/runs',
                   'body': {'plan_id': plan['plan_id'], 'expected_plan_revision': plan['plan_revision'],
                            'command_id': command_id, 'expected_server_instance_id': self.state['server_instance_id']}}
        if self._save_command(command):
            self._send_command()

    def _send_command(self):
        command = self._command
        if self._legacy_cancel():
            self._error('cancel_confirmation_required', _ui('run.legacy_cancel', 'A stop request from an earlier app version lacks server details. Check the server, then request the stop again.'))
            return
        if self._legacy_improvement():
            self._error('improvement_recovery_required', _ui('improvement.legacy_command', 'A review command from an earlier app version lacks server or quote details. Check its result first.'))
            return
        self.state.update(busy=True, message=_ui('command_checking','Checking the command result on the server.'), error=None)
        self._emit()
        def receive(data):
            if command['kind'] == 'quick_answer':
                job = self._checked_quick(data.get('quick_answer'), command=command)
                if not self._clear_command():
                    return
                self.state.update(quick_answer=job, busy=False, quick_error=None,
                                  message=_ui('quick_status','Check the external LLM answer. It is separate from analysis evidence.'))
                self._remember_quick(job)
                self.listQuickAnswers()
                self._emit()
                return
            if command['kind'] == 'improvement':
                job = self._checked_improvement(data.get('improvement'), command['run_id'], command=command)
                if not self._remember_improvement(job) or not self._clear_command():
                    return
                self.state['busy'] = False
                if self.state['selected_run_id'] == job['run_id']:
                    self.state.update(improvement=job, improvement_history=self._improvement_history(job['run_id']),
                                      message=_ui('improvement_status','Review the improvement record. The original analysis result is unchanged.'))
                    self._emit()
                else:
                    self._select_run(job['run_id'])
                return
            run = self._valid(data.get('run'), 'run')
            if run['server_instance_id'] != command['server_instance_id']:
                raise ValueError(_ui('run.command_server', 'The command and the run are on different servers.'))
            if command['kind'] == 'start' and (run['command_id'] != command['command_id'] or
                    run['plan_id'] != command['body']['plan_id'] or run['plan_revision'] != command['body']['expected_plan_revision']):
                raise ValueError(_ui('run.command_mismatch', 'The command and run details do not match.'))
            if command['kind'] == 'cancel' and run['run_id'] != command['run_id']:
                raise ValueError(_ui('run.cancel_mismatch', "The stopped run's ID does not match."))
            if not self._clear_command():
                return
            self.state['busy'] = False
            if self.state['selected_run_id'] != run['run_id']:
                self.state.update(selected_run_id=run['run_id'], events=[], last_seq=0, evidence=[], images={})
            self._accept_run(run)
            self._list_runs()
        self._request('POST', command['path'], receive, body=command['body'], command=True, key='command')

    @Slot()
    def resendCommand(self):
        if not self._write_ready(resend=True) or not self._command:
            return
        if self._command['kind'] == 'quick_answer':
            self._error('quick_recovery_required', _ui('quick.recovery_required', 'Check the record of the external transfer command first. The same request was not sent again.'))
            return
        if self._command['server_instance_id'] != self.state['server_instance_id']:
            self._error('command_server_mismatch', _ui('run.command_server_reconnect', 'Reconnect to the server that received the command.'))
            return
        self._send_command()

    @Slot()
    def replaceLegacyCancel(self):
        """Explicit migration: read the old run, then issue a fresh bound command."""
        if not self._write_ready(resend=True) or not self._legacy_cancel():
            return
        old = self._command
        if old['server_instance_id'] != self.state['server_instance_id']:
            self._error('command_server_mismatch', _ui('run.cancel_server_reconnect', 'Reconnect to the original server that received the stop request.'))
            return
        self.state.update(busy=True, message=_ui('run.cancel_checking', 'Checking the run to stop on the original server.'), error=None)
        self._emit()
        def verified(data):
            run = self._valid(data.get('run'), 'run')
            if run['run_id'] != old['run_id'] or run['server_instance_id'] != old['server_instance_id']:
                raise ValueError(_ui('run.legacy_cancel_mismatch', 'The run or server for the earlier stop request does not match.'))
            if run['state'] not in ACTIVE or run['state'] == 'cancelling':
                if self._clear_command():
                    self.state.update(busy=False, selected_run_id=run['run_id'], events=[], last_seq=0,
                                      evidence=[], images={})
                    self._accept_run(run)
                return
            command_id = uuid4().hex
            command = {**old, 'command_id': command_id,
                       'body': {'command_id': command_id, 'reason': _app_locale.legacy_text('c187.native.photo_tasks.b0e657b2b811'),
                                'expected_server_instance_id': old['server_instance_id']}}
            if self._save_command(command):
                self._send_command()
        self._request('GET', '/api/v1/runs/' + _id(old['run_id']), verified, key='legacy-cancel')

    @Slot()
    def cancelRun(self):
        if not self._write_ready():
            return
        run = self.state['run']
        if not run:
            self._error('run_required', _ui('run.cancel_choose', 'Choose the run to stop first.'))
            return
        if run['server_instance_id'] != self.state['server_instance_id']:
            self._error('server_instance_mismatch', _ui('run.cancel_server_mismatch', 'The selected run belongs to a different server. Check the original server.'))
            return
        if run['state'] not in ACTIVE:
            self.state['message'] = _ui('already_finished','This run has finished. Its existing result is shown.')
            self._emit()
            return
        command_id = uuid4().hex
        command = {'kind': 'cancel', 'identity': self.identity, 'server_instance_id': self.state['server_instance_id'],
                   'command_id': command_id, 'run_id': _id(run['run_id']), 'path': '/api/v1/runs/' + run['run_id'] + '/cancel',
                   'body': {'command_id': command_id, 'reason': _app_locale.legacy_text('c187.native.photo_tasks.b0e657b2b811'),
                            'expected_server_instance_id': self.state['server_instance_id']}}
        if self._save_command(command):
            self._send_command()

    @Slot(str)
    def selectRun(self, run_id):
        if self.busy:
            return
        try:
            _id(run_id)
        except ValueError as error:
            self._error('run_invalid', str(error))
            return
        if not any(run['run_id'] == run_id for run in self.state['runs']):
            self._error('run_not_listed', _ui('run.not_listed', "Choose from the server's run list."))
            return
        self._select_run(run_id)

    def _select_run(self, run_id):
        self._clear_selection()
        self.state.update(selected_run_id=run_id, phase='running', message=_ui('status.loading_run', 'Loading the run record.'), error=None)
        self._fetch_run(run_id, self._epoch, restore=True)
        self._emit()

    def _fetch_run(self, run_id, epoch, restore=False):
        def receive(data):
            run = self._valid(data.get('run'), 'run')
            if run['run_id'] != run_id:
                raise ValueError(_ui('run.response_mismatch', 'The response does not match the selected run.'))
            self._accept_run(run)
            if restore:
                self._restore_documents(run, epoch)
        self._request('GET', '/api/v1/runs/' + _id(run_id), receive, key='run:' + run_id, epoch=epoch)

    def _accept_run(self, run):
        if run['server_instance_id'] != self.state['server_instance_id']:
            raise ValueError(_ui('run.server_mismatch', "The run's server information does not match."))
        self._checked_video_result(run)
        self.state.update(run=run, phase='running' if run['state'] in ACTIVE else 'result',
                          readiness=run['readiness'], message=_ui('status.checking_run', 'Checking the analysis status.') if run['state'] in ACTIVE else _ui('status.review_results', 'Review the results.'))
        # A run in progress stays current on every page (watch): one whose start answer came after the user left the
        # analysis pages, when the poll had already stopped, is followed from now on too.
        if self._run_in_progress() and not self._closed and not self.poll.isActive():
            self.poll.start()
        self.state['improvement_history'] = self._improvement_history(run['run_id'])
        if run.get('state') == 'succeeded':
            self._selection_runs[run['run_id']] = run
            while len(self._selection_runs) > 12:
                self._selection_runs.pop(next(iter(self._selection_runs)))
        if (run.get('error') or {}).get('code') == 'config_changed':
            self._approval = None
            self.state['message'] = _ui('config_changed','The model or settings changed after planning. Review the request and create a new plan.')
        active = next((j for iid, j in self._improvement_jobs.items() if self._improvement_origins.get(iid) == self.state['server_instance_id']
                       and j['run_id'] == run['run_id'] and j['state'] == 'running'), None)
        if active:
            self.state['improvement'] = active
        epoch, run_id = self._epoch, run['run_id']
        def events(data):
            rows = data.get('events')
            last = data.get('last_seq')
            if not isinstance(rows, list) or type(last) is not int or len(rows) > 5000:
                raise ValueError(_ui('progress.format', 'The progress records have an invalid format.'))
            existing = {item['seq']: item for item in self.state['events']}
            for row in rows:
                if not isinstance(row, dict) or type(row.get('seq')) is not int or row['seq'] < 1:
                    raise ValueError(_ui('progress.order', 'The progress records are out of order.'))
                if row['seq'] > last:
                    raise ValueError(_ui('progress.last_seq', 'The last progress sequence number is earlier than the records in the response.'))
                if row.get('type') == 'progress':
                    self._checked_progress(run, row)
                    session = run['run_id']
                    if row.get('session_id') is not None and row['session_id'] != session:
                        raise ValueError(_ui('progress.session', "The progress record's session differs from the selected input."))
                    previous = self.state.get('progress')
                    if not previous or row['seq'] > previous['seq']:
                        self.state['progress'] = row
                if row['seq'] in existing and existing[row['seq']] != row:
                    raise ValueError(_ui('progress.changed', 'A progress record with the same sequence number changed.'))
                existing[row['seq']] = row
            self.state['events'] = sorted(existing.values(), key=lambda item: item['seq'])[-300:]
            self.state['last_seq'] = max(self.state['last_seq'], last)
            self._emit()
        self._request('GET', f'/api/v1/runs/{_id(run_id)}/events?after={self.state["last_seq"]}', events,
                      key='events:' + run_id, epoch=epoch)
        if run.get('result') and not self.state['evidence']:
            self._read_evidence(run, epoch)
        if run.get('result') and self.state.get('timeline') is None and any('track_ref' in row for row in run.get('result', {}).get('data', {}).get('items', [])):
            self.refreshTimeline()
        self._emit()

    @staticmethod
    def _checked_progress(run, row):
        nodes = run.get('node_states', [])
        node_ids = {node.get('node_id') for node in nodes if isinstance(node, dict)} if isinstance(nodes, list) else set(nodes)
        if row.get('node_id') not in node_ids or row.get('unit') != 'samples' or type(row.get('done')) is not int:
            raise ValueError(_ui('progress.node', "The progress record's block or unit could not be verified."))
        if row.get('input_id') is not None and row['input_id'] not in run['input_ids']:
            raise ValueError(_ui('progress.input', "The progress record's input differs from the selected run."))
        # Camera/screen session ID belongs to the live input; file video uses
        # the run ID. The selected input supplies the live binding below.
        for key in ('done', 'tracks', 'frames_read'):
            if key in row and (type(row[key]) is not int or row[key] < 0):
                raise ValueError(_ui('progress.counts', "The progress record's processed count could not be verified."))
        total = row.get('total')
        if total is not None and (type(total) is not int or total < 0 or row.get('done', 0) > total):
            raise ValueError(_ui('progress.total', "The progress record's total could not be verified."))
        for key in ('pts_s', 'effective_fps'):
            if key in row and (type(row[key]) not in (int, float) or not math.isfinite(row[key]) or row[key] < 0):
                raise ValueError(_ui('progress.time', "The progress record's time information could not be verified."))

    def _restore_documents(self, run, epoch):
        def task(data):
            value = self._valid(data.get('task'), 'task')
            if value['task_id'] != run['task_id'] or [item['input_id'] for item in value['inputs']] != run['input_ids']:
                raise ValueError(_ui('run.task_mismatch', 'The run and request details do not match.'))
            item = self.state['input']
            if item and any(ref['kind'] != item['kind'] for ref in value['inputs']):
                raise ValueError(_ui('run.task_kind', "The run's request has a different file type."))
            self.state.update(task=value, task_sha256=self._task_response_sha256(data, value), request_text=value['request'])
            self._emit()
        def plan(data):
            value = self._valid(data.get('plan'), 'plan')
            if (value['plan_id'] != run['plan_id'] or value['plan_revision'] != run['plan_revision'] or value['task_id'] != run['task_id']
                    or [ref['input_id'] for ref in value['inputs']] != run['input_ids']):
                raise ValueError(_ui('run.plan_mismatch', 'The run and plan details do not match.'))
            item = self.state['input']
            if item and any(ref['kind'] != item['kind'] for ref in value['inputs']):
                raise ValueError(_ui('run.plan_kind', "The run's plan has a different file type."))
            self.state['plan'] = value
            self._remember_plan_facts(data, value)
            self._emit()
        self._request('GET', '/api/v1/tasks/' + _id(run['task_id']), task, epoch=epoch)
        self._request('GET', f'/api/v1/plans/{_id(run["plan_id"])}?revision={run["plan_revision"]}', plan, epoch=epoch)
        if len(run['input_ids']) == 1:
            def input_record(data):
                item = data.get('input')
                self._checked_input(item)
                if item['input_id'] != run['input_ids'][0]:
                    raise ValueError(_ui('run.input_invalid', "The run's file information could not be verified."))
                for document in (self.state['task'], self.state['plan']):
                    if document and any(ref['kind'] != item['kind'] for ref in document['inputs']):
                        raise ValueError(_ui('run.input_kind', 'The run documents and the registered file type differ.'))
                self.state['input'] = item
                self._emit()
            self._request('GET', '/api/v1/inputs/' + _id(run['input_ids'][0]), input_record, epoch=epoch)

    def _read_evidence(self, run, epoch):
        if self.state.get('timeline') is None and any('track_ref' in row for row in (run.get('result') or {}).get('data', {}).get('items', [])):
            self.refreshTimeline()
            return
        self._evidence_page(run, epoch, None)

    @Slot()
    def refreshTimeline(self):
        run = self.state.get('run')
        if not run or not run.get('result'):
            return
        epoch = self._epoch
        def receive(data):
            timeline = self._checked_timeline(run, data.get('timeline'))
            self.state['timeline'] = timeline
            self._emit()
            if not self.state['evidence']:
                self._evidence_page(run, epoch, None)
        def absent(error):
            if error.get('code') == 'timeline_not_available':
                self.state['timeline'] = None
                self._emit()
                self._evidence_page(run, epoch, None)
                return True
            return False
        self._request('GET', '/api/v1/runs/' + _id(run['run_id']) + '/timeline', receive,
                      key='timeline:' + run['run_id'], epoch=epoch, on_error=absent)

    @staticmethod
    def _checked_timeline(run, timeline):
        if (not isinstance(timeline, dict) or timeline.get('run_id') != run['run_id']
                or timeline.get('input_id') not in run['input_ids'] or timeline.get('session_id') != run['run_id']):
            raise ValueError(_ui('timeline.binding', 'The timeline differs from the selected run, input or tracking session.'))
        def time_value(value):
            return type(value) in (int, float) and math.isfinite(value) and value >= 0
        tracks = timeline.get('tracks')
        if not isinstance(tracks, list) or len(tracks) > 2000:
            raise ValueError(_ui('timeline.tracks', "The timeline's target list could not be verified."))
        items = (run.get('result') or {}).get('data', {}).get('items', [])
        detections = [row for row in items if row.get('kind') == 'detection' and row.get('track_ref')]
        allowed = set(run.get('result', {}).get('evidence_ids', []))
        refs = []
        for row in tracks:
            ref = row.get('track_ref') if isinstance(row, dict) else None
            if not isinstance(ref, dict) or ref.get('input_id') != timeline['input_id'] or ref.get('session_id') != run['run_id']:
                raise ValueError(_ui('timeline.track_ref', "The timeline's track IDs do not match."))
            _id(ref.get('track_id')); _id(row.get('object_id'))
            if ref in refs or not any(det.get('track_ref') == ref and (det.get('object_ref') or {}).get('object_id') == row['object_id'] for det in detections):
                raise ValueError(_ui('timeline.track_missing', 'A timeline target is not in the current run result.'))
            refs.append(ref)
            segments = row.get('segments')
            if not isinstance(segments, list) or len(segments) > 20000 or row.get('match') not in ('true', 'false', 'unknown', None) or row.get('counted') not in (True, False, None):
                raise ValueError(_ui('timeline.segments', "The timeline's segments or verdicts have an invalid format."))
            for segment in segments:
                if (not isinstance(segment, dict) or not all(time_value(segment.get(key)) for key in ('start_s', 'end_s', 'pts_s'))
                        or segment['end_s'] < segment['start_s'] or type(segment.get('frame_index')) is not int or segment['frame_index'] < 0
                        or segment.get('evidence_id') is not None and segment['evidence_id'] not in allowed):
                    raise ValueError(_ui('timeline.segment_time', "A timeline segment's time or evidence could not be verified."))
                box = segment.get('bbox')
                if not isinstance(box, list) or len(box) != 4 or not all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in box) or box[2] <= box[0] or box[3] <= box[1]:
                    raise ValueError(_ui('timeline.segment_box', "A timeline segment's target position could not be verified."))
        cuts = timeline.get('scene_cuts', [])
        if not isinstance(cuts, list) or len(cuts) > 20000 or not all(time_value(v) for v in cuts):
            raise ValueError(_ui('timeline.cuts', 'The scene change times could not be verified.'))
        if timeline.get('duration_s') is not None and not time_value(timeline['duration_s']):
            raise ValueError(_ui('timeline.duration', "The timeline's video duration could not be verified."))
        events = timeline.get('events', [])
        if not isinstance(events, list) or len(events) > 20000:
            raise ValueError(_ui('timeline.events_too_many', 'The timeline has too many events.'))
        for row in events:
            if not isinstance(row, dict) or row.get('type') not in ('appeared', 'disappeared', 'reappeared') or not time_value(row.get('pts_s')) or row.get('track_ref') not in refs or row.get('evidence_id') is not None and row['evidence_id'] not in allowed:
                raise ValueError(_ui('timeline.event_mismatch', "A timeline event's time, target or evidence does not match."))
        processed = timeline.get('processed')
        if processed is not None:
            if not isinstance(processed, dict) or type(processed.get('complete')) is not bool:
                raise ValueError(_ui('timeline.processed', "The video's actual processed range could not be verified."))
            for key in ('first_pts_s', 'last_pts_s', 'target_fps', 'effective_fps'):
                if processed.get(key) is not None and not time_value(processed[key]):
                    raise ValueError(_ui('timeline.processed_time', "The processed range's time information could not be verified."))
        return timeline

    @Slot()
    def loadMoreEvidence(self):
        run, cursor = self.state.get('run'), self.state.get('evidence_next_cursor')
        if run and cursor is not None:
            self._evidence_page(run, self._epoch, cursor)

    def _evidence_page(self, run, epoch, cursor):
        def receive(data):
            evidence = data.get('evidence')
            if not isinstance(evidence, list):
                raise ValueError(_ui('evidence.list_format', 'The evidence list has an invalid format.'))
            if len(evidence) > 100:
                raise ValueError(_ui('evidence.page_limit', 'The server exceeded the evidence page limit.'))
            total, next_cursor = data.get('total', len(evidence)), data.get('next_cursor')
            if type(total) is not int or not 0 <= total <= 20000 or next_cursor is not None and (not isinstance(next_cursor, str) or not re.fullmatch(r'[0-9]{1,8}', next_cursor)):
                raise ValueError(_ui('evidence.page_cursor', 'The evidence page total or next position could not be verified.'))
            if next_cursor is not None and int(next_cursor) <= int(cursor or 0):
                raise ValueError(_ui('evidence.cursor_stalled', 'The next evidence page position did not advance.'))
            allowed = set(run.get('result', {}).get('evidence_ids', []))
            checked = []
            for item in evidence:
                self._valid(item, 'evidence')
                evidence_id = _id(item['evidence_id'])
                if (item['run_id'] != run['run_id'] or item['input_id'] not in run['input_ids'] or evidence_id not in allowed
                        or item['uri'] != '/api/v1/evidence/' + evidence_id or not self._video_evidence_matches(run, item, self.state.get('timeline'))):
                    raise ValueError(_ui('evidence.binding', 'The evidence does not match the selected run and server.'))
                checked.append(item)
            existing = self.state['evidence'] if cursor is not None else []
            by_id = {item['evidence_id']: item for item in existing}
            for item in checked:
                if item['evidence_id'] in by_id and by_id[item['evidence_id']] != item:
                    raise ValueError(_ui('evidence.changed', 'The content for the same evidence ID changed.'))
                by_id[item['evidence_id']] = item
            if len(by_id) > 2000:
                raise ValueError(_ui('evidence.too_many', 'There is too much evidence to display. Narrow the analysis scope.'))
            self.state.update(evidence=list(by_id.values()), evidence_total=total, evidence_next_cursor=next_cursor)
            self._emit()
            # Videos can have many representative frames. Fetch only after an
            # explicit track selection rather than decoding previews on arrival.
            items = run.get('result', {}).get('data', {}).get('items', [])
            if cursor is None and not any('track_ref' in row or row.get('scope') in ('unique_tracks', 'appearances') for row in items) and not self._identity_result(run):
                for item in checked[:3]:
                    self._fetch_image(item, epoch)
        path = '/api/v1/runs/' + _id(run['run_id']) + '/evidence?limit=100'
        if cursor is not None:
            path += '&cursor=' + cursor
        self._request('GET', path, receive,
                      key='evidence:' + run['run_id'], epoch=epoch)

    def _fetch_image(self, item, epoch):
        revision = self._face_blur_revision
        self.state['images'].pop(item['evidence_id'], None)
        self.state.setdefault('image_blur', {}).pop(item['evidence_id'], None)
        def receive(raw, headers):
            if revision != self._face_blur_revision:
                return
            if not self._verified_evidence(item):
                self._error('evidence_invalid', _ui('evidence.not_verified', 'This evidence is not verified for the current run. Refresh the list.'))
                return
            blur = image_blur_metadata(headers)
            if (headers.get('x-efantas-evidence-id', item['evidence_id']) != item['evidence_id']
                    or headers.get('x-efantas-run-id', item['run_id']) != item['run_id']
                    or 'x-efantas-evidence-sha256' in headers and headers['x-efantas-evidence-sha256'] != hashlib.sha256(raw).hexdigest()):
                raise ValueError(_ui('evidence.image_mismatch', 'The image differs from the selected evidence or run.'))
            buffer = QBuffer()
            buffer.setData(QByteArray(raw))
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(buffer)
            size = reader.size()
            if not reader.canRead() or size.width() < 1 or size.height() < 1 or size.width() * size.height() > 40000000:
                self._error('evidence_invalid', _ui('evidence.image_size', "The evidence image's format or size could not be verified."))
                return
            if max(size.width(), size.height()) > 2048:
                from PySide6.QtCore import Qt
                reader.setScaledSize(size.scaled(2048, 2048, Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read()
            if image.isNull():
                self._error('evidence_invalid', _ui('evidence.image_unreadable', 'The evidence image cannot be read.'))
                return
            # Re-encode validated raster bytes, never HTML/SVG or arbitrary URLs.
            result = QBuffer()
            result.open(QIODevice.OpenModeFlag.WriteOnly)
            if not image.save(result, 'JPEG'):
                self._error('evidence_invalid', _ui('evidence.image_display', 'The evidence image cannot be displayed.'))
                return
            images = self.state['images']
            images.pop(item['evidence_id'], None)
            images[item['evidence_id']] = 'data:image/jpeg;base64,' + base64.b64encode(bytes(result.data())).decode('ascii')
            self.state.setdefault('image_blur', {})[item['evidence_id']] = blur
            while len(images) > 6:
                removed = next(iter(images)); images.pop(removed)
                self.state['image_blur'].pop(removed, None)
            self._emit()
        def failed(error):
            if revision != self._face_blur_revision:
                return True
            return False
        # The server selects the current app-screen rule. In particular an
        # identification view may intentionally preserve the target's face.
        # The separate save action still requests a strictly blurred copy.
        self._request('GET', item['uri'], receive, limit=MAX_EVIDENCE_BYTES, image=True,
                      image_headers=True, epoch=epoch, on_error=failed)

    @Slot()
    def invalidateFaceBlurImages(self):
        """A changed policy invalidates data URLs and outstanding image reads."""
        self._face_blur_revision += 1
        self.state.update(images={}, image_blur={}, confirmation_images={}, confirmation_image_blur={},
                          improvement_images={}, improvement_image_blur={})
        # Quotes contain a blur-specific consent binding. Require a fresh quote
        # and explicit approval; never silently resend an external request.
        self.state.update(quick_quote=None, improvement_options=None)
        self._quick_binding = None
        self.state['confirmation'] = None
        QTimer.singleShot(0, self.confirmation_client.refresh)
        # The same app owns legacy event thumbnails and embedded server tabs.
        # Clear their display caches too; this fan-out only reads existing views.
        window = self.parent()
        for name in ('api_client', 'server_tools'):
            invalidate = getattr(getattr(window, name, None), 'invalidateFaceBlurImages', None)
            if callable(invalidate):
                invalidate()
        self._emit()

    def _verified_evidence(self, item):
        run = self.state['run'] or {}
        return bool(item in self.state['evidence'] and item.get('run_id') == self.state['selected_run_id'] == run.get('run_id')
                    and item.get('input_id') in run.get('input_ids', [])
                    and item.get('evidence_id') in run.get('result', {}).get('evidence_ids', [])
                    and item.get('uri') == '/api/v1/evidence/' + item.get('evidence_id', '')
                    and self._video_evidence_matches(run, item, self.state.get('timeline')))

    @staticmethod
    def _identity_result(run):
        return any(row.get('kind') == 'attribute' and row.get('attribute') == 'identity'
                   for row in (run.get('result') or {}).get('data', {}).get('items', []))

    @staticmethod
    def _checked_video_result(run):
        items = (run.get('result') or {}).get('data', {}).get('items', [])
        detections = [item for item in items if item.get('kind') == 'detection' and 'track_ref' in item]
        counts = [item for item in items if item.get('kind') == 'count' and item.get('scope') in ('unique_tracks', 'appearances')]
        seen = set()
        for item in detections:
            track, frame, obj = item['track_ref'], item.get('frame_ref', {}), item.get('object_ref', {})
            if not all(isinstance(value, dict) for value in (track, frame, obj)):
                raise ValueError(_ui('video.track_format', "The video's track or representative frame format could not be verified."))
            track_id = _id(track.get('track_id'))
            if (track.get('input_id') not in run['input_ids'] or track.get('session_id') != run['run_id']
                    or frame.get('input_id') != track['input_id'] or obj.get('input_id') != track['input_id']
                    or obj.get('frame_index') != frame.get('frame_index') or (item.get('role_id'), track_id) in seen):
                raise ValueError(_ui('video.track_mismatch', 'The video tracking result does not match the selected run, file or representative frame.'))
            seen.add((item.get('role_id'), track_id))
        for item in counts:
            if item.get('input_id') not in run['input_ids'] or item.get('session_id') != run['run_id']:
                raise ValueError(_ui('video.count_binding', "The video count's file or tracking session differs from the selected run."))
            refs = item.get('track_refs')
            if not isinstance(refs, list):
                raise ValueError(_ui('video.count_tracks', "The video count's track list could not be verified."))
            expected = [det['track_ref'] for det in detections if det.get('role_id') == item.get('role_id')]
            predicates = [row for row in items if row.get('kind') == 'predicate']
            if predicates:
                expected = [det['track_ref'] for det in detections if det.get('role_id') == item.get('role_id')
                            and any(row.get('object_ref') == det.get('object_ref') and row.get('value') == 'true' for row in predicates)]
            identity = PhotoTasks._identity_result(run)
            if (len(refs) != len(expected) or any(ref not in expected for ref in refs) or len({ref.get('track_id') for ref in refs}) != len(refs)
                    or item.get('scope') == 'unique_tracks' and item.get('value') != (int(bool(refs)) if identity else len(refs))):
                raise ValueError(_ui('video.count_mismatch', 'The distinct track count does not match the tracking results.'))

    @staticmethod
    def _video_evidence_matches(run, item, timeline=None):
        items = (run.get('result') or {}).get('data', {}).get('items', [])
        video = any('track_ref' in row or row.get('scope') in ('unique_tracks', 'appearances') for row in items)
        if not video:
            return 'track_ref' not in item
        track, obj = item.get('track_ref'), item.get('object_ref')
        if (not isinstance(track, dict) or track.get('session_id') != run.get('run_id')
                or track.get('input_id') != item.get('input_id')):
            return False
        if obj is None:
            return any(row.get('track_ref') == track and any(
                segment.get('evidence_id') == item.get('evidence_id') and segment.get('frame_index') == item.get('frame_index')
                and segment.get('pts_s') == item.get('pts_s') and segment.get('bbox') == item.get('bbox')
                for segment in row.get('segments', [])) for row in (timeline or {}).get('tracks', []))
        if not isinstance(obj, dict):
            return False
        detections = [row for row in items if row.get('kind') == 'detection' and row.get('track_ref') == track
                      and row.get('object_ref') == obj]
        if len(detections) != 1 or item.get('parent_ref') is not None:
            # A video plate crop belongs to the vehicle's track. The child
            # detection keeps the plate's best observation while parent_ref
            # identifies the vehicle's (possibly different) representative.
            # Bind their exact references and track, then validate each frame
            # independently; names, nearby boxes and timeline proximity do not
            # establish this relationship.
            if detections or item.get('kind') != 'crop':
                return False
            children = [row for row in items if row.get('kind') == 'detection' and row.get('object_ref') == obj]
            if len(children) != 1 or 'track_ref' in children[0]:
                return False
            detection = children[0]
            parent = detection.get('parent_ref')
            if not isinstance(parent, dict) or item.get('parent_ref') != parent:
                return False
            parents = [row for row in items if row.get('kind') == 'detection' and row.get('object_ref') == parent]
            def observation_valid(row):
                ref, frame, box = row.get('object_ref'), row.get('frame_ref'), row.get('bbox')
                if (not isinstance(ref, dict) or set(ref) != {'input_id', 'frame_index', 'object_id'}
                        or ref.get('input_id') != item.get('input_id')
                        or type(ref.get('frame_index')) is not int or ref['frame_index'] < 0
                        or not isinstance(ref.get('object_id'), str) or not ID.fullmatch(ref['object_id'])
                        or not isinstance(frame, dict)
                        or not {'input_id', 'frame_index', 'pts_s', 'width', 'height'} <= set(frame)
                        or set(frame) - {'input_id', 'frame_index', 'pts_s', 'width', 'height', 'captured_at'}
                        or frame['input_id'] != ref['input_id'] or frame['frame_index'] != ref['frame_index']
                        or type(frame['frame_index']) is not int
                        or type(frame['pts_s']) not in (int, float) or not math.isfinite(frame['pts_s']) or frame['pts_s'] < 0
                        or any(type(frame[key]) is not int or frame[key] < 1 for key in ('width', 'height'))
                        or not isinstance(box, list) or len(box) != 4
                        or not all(type(v) in (int, float) and math.isfinite(v) for v in box)
                        or not 0 <= box[0] < box[2] <= frame['width'] or not 0 <= box[1] < box[3] <= frame['height']):
                    return False
                if 'captured_at' in frame:
                    try:
                        value = frame['captured_at']
                        if not isinstance(value, str) or datetime.fromisoformat(value.replace('Z', '+00:00')).tzinfo is None:
                            return False
                    except ValueError:
                        return False
                return True
            if (len(parents) != 1 or parents[0].get('track_ref') != track or parents[0].get('parent_ref') is not None
                    or set(track) != {'input_id', 'session_id', 'track_id'}
                    or not isinstance(track.get('track_id'), str) or not ID.fullmatch(track['track_id'])
                    or not observation_valid(parents[0]) or not observation_valid(detection)
                    or obj['frame_index'] != item.get('frame_index')):
                return False
        else:
            detection = detections[0]
            if detection.get('parent_ref') is not None:
                return False
        frame = detection.get('frame_ref', {})
        return bool(frame.get('input_id') == item.get('input_id') and frame.get('frame_index') == item.get('frame_index')
                    and frame.get('pts_s') == item.get('pts_s') and detection.get('bbox') == item.get('bbox')
                    and item.get('frame_size') == {'width': frame.get('width'), 'height': frame.get('height')})

    @Slot(str)
    def loadEvidence(self, evidence_id):
        item = next((item for item in self.state['evidence'] if item.get('evidence_id') == evidence_id), None)
        if not item or not self._verified_evidence(item):
            self._error('evidence_invalid', _ui('evidence.choose', "Choose an image from the current run's evidence list."))
            return
        self._fetch_image(item, self._epoch)

    @staticmethod
    def _face_safe_image(raw, headers, evidence_id, run_id):
        blur = image_blur_metadata(headers)
        if blur['blur'] != 'unknown' and (blur['blur'] != 'all' or blur.get('rule') != 'strict'):
            raise ValueError(_ui('export.rule_not_strict', 'Not saved because this copy does not use the rule that blurs all faces.'))
        if (headers.get('x-efantas-face-safe') != 'applied'
                or headers.get('x-efantas-face-safe-source') not in ('stored', 'generated')
                or headers.get('x-efantas-evidence-id') != evidence_id or headers.get('x-efantas-run-id') != run_id
                or headers.get('x-efantas-evidence-sha256') != hashlib.sha256(raw).hexdigest()
                or headers.get('content-type', '').split(';', 1)[0].strip() != 'image/jpeg'):
            raise ValueError(_ui('export.not_proven', 'Not saved because the copy could not be verified as face-blurred. The original is not saved instead.'))
        buffer = QBuffer()
        buffer.setData(QByteArray(raw))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        reader = QImageReader(buffer)
        size = reader.size()
        if (not reader.canRead() or reader.format().toLower() not in (QByteArray(b'jpeg'), QByteArray(b'jpg'))
                or min(size.width(), size.height()) < 1 or size.width() * size.height() > 40000000 or reader.read().isNull()):
            raise ValueError(_ui('export.jpeg_invalid', 'The JPEG format and size of the copy could not be verified.'))

    @Slot(str)
    def exportEvidence(self, evidence_id):
        """Fetch a proved blurred copy; keep its bytes/path out of WebChannel."""
        item = next((row for row in self.state['evidence'] if row.get('evidence_id') == evidence_id), None)
        run = self.state.get('run') or {}
        if (not item or not self._verified_evidence(item) or run.get('server_instance_id') != self.state['server_instance_id']
                or self.state.get('connection') != 'ready' or self.busy):
            self._error('evidence_invalid', _ui('export.choose', 'Choose evidence from the current server and run before saving.'))
            return
        binding = (self.state['server_instance_id'], run['run_id'], self._epoch)
        self.state['evidence_export'] = {'state': 'checking', 'evidence_id': evidence_id}
        self._emit()
        def receive(raw, headers):
            if binding != (self.state['server_instance_id'], (self.state.get('run') or {}).get('run_id'), self._epoch) or not self._verified_evidence(item):
                raise ValueError(_ui('export.changed', 'Saving stopped because the selected server or run changed.'))
            self._face_safe_image(raw, headers, evidence_id, binding[1])
            basename = re.sub(r'[^A-Za-z0-9._-]', '_', evidence_id) + '-blurred.jpg'
            filename, _ = _local_module('inline_dialogs').get_save_file_name(self.parent(), _ui('export.dialog_title', 'Save face-blurred evidence copy'), basename, _ui('export.jpeg_filter', 'JPEG images') + ' (*.jpg *.jpeg)')
            if not filename:
                self.state['evidence_export'] = {'state': 'cancelled', 'evidence_id': evidence_id}
                self._emit()
                return
            if binding != (self.state['server_instance_id'], (self.state.get('run') or {}).get('run_id'), self._epoch) or not self._verified_evidence(item):
                raise ValueError(_ui('export.changed_while_choosing', 'Not saved because the server or run changed while you chose a location.'))
            temporary = None
            try:
                target = Path(filename)
                with tempfile.NamedTemporaryFile(prefix='.efantas-evidence-', dir=target.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    os.chmod(temporary, 0o600)
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                temporary.replace(target)
            except OSError:
                if temporary:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass
                self._error('evidence_save_failed', _ui('export.save_failed', 'The copy could not be saved. Check the location and free space.'))
                return
            self.state.update(evidence_export={'state': 'saved', 'evidence_id': evidence_id},
                              message=_ui('export.saved', 'Saved the face-blurred copy. Faces that were not detected may remain, so check it yourself.'))
            self._emit()
        def rejected(error):
            self.state['evidence_export'] = {'state': 'unavailable', 'evidence_id': evidence_id}
            if error.get('code') == 'face_safe_unavailable':
                self._error('face_safe_unavailable', _ui('export.unavailable', 'Not saved because a face-blurred copy could not be created. The original was not used instead.'), details={'reason': (error.get('details') or {}).get('reason')})
                return True
            return False
        self._request('GET', item['uri'] + '?face_safe=1', receive, image=True, image_headers=True,
                      limit=MAX_EVIDENCE_BYTES, epoch=self._epoch, key='evidence-export', on_error=rejected,
                      image_purpose='strict_export')

    def _improvement_run(self, run_id):
        _id(run_id)
        run = self.state['run']
        if (not run or run.get('run_id') != run_id or self.state['selected_run_id'] != run_id
                or run.get('server_instance_id') != self.state['server_instance_id'] or run.get('state') != 'succeeded'
                or len(run.get('input_ids', [])) != 1 or not run.get('result', {}).get('complete')
                or self._identity_result(run)):
            raise ValueError(_ui('improvement.run_required', 'Choose a finished run. Reviews are not available for person identification results.'))
        return run

    def _checked_targets(self, run, rows, *, legacy=False):
        if not isinstance(rows, list) or len(rows) > 4096:
            raise ValueError(_ui('improvement.targets_format', 'The review target list format could not be verified.'))
        items = run.get('result', {}).get('data', {}).get('items', [])
        task = self.state['task']
        if not task or task.get('task_id') != run.get('task_id'):
            raise ValueError(_ui('improvement.task_required', "Load this run's request before checking review methods."))
        selected = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(_ui('improvement.target_format', 'The review target format could not be verified.'))
            key = (_id(row.get('object_id')), _id(row.get('condition_id')))
            attrs = [it for it in items if it.get('kind') == 'attribute' and it.get('condition_id') == key[1]
                     and it.get('object_ref', {}).get('object_id') == key[0]]
            if len(attrs) != 1 or key in selected:
                raise ValueError(_ui('improvement.target_duplicate', "A review target is duplicated or does not match the selected run's conditions."))
            attr = attrs[0]
            ref = attr.get('object_ref', {})
            detections = [it for it in items if it.get('kind') == 'detection' and it.get('object_ref') == ref]
            if (ref.get('input_id') != run['input_ids'][0] or len(detections) != 1
                    or attr.get('truth') != 'unknown' or attr.get('reason_code') not in ('attribute_unreliable', 'attribute_low_confidence')
                    or row.get('attribute') != attr.get('attribute') or row.get('reason_code') != attr.get('reason_code')):
                raise ValueError(_ui('improvement.target_mismatch', 'A review target does not match the original image, condition or unknown reason.'))
            conds = [c for c in task.get('conditions', []) if c.get('condition_id') == key[1]
                     and c.get('role_id') == detections[0].get('role_id')]
            if len(conds) != 1 or conds[0].get('value') != row.get('value') or conds[0].get('attribute') != row.get('attribute'):
                raise ValueError(_ui('improvement.target_condition', 'A review target differs from the condition you requested.'))
            det = detections[0]
            bindings = {'operator': conds[0].get('operator'), 'object_ref': ref, 'frame_ref': det.get('frame_ref'),
                        'bbox': det.get('bbox'), 'crop_uri': f'/api/v1/runs/{_id(run["run_id"])}/objects/{key[0]}/crop.jpg'}
            if any(row.get(field) != expected for field, expected in bindings.items() if not legacy or field in row):
                raise ValueError(_ui('improvement.target_position', 'The target image position does not match the original detection.'))
            selected.add(key)
        return selected

    @Slot(str)
    def getImprovementOptions(self, run_id):
        try:
            run = self._improvement_run(run_id)
        except ValueError as error:
            self._error('improvement_unavailable', str(error))
            return
        self.state.update(improvement_options=None, improvement_images={}, improvement_image_blur={})
        image_revision = self._face_blur_revision
        self._emit()
        def receive(data):
            if image_revision != self._face_blur_revision:
                return
            if (data.get('run_id') != run_id or data.get('server_instance_id') != self.state['server_instance_id']
                    or not isinstance(data.get('options'), list) or len(data['options']) > 16):
                raise ValueError(_ui('improvement.options_invalid', 'The review methods for the selected run could not be verified.'))
            self._checked_targets(run, data.get('targets'))
            options = data['options']
            ids = [o.get('option_id') for o in options if isinstance(o, dict)]
            if len(ids) != len(options) or len(set(ids)) != len(ids) or any(
                    o.get('option_id') not in IMPROVEMENT_OPTIONS or type(o.get('available')) is not bool
                    or type(o.get('sends_external')) is not bool
                    or o['sends_external'] != (o['option_id'] == 'vlm_verify') for o in options):
                raise ValueError(_ui('improvement.options_format', 'The review method or external transfer notice format could not be verified.'))
            for option in options:
                checked_blur_note(option.get('face_blur'))
                quote = option.get('quote_id')
                if not isinstance(quote, str) or not QUOTE_ID.fullmatch(quote):
                    raise ValueError(_ui('improvement.quote_format', 'The review quote ID format could not be verified.'))
                if option['option_id'] == 'vlm_verify' and not isinstance(option.get('quote'), dict):
                    raise ValueError(_ui('improvement.provider_quote', 'The quote for the external provider and model could not be verified.'))
            records = data.get('records')
            if not isinstance(records, list) or len(records) > 4096:
                raise ValueError(_ui('improvement.records_invalid', "The server's review record list could not be verified."))
            checked, seen = [], set()
            for record in records:
                if not isinstance(record, dict):
                    raise ValueError(_ui('improvement.record_format', 'A review record from the server has an invalid format.'))
                iid = _id(record.get('improvement_id'))
                cid = record.get('command_id')
                if cid is not None:
                    _id(cid)
                if iid in seen or record.get('state') not in IMPROVEMENT_STATES or record.get('option_id') not in IMPROVEMENT_OPTIONS:
                    raise ValueError(_ui('improvement.record_duplicate', 'A review record is duplicated or its status could not be verified.'))
                seen.add(iid)
                checked.append({**record, 'run_id': run_id, 'server_instance_id': data['server_instance_id'], 'server_record': True})
            self._server_records[(data['server_instance_id'], run_id)] = checked
            self.state.update(improvement_options=data, improvement_images={}, improvement_history=self._improvement_history(run_id),
                              error=None, improvement_error=None, message=_ui('improvement.options_ready', 'Choose a review method. Nothing has run yet.'))
            self._emit()
        self._request('GET', '/api/v1/runs/' + run_id + '/improvements', receive,
                      epoch=self._epoch, key='improvement-options:' + run_id, face_blur_revision=image_revision)

    @Slot(str, str)
    def getImprovementCrop(self, run_id, object_id):
        try:
            run = self._improvement_run(run_id)
            object_id = _id(object_id)
            options = self.state['improvement_options']
            if not options or options.get('run_id') != run_id or options.get('server_instance_id') != self.state['server_instance_id']:
                raise ValueError(_ui('improvement.targets_first', 'Check the review targets for the current run first.'))
            self._checked_targets(run, options['targets'])
            targets = [row for row in options['targets'] if row['object_id'] == object_id]
            if not targets:
                raise ValueError(_ui('improvement.crop_choose', 'Choose an image from the current review target list.'))
            target, uri = targets[0], targets[0]['crop_uri']
        except (ValueError, TypeError, KeyError) as error:
            self._error('improvement_crop_invalid', str(error))
            return
        current_options = options
        image_revision = self._face_blur_revision
        self.state['improvement_images'].pop(uri, None)
        self.state.setdefault('improvement_image_blur', {}).pop(uri, None)
        def receive(raw, headers):
            if image_revision != self._face_blur_revision or self.state['improvement_options'] is not current_options:
                return
            self._checked_targets(self._improvement_run(run_id), [target])
            blur = image_blur_metadata(headers)
            if headers.get('x-efantas-run', run_id) != run_id or headers.get('x-efantas-object', object_id) != object_id:
                raise ValueError(_ui('improvement.crop_mismatch', 'The target image does not match the selected run or target.'))
            buffer = QBuffer()
            buffer.setData(QByteArray(raw))
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(buffer)
            size = reader.size()
            if not reader.canRead() or size.width() < 1 or size.height() < 1 or size.width() * size.height() > 40000000:
                self._error('improvement_crop_invalid', _ui('improvement.crop_size', "The target image's format or size could not be verified."))
                return
            if max(size.width(), size.height()) > 2048:
                from PySide6.QtCore import Qt
                reader.setScaledSize(size.scaled(2048, 2048, Qt.AspectRatioMode.KeepAspectRatio))
            raster = reader.read()
            output = QBuffer()
            output.open(QIODevice.OpenModeFlag.WriteOnly)
            if raster.isNull() or not raster.save(output, 'JPEG'):
                self._error('improvement_crop_invalid', _ui('improvement.crop_unreadable', 'The target image cannot be read.'))
                return
            images = self.state['improvement_images']
            images.pop(uri, None)
            images[uri] = 'data:image/jpeg;base64,' + base64.b64encode(bytes(output.data())).decode('ascii')
            self.state.setdefault('improvement_image_blur', {})[uri] = blur
            while len(images) > 6:
                removed = next(iter(images)); images.pop(removed)
                self.state['improvement_image_blur'].pop(removed, None)
            self.state['improvement_error'] = None
            self._emit()
        def failed(error):
            if image_revision != self._face_blur_revision or self.state['improvement_options'] is not current_options:
                return True
            self.state['improvement_error'] = error
            self._emit(); return True
        self._request('GET', uri, receive, key='improvement-crop:' + object_id, limit=MAX_EVIDENCE_BYTES,
                      image=True, image_headers=True, epoch=self._epoch, on_error=failed)

    @Slot(str, str)
    def startImprovement(self, run_id, raw):
        if not self._write_ready():
            return
        try:
            run = self._improvement_run(run_id)
            options = self.state['improvement_options']
            if not options or options.get('run_id') != run_id:
                raise ValueError(_ui('improvement.options_first', 'Check the review methods for the current run first.'))
            if self.state['improvement'] and self.state['improvement']['state'] == 'running':
                raise ValueError(_ui('improvement.wait_running', 'Wait for the current review to finish, then choose again.'))
            for receipt in self._improvement_history(run_id):
                job = self._cached_improvement(receipt['improvement_id'])
                state = job['state'] if job else receipt.get('state')
                if state not in IMPROVEMENT_STATES:
                    raise ValueError(_ui('improvement.history_unknown', 'Load and check the status of saved review records first. A review may still be in progress.'))
                if state == 'running':
                    raise ValueError(_ui('improvement.wait_running', 'Wait for the current review to finish, then choose again.'))
            if not isinstance(raw, str) or len(raw) > 49152:
                raise ValueError(_ui('improvement.selection_too_long', 'The selection is too long.'))
            body = json.loads(raw)
            if isinstance(body, dict) and 'command_id' in body:
                raise ValueError(_ui('improvement.command_id_app', 'The app creates command IDs. To resend an existing command, check its result.'))
            targets = self._checked_targets(run, options.get('targets'))
            improvement_body(body, targets)
            option = next((o for o in options['options'] if o['option_id'] == body['option_id']), None)
            if not option or not option['available']:
                raise ValueError(option.get('why_unavailable') if option else _ui('improvement.choose_offered', 'Choose a review method that this server offers.'))
            if body.get('expected_quote_id') and body['expected_quote_id'] != option['quote_id']:
                raise ValueError(_ui('improvement.quote_changed', 'The selected quote differs from the quote shown. Check the review methods again.'))
            if body.get('expected_server_instance_id', self.state['server_instance_id']) != self.state['server_instance_id']:
                raise ValueError(_ui('improvement.server_changed', 'The selected server differs from the connected server.'))
            command_id = uuid4().hex
            body['command_id'] = command_id
            body['expected_server_instance_id'] = self.state['server_instance_id']
            command = {'kind': 'improvement', 'identity': self.identity, 'server_instance_id': self.state['server_instance_id'],
                       'command_id': command_id, 'run_id': run_id, 'path': '/api/v1/runs/' + run_id + '/improvements', 'body': body}
        except (ValueError, TypeError, KeyError) as error:
            self._error('improvement_invalid', str(error))
            return
        if self._save_command(command):
            self._send_command()

    def _checked_improvement(self, job, run_id, *, command=None, receipt=None):
        if not isinstance(job, dict) or job.get('run_id') != run_id or job.get('state') not in IMPROVEMENT_STATES:
            raise ValueError(_ui('improvement.record_run', 'The review record does not match the selected run.'))
        _id(job.get('improvement_id'))
        if job.get('command_id') is not None:
            _id(job.get('command_id'))
        bound = bool(command and command['body'].get('expected_server_instance_id'))
        legacy = not bound and ('server_instance_id' not in job or 'quote_id' not in job)
        if (bound or 'server_instance_id' in job) and job.get('server_instance_id') != self.state['server_instance_id']:
            raise ValueError(_ui('improvement.record_server', 'The review record belongs to a different server.'))
        if (not legacy or 'quote_id' in job) and (not isinstance(job.get('quote_id'), str) or not QUOTE_ID.fullmatch(job['quote_id'])):
            raise ValueError(_ui('improvement.record_quote_id', "The review record's quote ID could not be verified."))
        if job.get('option_id') not in IMPROVEMENT_OPTIONS:
            raise ValueError(_ui('improvement.record_unsupported', 'This review record format is not supported.'))
        expected = command['body'] if command else receipt
        if expected and any(job.get(key) != expected.get(key) for key in ('option_id', 'command_id')):
            raise ValueError(_ui('improvement.record_command', 'The review record differs from the command you chose.'))
        if command and command['body'].get('expected_quote_id') and job['quote_id'] != command['body']['expected_quote_id']:
            raise ValueError(_ui('improvement.record_quote', 'The review record differs from the quote you agreed to.'))
        if receipt and job['improvement_id'] != receipt['improvement_id']:
            raise ValueError(_ui('improvement.record_id', 'The review record ID differs from the saved record.'))
        run = self.state['run']
        if run and run.get('run_id') == run_id:
            allowed = self._checked_targets(run, job.get('targets'), legacy=legacy)
            answers = job.get('answers', [])
            reviewed = job.get('reviewed', [])
            if not isinstance(answers, list) or not isinstance(reviewed, list):
                raise ValueError(_ui('improvement.results_format', 'The review result list has an invalid format.'))
            seen = set()
            applied = set()
            for row in answers:
                if not isinstance(row, dict):
                    raise ValueError(_ui('improvement.answer_format', 'The review answer format could not be verified.'))
                key = (row.get('object_id'), row.get('condition_id'))
                if (key not in allowed or key in seen or row.get('answer') not in ('yes', 'no', 'unsure', 'error')
                        or type(row.get('applied')) is not bool or row['applied'] and row['answer'] != 'yes'):
                    raise ValueError(_ui('improvement.answer_mismatch', 'A review answer does not match the original target, condition or update policy.'))
                seen.add(key)
                if row['applied']:
                    applied.add(key)
            reviewed_ids = set()
            for row in reviewed:
                if not isinstance(row, dict) or row.get('original') not in ('true', 'false', 'unknown') or row.get('reviewed') not in ('true', 'false', 'unknown'):
                    raise ValueError(_ui('improvement.verdict_format', 'The before-and-after verdict format could not be verified.'))
                preds = [it for it in run['result']['data']['items'] if it.get('kind') == 'predicate' and it.get('object_ref', {}).get('object_id') == row.get('object_id')]
                changes = row.get('changed_by')
                if (len(preds) != 1 or preds[0]['value'] != row['original'] or not isinstance(changes, list) or not changes
                        or len(set(changes)) != len(changes) or row.get('object_id') in reviewed_ids
                        or any((row.get('object_id'), c) not in applied for c in changes)):
                    raise ValueError(_ui('improvement.verdict_mismatch', "The before-and-after verdicts do not match the original run's targets."))
                reviewed_ids.add(row['object_id'])
        return {**job, 'binding_unavailable': True} if legacy else job

    @Slot(str)
    def getImprovement(self, improvement_id):
        try:
            _id(improvement_id)
            run = self._improvement_run(self.state['selected_run_id'])
            receipt = next((row for row in self._improvement_history(run['run_id']) if row['improvement_id'] == improvement_id), None)
            if not receipt:
                raise ValueError(_ui('improvement.record_choose', "Choose a review record from the server's list for the current run."))
            active = next((j for iid, j in self._improvement_jobs.items() if self._improvement_origins.get(iid) == self.state['server_instance_id']
                           and j['run_id'] == run['run_id'] and j['state'] == 'running'), None)
            if active and active['improvement_id'] != improvement_id:
                raise ValueError(_ui('improvement.wait_before_history', 'Wait for the current review to finish before loading earlier records.'))
        except ValueError as error:
            self._error('improvement_unavailable', str(error))
            return
        def receive(data):
            job = self._checked_improvement(data.get('improvement'), run['run_id'], receipt=receipt)
            self._cache_improvement(job)
            self.state.update(improvement=job, improvement_history=self._improvement_history(run['run_id']), error=None)
            self._emit()
        self._request('GET', '/api/v1/improvements/' + improvement_id, receive,
                      key='improvement:' + improvement_id, epoch=self._epoch)

    @Slot()
    def recoverImprovementCommand(self):
        """Read an uncertain command's receipt; recovery never sends a POST."""
        command = self._command
        if not command or command['kind'] != 'improvement' or self.busy:
            return
        if command['server_instance_id'] != self.state['server_instance_id']:
            self._error('command_server_mismatch', _ui('improvement.original_server', 'Check the result on the original server that received the command.'))
            return
        def receive(data):
            bound = data.get('command')
            if (not isinstance(bound, dict) or bound.get('kind') != 'improvement.start'
                    or bound.get('run_id') != command['run_id'] or bound.get('option_id') != command['body']['option_id']
                    or (bound.get('server_instance_id') is not None and bound['server_instance_id'] != command['server_instance_id'])
                    or not self._legacy_improvement() and bound.get('server_instance_id') != command['server_instance_id']):
                raise ValueError(_ui('improvement.recovered_mismatch', 'The recovered command does not match the original run or server.'))
            job = self._checked_improvement(data.get('improvement'), command['run_id'], command=command)
            if job['improvement_id'] != bound.get('improvement_id'):
                raise ValueError(_ui('improvement.recovered_id', 'The recovered command does not match the review record ID.'))
            if not self._remember_improvement(job) or not self._clear_command():
                return
            self.state['busy'] = False
            if self.state['selected_run_id'] == command['run_id']:
                self.state.update(improvement=job, improvement_history=self._improvement_history(command['run_id']), error=None,
                                  message=_ui('improvement.recovered', "Checked the existing review command's result on the server. No new request was sent."))
                self._emit()
            else:
                self._select_run(command['run_id'])
        self._request('GET', '/api/v1/improvements/by-command/' + _id(command['command_id']), receive,
                      key='improvement-recovery:' + command['command_id'])

    @Slot(str)
    def captureInput(self, raw):
        if not self._write_ready():
            return
        try:
            options = json.loads(raw)
            source = self.state.get('input') or {}
            if source.get('kind') != 'video' or not isinstance((self.state.get('capabilities') or {}).get('capture'), dict):
                raise ValueError(_ui('capture.video_first', 'Choose a video to capture from first.'))
            if not isinstance(options, dict) or set(options) - {'pts_s', 'frame_index', 'reference'} or len(set(options) & {'pts_s', 'frame_index'}) != 1:
                raise ValueError(_ui('capture.choose_point', 'Choose either a time or a frame number to capture.'))
            body = {'from_input': _id(source['input_id'])}
            key = 'pts_s' if 'pts_s' in options else 'frame_index'
            value = options[key]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or key == 'frame_index' and type(value) is not int:
                raise ValueError(_ui('capture.point_invalid', 'Check the capture time or frame number.'))
            body[key] = value
            reference = options.get('reference') is True
        except (ValueError, TypeError, KeyError):
            self._error('capture_invalid', _ui('capture.input_invalid', 'Check the video and the capture time or frame number.'))
            return
        self._capture_request(body, reference=reference)

    def _capture_request(self, body, *, reference=False):
        previous = self.state.get('input')
        if not reference:
            self._clear_selection()
        self.state.update(busy=True, message=_ui('capture.registering', 'Registering the selected frame as input.'))
        epoch = self._epoch
        def receive(data):
            item = self._checked_input(data.get('input'), expected_kind='video' if 'clip_s' in body else 'image')
            source = item.get('source') or {}
            if 'from_input' in body and source.get('input_id') != body['from_input'] or 'from_session' in body and source.get('session_id') != body['from_session']:
                raise ValueError(_ui('capture.source_mismatch', "The captured input's source video or session does not match."))
            if 'frame_index' in body and source.get('frame_index') != body['frame_index']:
                raise ValueError(_ui('capture.frame_mismatch', 'The captured frame differs from the requested frame.'))
            if reference:
                self._reference_path = None
                self._reference_received(data)
            else:
                self._input_received(data)
            self.state['capture_source'] = previous
            self._emit()
        self._emit()
        self._request('POST', '/api/v1/inputs', receive, body=body, epoch=epoch)

    @Slot()
    def useCapturedSource(self):
        if not self._write_ready():
            return
        item = self.state.get('input') or {}
        source = item.get('source') or {}
        input_id = source.get('input_id')
        if not input_id:
            self._error('capture_source_missing', _ui('capture.source_missing', 'This input has no source video or live input information.'))
            return
        options = dict(self.state.get('task_options') or {})
        epoch = self._epoch
        def receive(data):
            parent = self._checked_input(data.get('input'))
            if parent.get('input_id') != input_id or parent['kind'] not in ('video', 'camera', 'screen'):
                raise ValueError(_ui('capture.source_record', 'The capture source input does not match.'))
            self._clear_selection()
            self.state['task_options'] = options
            self._input_received(data)
        self._request('GET', '/api/v1/inputs/' + _id(input_id), receive, epoch=epoch)

    @Slot()
    def refreshSessionSources(self, *, after_stop=False):
        if not isinstance((self.state.get('capabilities') or {}).get('sessions'), dict):
            self._error('sessions_unsupported', _ui('session.unsupported', 'This server does not offer live capture sessions.'))
            return
        if after_stop:
            self._session_sources_generation += 1
        generation = self._session_sources_generation
        def receive(data):
            if not isinstance(data.get('screen'), dict) or not isinstance(data.get('camera'), dict) or not isinstance(data.get('limits'), dict):
                raise ValueError(_ui('session.sources_invalid', 'The list of screens and cameras to capture could not be verified.'))
            if len(data['screen'].get('windows', [])) > 2000 or len(data['camera'].get('devices', [])) > 100:
                raise ValueError(_ui('session.sources_too_many', 'The capture device list is too long.'))
            camera_stream_items(self.state.get('capabilities'), data)
            self.state.update(session_sources=data, session_error=None)
            self._emit()
        if after_stop:
            # A pre-stop read can still report this receiver as occupying the
            # input. Replace that read instead of deduplicating the fresh one.
            previous = self._requests.pop('session-sources', None)
            if previous is not None:
                previous.abort()
        self._request('GET', '/api/v1/sessions/sources', receive, key='session-sources',
                      response_guard=lambda: generation == self._session_sources_generation)
        self.refreshSessions()

    @Slot(str)
    def chooseScreenRegion(self, raw):
        """Only an explicit click makes these two one-shot preview requests."""
        if not self._write_ready():
            return
        try:
            body = json.loads(raw)
            sources = (self.state.get('session_sources') or {}).get('screen') or {}
            if (not isinstance(body, dict) or set(body) != {'source', 'consent'} or body['consent'] != {'capture': True}
                    or not sources.get('available') or not isinstance((self.state.get('capabilities') or {}).get('sessions', {}).get('preview'), str)):
                raise ValueError(_ui('region.consent', 'Check the screen list and agree to the preview capture.'))
            source = body['source']
            if not isinstance(source, dict) or source.get('mode') not in ('full', 'window') or set(source) - {'mode', 'monitor', 'window_id'}:
                raise ValueError(_ui('region.choose_screen', 'Choose a screen or window to preview.'))
            if (source['mode'] == 'full' and source.get('monitor', 'all') != 'all'
                    and not any(row.get('name') == source.get('monitor') for row in sources.get('monitors', []))
                    or source['mode'] == 'window' and not any(row.get('window_id') == source.get('window_id') for row in sources.get('windows', []))):
                raise ValueError(_ui('region.choose_listed', 'Choose a screen or window from the current server list.'))
            body.update(expected_server_instance_id=self.state['server_instance_id'], max_side=1280)
        except (ValueError, KeyError, TypeError) as error:
            self._error('screen_preview_invalid', str(error) if isinstance(error, ValueError) else _ui('region.settings_invalid', 'Check the preview settings.'))
            return
        epoch, server_id = self._epoch, self.state['server_instance_id']
        picker = _local_module('screen_region')
        self.state.update(busy=True, message=_ui('region.loading', 'Loading the server screen once so you can choose a region.'))
        self._emit()
        def receive(raw, headers):
            image, info = picker.checked_preview(raw, headers, server_id, source)
            selection = picker.choose_region(image)
            if self._closed or (epoch, server_id) != (self._epoch, self.state['server_instance_id']):
                self._error('screen_preview_changed', _ui('region.changed', 'Region selection stopped because the server or analysis input changed.'))
                return
            if selection is None:
                self.state.update(busy=False, message=_ui('region.cancelled', 'Region selection was cancelled. No capture session was started.'))
                self._emit()
                return
            selected_body = dict(body, select=selection)
            def selected_received(raw, headers):
                _, selected = picker.checked_preview(raw, headers, server_id, source, selected=True)
                if any(selected[key] != info[key] for key in ('screen_rect', 'preview_size', 'scale')):
                    raise ValueError(_ui('region.layout_changed', 'The server screen layout changed while you were choosing. Choose the region again.'))
                rect = selected['region_rect']
                sx, sy, width, height = info['screen_rect']
                px, py, pw, ph = selection
                expected = [sx + int(round(px / info['scale'])), sy + int(round(py / info['scale'])),
                            min(max(1, int(round(pw / info['scale']))), width - int(round(px / info['scale']))),
                            min(max(1, int(round(ph / info['scale']))), height - int(round(py / info['scale'])))]
                if rect != expected:
                    raise ValueError(_ui('region.coordinates_mismatch', 'The region chosen in the preview differs from the coordinates the server returned.'))
                self.state.update(busy=False, screen_region={'rect': rect, 'server_instance_id': server_id, 'selection_id': uuid4().hex},
                                  message=_ui('region.selected', 'Screen region selected. Check the capture settings and start the session. Nothing is captured yet.'))
                self._emit()
            self._request('POST', '/api/v1/sessions/preview', selected_received, body=selected_body, image=True, image_headers=True,
                          limit=MAX_EVIDENCE_BYTES, key='screen-region-selected', epoch=epoch, image_purpose='capture_preview')
        self._request('POST', '/api/v1/sessions/preview', receive, body=body, image=True, image_headers=True,
                      limit=MAX_EVIDENCE_BYTES, key='screen-region-preview', epoch=epoch, image_purpose='capture_preview')

    @staticmethod
    def _checked_session(session, server_id, expected=None):
        if not isinstance(session, dict) or session.get('kind') not in ('camera', 'screen') or session.get('state') not in ('starting', 'active', 'stalled', 'stopped', 'failed'):
            raise ValueError(_ui('session.state_invalid', "The capture session's type or state could not be verified."))
        sid = _id(session.get('session_id')); _id(session.get('input_id'))
        if expected and sid != expected or session.get('server_instance_id') not in (None, server_id):
            raise ValueError(_ui('session.id_mismatch', "The capture session's server or ID does not match."))
        for key in ('frames', 'buffered', 'width', 'height'):
            if session.get(key) is not None and (type(session[key]) is not int or session[key] < 0):
                raise ValueError(_ui('session.frames_invalid', "The capture session's frame information could not be verified."))
        return session

    @Slot()
    def refreshSessions(self):
        def receive(data):
            rows = data.get('sessions')
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError(_ui('session.list_invalid', "The server's capture session list could not be verified."))
            checked = [self._checked_session(row, self.state['server_instance_id']) for row in rows]
            self.state['sessions'] = checked
            self.state['session_uncertain'] = self._session_uncertain
            self._emit()
        self._request('GET', '/api/v1/sessions', receive, key='sessions')

    @Slot(str)
    def selectSession(self, session_id):
        row = next((row for row in self.state.get('sessions', []) if row['session_id'] == session_id), None)
        if not row:
            self._error('session_not_listed', _ui('session.choose_listed', 'Choose a capture session from the server list.'))
            return
        # Selecting an unrelated row cannot prove the effect of a receipted
        # command. Legacy servers still use list reconciliation.
        if not self._session_command:
            self._session_uncertain = False
        self.state.update(session=row, session_uncertain=self._session_uncertain, session_preview=None, session_error=None)
        self.refreshSession()
        self._emit()

    @Slot(str)
    def startAppCaptureSession(self, raw):
        """Only a shown local source and fresh explicit transmission consent start it."""
        try:
            cap = (self.state.get('capabilities') or {}).get('sessions') or {}
            if not isinstance(cap.get('app_capture'), dict) or cap['app_capture'].get('supported') is not True or not self._session_receipts_supported('session.start'):
                raise ValueError(_ui('app_capture.unsupported', 'This server does not accept camera or screen streams from this PC. Update the server or use an input on the server device.'))
            body = self.app_capture.start_body(raw)
        except (ValueError, TypeError, KeyError) as error:
            self._error('app_capture_invalid', str(error) if isinstance(error, ValueError) else _ui('app_capture.consent', 'Check the preview and your consent to send.'))
            return
        self.startSession(json.dumps(body), app_body=True)

    @Slot()
    def recoverAppCaptureToken(self):
        """Explicit, memory-only replay of the same command; never create another."""
        if (not self._available() or not self.allow_search or self.state.get('connection') != 'ready'
                or self.busy or self.mutation_guard and self.mutation_guard()):
            self._error('capture_recovery_unavailable', _ui('app_capture.recovery_unavailable', 'Check the server connection and the results of other requests first.'))
            return
        try:
            row = self.app_capture.recovery_row()
            if self._session_command is not None and self._session_command is not row:
                raise ValueError(_ui('app_capture.other_command', 'Check the result of the other capture command first.'))
            if self._session_command is None and not self._save_session_command(row):
                return
        except ValueError as error:
            self._error('capture_recovery_unavailable', str(error)); return
        self.state.update(busy=True, message=_ui('app_capture.recovering', 'Rechecking the transfer details for the same capture command. No new capture is created.'))
        def received(data):
            session = self._checked_session(data.get('session'), row['server_instance_id'])
            self._check_session_response(data.get('command'), row, session)
            self.app_capture.validate_start(data, row)
            if not self._clear_session_command():
                return
            self.app_capture.accept_start(data, row)
            self._remember_session(session)
            self.state.update(busy=False, error=None, session_uncertain=False,
                              message=_ui('app_capture.recovered', 'Recovered the transfer details for the same capture session. Sending frames from the selected source.'))
            self._emit()
        def rejected(error):
            self.app_capture.reject_start()
            self._clear_session_command()
            return False
        self._request('POST', row['path'], received, body=row['body'], key='app-capture-recovery', on_error=rejected)
        self._emit()

    @Slot(str)
    def startSession(self, raw, *, app_body=False):
        if not self._write_ready():
            return
        try:
            body = json.loads(raw)
            cap = (self.state.get('capabilities') or {}).get('sessions') or {}
            if not isinstance(body, dict) or set(body) - {'kind', 'source', 'fps', 'buffer_s', 'consent'} or body.get('kind') not in cap.get('kinds', []):
                raise ValueError(_ui('session.choose_kind', 'Choose a screen or camera that the server supports.'))
            if body.get('consent') != {'capture': True}:
                raise ValueError(_ui('session.capture_consent', "Agree to capture the selected server's screen or camera."))
            source = body.get('source')
            if not isinstance(source, dict) or len(json.dumps(source)) > 8192:
                raise ValueError(_ui('session.source_invalid', 'Check the device to capture.'))
            if source.get('from') == 'app':
                if (not app_body or not isinstance(cap.get('app_capture'), dict) or cap['app_capture'].get('supported') is not True or not self._session_receipts_supported('session.start')
                        or set(source) - {'from', 'label', 'mode'} or not isinstance(source.get('label'), str)
                        or len(source['label']) > 80 or body['kind'] == 'screen' and source.get('mode') not in ('full', 'window', 'region')):
                    raise ValueError(_ui('session.app_preview_first', "Start capture from the app's device preview."))
            elif body['kind'] == 'screen':
                mode = source.get('mode')
                if mode not in cap.get('screen_modes', []) or set(source) - {'mode', 'monitor', 'window_id', 'rect'}:
                    raise ValueError(_ui('session.screen_mode', 'Choose a screen capture method that the server supports.'))
                if mode == 'region':
                    rect = source.get('rect')
                    if not isinstance(rect, list) or len(rect) != 4 or not all(type(v) is int for v in rect) or min(rect[2:]) <= 0:
                        raise ValueError(_ui('session.region_invalid', 'Check the region coordinates and size on the server screen.'))
            elif set(source) - {'device', 'file', 'loop'}:
                raise ValueError(_ui('session.camera_invalid', 'Check the camera device or video address.'))
            elif isinstance(source.get('device'), str) and source['device'].startswith('stream:'):
                streams = camera_stream_items(self.state.get('capabilities'), self.state.get('session_sources'))
                selected = next((item for item in streams if item['source_id'] == source['device']), None)
                if selected is None or selected['in_use'] or set(source) != {'device'}:
                    raise ValueError(_ui('session.streams_invalid', 'The camera-node input list could not be verified. Refresh the input list.'))
            for key, low, high in (('fps', 1, 10), ('buffer_s', 2, 60)):
                if key in body and (type(body[key]) not in (int, float) or not math.isfinite(body[key]) or not low <= body[key] <= high):
                    raise ValueError(_ui('session.rate_invalid', 'Check the capture rate or buffer length.'))
            if self._session_uncertain:
                raise ValueError(_ui('session.start_uncertain', 'No response was received for the previous capture start. Check the session list first.'))
            if (self.state.get('session') or {}).get('state') in ('starting', 'active', 'stalled'):
                raise ValueError(_ui('session.stop_current_first', 'Turn off the current capture before starting another.'))
            body['expected_server_instance_id'] = self.state['server_instance_id']
        except (ValueError, TypeError):
            self._error('session_invalid', _ui('session.start_invalid', 'Check the capture settings and consent. A start command that got no response must be checked in the list first.'))
            return
        row = None
        if self._session_receipts_supported('session.start'):
            body['command_id'] = uuid4().hex
            row = {'kind': 'session.start', 'identity': self.identity, 'server_instance_id': self.state['server_instance_id'],
                   'command_id': body['command_id'], 'path': '/api/v1/sessions', 'body': body}
            if not self._save_session_command(row):
                return
        if app_body:
            self.app_capture.remember_start(row)
        elif self.app_capture.active:
            self.app_capture.halt(_ui('app_capture.halted_for_server', "Turned off this PC's preview to start the server device's input."))
        self._session_uncertain = True
        self.state.update(session_uncertain=True, busy=True, session_error=None, message=_ui('capture_starting','Starting a capture session on the server.'))
        def receive(data):
            session = self._checked_session(data.get('session'), self.state['server_instance_id'])
            if session['kind'] != body['kind']:
                raise ValueError(_ui('session.kind_mismatch', 'The started capture type differs from the selected type.'))
            if row:
                self._check_session_response(data.get('command'), row, session)
                if app_body:
                    self.app_capture.validate_start(data, row)
                if not self._clear_session_command():
                    return
            if app_body:
                self.app_capture.accept_start(data, row)
            self._session_uncertain = False
            self.state.update(session=session, session_uncertain=False, session_preview=None, busy=False, message=_ui('capture_ready','Capture is active. Choose the scene you need.'))
            self._emit()
        def rejected(error):
            if app_body:
                self.app_capture.reject_start()
            if row and not self._clear_session_command():
                return True
            self._session_uncertain = False
            # an old /dev/videoN selection can be a metadata-only node.
            # The same-server rejection supplies the actual capture devices.
            # Use only that list, without probing devices or retrying the POST.
            details = error.get('details')
            cameras = details.get('cameras') if error.get('code') == 'source_invalid' and isinstance(details, dict) else None
            if body['kind'] == 'camera' and isinstance(cameras, list) and len(cameras) <= 64:
                checked = []
                for item in cameras:
                    if not isinstance(item, dict) or type(item.get('device')) is not int or not 0 <= item['device'] <= 4095:
                        checked = None
                        break
                    path = item.get('path')
                    name = item.get('name', '')
                    if path != f"/dev/video{item['device']}" or not isinstance(name, str) or len(name) > 256:
                        checked = None
                        break
                    checked.append({'device': item['device'], 'path': path, 'name': name})
                if checked is not None:
                    sources = dict(self.state.get('session_sources') or {})
                    sources['camera'] = {'available': bool(checked), 'devices': checked}
                    self.state['session_sources'] = sources
            self.state.update(session_uncertain=False, session_error=error, busy=False)
            return False
        self._emit()
        self._request('POST', '/api/v1/sessions', receive, body=body, key='session-start', on_error=rejected)

    @Slot()
    def refreshSession(self):
        session = self.state.get('session')
        if not session:
            return
        sid = _id(session['session_id'])
        def receive(data):
            row = self._checked_session(data.get('session'), self.state['server_instance_id'], sid)
            if (self.state.get('session') or {}).get('session_id') == sid:
                self._remember_session(row)
                if row['state'] in ('stopped', 'failed'):
                    self.state['session_preview'] = None
                self._emit()
        self._request('GET', '/api/v1/sessions/' + sid, receive, key='session-state:' + sid)

    def _remember_session(self, row):
        current = self.state.get('session') or {}
        if current.get('session_id') == row['session_id'] and current.get('state') in ('stopped', 'failed') and row.get('state') in ('starting', 'active', 'stalled'):
            return
        self.state['session'] = row
        self.app_capture.observe_session(row)
        rows = self.state.get('sessions', [])
        self.state['sessions'] = [row if item.get('session_id') == row['session_id'] else item for item in rows]
        if current.get('session_id') == row['session_id'] and current.get('state') in ('starting', 'active', 'stalled') and row.get('state') in ('stopped', 'failed'):
            # Re-read occupancy after confirmed termination. The sender stays
            # registered, and another receiver may still own the same source.
            self.refreshSessionSources(after_stop=True)

    @Slot()
    def selectSessionInput(self):
        if not self._write_ready():
            return
        session = self.state.get('session') or {}
        if session.get('state') not in ('active', 'stalled'):
            self._error('session_not_active', _ui('session.not_active', 'Start live capture before choosing it as the analysis input.'))
            return
        sid, input_id, epoch = session['session_id'], _id(session['input_id']), self._epoch
        def receive(data):
            item = self._checked_input(data.get('input'))
            if item.get('input_id') != input_id or item.get('session_id') != sid:
                raise ValueError(_ui('session.input_mismatch', 'The capture session and live input do not match.'))
            self._clear_selection()
            self._input_received(data)
        self._request('GET', '/api/v1/inputs/' + input_id, receive, epoch=epoch)

    @Slot(str)
    def captureSession(self, raw):
        if not self._write_ready():
            return
        try:
            options = json.loads(raw)
            session = self.state.get('session') or {}
            if session.get('state') not in ('active', 'stalled') or not isinstance(options, dict) or set(options) - {'seconds_ago', 'clip_s', 'reference'} or 'seconds_ago' in options and 'clip_s' in options:
                raise ValueError(_ui('session.capture_choose', 'Choose a capture or a recent clip from an active session.'))
            body = {'from_session': _id(session['session_id'])}
            key = 'clip_s' if 'clip_s' in options else 'seconds_ago'
            value = options.get(key, 0)
            if type(value) not in (int, float) or not math.isfinite(value) or not (1 if key == 'clip_s' else 0) <= value <= min(60, session.get('buffer_s', 15)):
                raise ValueError(_ui('session.capture_range', 'Choose a capture time or clip length within the session buffer.'))
            if key == 'clip_s' and options.get('reference'):
                raise ValueError(_ui('session.reference_frame', 'Capture a single frame for the reference image.'))
            body[key] = value
        except (ValueError, TypeError, KeyError):
            self._error('session_capture_invalid', _ui('session.capture_invalid', 'Check the active session and the capture time or clip length.'))
            return
        self._capture_request(body, reference=options.get('reference') is True)

    @Slot(float)
    def loadSessionPreview(self, seconds_ago=0.0):
        session = self.state.get('session') or {}
        if session.get('state') not in ('active', 'stalled') or not math.isfinite(seconds_ago) or not 0 <= seconds_ago <= session.get('buffer_s', 15):
            self._error('session_preview_invalid', _ui('session.preview_range', "Choose a frame within the active session's buffer."))
            return
        sid, server_id, epoch = session['session_id'], self.state['server_instance_id'], self._epoch
        def receive(raw):
            if (self.state['server_instance_id'] != server_id or (self.state.get('session') or {}).get('session_id') != sid
                    or (self.state.get('session') or {}).get('state') not in ('active', 'stalled')):
                return
            buffer = QBuffer(); buffer.setData(QByteArray(raw)); buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(buffer); size = reader.size()
            if not reader.canRead() or size.width() < 1 or size.height() < 1 or size.width() * size.height() > 40000000:
                raise ValueError(_ui('session.preview_size', 'The session preview image size could not be verified.'))
            image = reader.read(); output = QBuffer(); output.open(QIODevice.OpenModeFlag.WriteOnly)
            if image.isNull() or not image.save(output, 'JPEG'):
                raise ValueError(_ui('session.preview_unreadable', 'The session preview image cannot be read.'))
            self.state['session_preview'] = 'data:image/jpeg;base64,' + base64.b64encode(bytes(output.data())).decode('ascii')
            self._emit()
        self._request('GET', f'/api/v1/sessions/{_id(sid)}/frame.jpg?seconds_ago={seconds_ago:g}', receive,
                      key='session-preview', limit=MAX_EVIDENCE_BYTES, image=True, epoch=epoch, image_purpose='capture_preview')

    @Slot()
    def stopSession(self, *, app_binding=None):
        # The local device is switched off immediately even if server stop is
        # awaiting another command. Do not present stopped until server confirms.
        if self.app_capture._binding and self.app_capture._binding[2] == (self.state.get('session') or {}).get('session_id'):
            self.app_capture.halt()
        if self.mutation_guard:
            message = self.mutation_guard()
            if message:
                self._error('setup_in_progress', str(message))
                return
        if not self._available() or not self.allow_search or self.state.get('connection') != 'ready':
            self._error('write_unavailable', _ui('session.stop_unavailable', 'To turn off the capture session, check the server connection and permissions.'))
            return
        session = self.state.get('session') or {}
        if app_binding is not None:
            if app_binding[:2] != (self.origin, self.state['server_instance_id']):
                self._error('server_instance_mismatch', _ui('session.app_stopped_other_server', 'Capture on this PC is off. Check that the session ended on the server that started it.'))
                return
            session = {'session_id': app_binding[2]}
        if not session.get('session_id'):
            self._error('session_required', _ui('session.stop_choose', 'Choose the capture session to turn off from the list.'))
            return
        sid = _id(session['session_id'])
        if self._session_command:
            self._error('session_command_unresolved', _ui('session.command_unresolved', 'Check the result of the previous capture command first.'))
            return
        body = {'expected_server_instance_id': self.state['server_instance_id']}
        command = None
        if self._session_receipts_supported('session.stop'):
            body['command_id'] = uuid4().hex
            command = {'kind': 'session.stop', 'identity': self.identity, 'server_instance_id': self.state['server_instance_id'],
                       'command_id': body['command_id'], 'session_id': sid, 'path': '/api/v1/sessions/' + sid + '/stop', 'body': body}
            if not self._save_session_command(command):
                return
        def receive(data):
            row = self._checked_session(data.get('session'), self.state['server_instance_id'], sid)
            if command:
                self._check_session_response(data.get('command'), command, row)
                if not self._clear_session_command():
                    return
            if (self.state.get('session') or {}).get('session_id') == sid:
                self._remember_session(row)
            else:
                self.state['sessions'] = [row if item.get('session_id') == sid else item for item in self.state.get('sessions', [])]
                if row['state'] in ('stopped', 'failed'):
                    self.refreshSessionSources(after_stop=True)
            self.state.update(session_preview=None,
                              message=_ui('capture_stopped','Capture stopped. Stopping analysis is a separate action.') if row['state'] in ('stopped', 'failed') else _ui('capture_stopping','Capture stop requested. Checking the server’s final state.'))
            self._emit()
        def rejected(error):
            if command:
                self._clear_session_command()
            self.state['session_error'] = error
            return False
        self._request('POST', '/api/v1/sessions/' + sid + '/stop', receive, body=body, key='session-stop:' + sid, on_error=rejected)

    @staticmethod
    def _check_session_response(command, row, session):
        receipt = command.get('receipt') if isinstance(command, dict) else None
        if (not isinstance(receipt, dict) or command.get('command_id') != row['command_id']
                or command.get('kind') != row['kind'] or command.get('state') != 'succeeded'
                or command.get('server_instance_id') != row['server_instance_id']
                or session.get('server_instance_id') != row['server_instance_id']
                or receipt.get('session_id') != session['session_id']
                or row['kind'] == 'session.start' and receipt.get('input_id') != session['input_id']
                or row['kind'] == 'session.stop' and command.get('target') != session['session_id']):
            raise ValueError(_ui('session.response_receipt', 'The capture response does not match the receipt for the sent command.'))

    @Slot(str)
    def quoteQuickAnswer(self, text):
        if not self._write_ready():
            return
        item = self.state.get('input') or {}
        text = text.strip() if isinstance(text, str) else ''
        if not item.get('input_id') or not 1 <= len(text) <= 500 or not isinstance((self.state.get('capabilities') or {}).get('quick_answer'), dict):
            self._error('quick_quote_invalid', _ui('quick.question_invalid', 'Choose an input and write a question of up to 500 characters.'))
            return
        self._quick_binding = None
        self.state.update(quick_quote=None, quick_error=None, busy=True, message=_ui('quick_quote','Checking the content and estimated cost. Nothing has been sent externally yet.'))
        binding = (self.state['server_instance_id'], item['input_id'], text)
        image_revision = self._face_blur_revision
        def receive(data):
            if image_revision != self._face_blur_revision:
                self.state['busy'] = False
                self._emit(); return
            if (data.get('input_id') != binding[1] or data.get('text') != binding[2] or data.get('server_instance_id') != binding[0]
                    or type(data.get('available')) is not bool or data.get('sends_external') is not True):
                raise ValueError(_ui('quick.quote_mismatch', "The quote's server, input or question does not match."))
            if data['available'] and (not isinstance(data.get('quote_id'), str) or not QUOTE_ID.fullmatch(data['quote_id']) or not isinstance(data.get('estimate'), dict)):
                raise ValueError(_ui('quick.quote_invalid', 'The quote ID or cost estimate could not be verified.'))
            checked_blur_note(data.get('face_blur'))
            self._quick_binding = (*binding, data.get('quote_id'))
            self.state.update(quick_quote=data, busy=False)
            self._emit()
        self._emit()
        self._request('POST', '/api/v1/quick_answers/quote', receive, body={'input_id': item['input_id'], 'text': text}, epoch=self._epoch)

    @Slot(str)
    def startQuickAnswer(self, raw):
        if not self._write_ready():
            return
        try:
            body = json.loads(raw)
            quote = self.state.get('quick_quote') or {}
            binding = self._quick_binding
            if (not isinstance(body, dict) or set(body) != {'consent', 'expected_quote_id'} or body['consent'] != {'external_send': True}
                    or not quote.get('available') or not binding or binding[:2] != (self.state['server_instance_id'], (self.state.get('input') or {}).get('input_id'))
                    or body['expected_quote_id'] != binding[3] or quote.get('quote_id') != binding[3] or quote.get('text') != binding[2]):
                raise ValueError(_ui('quick.quote_recheck', 'Recheck the quote for the current input and question, and agree to the external transfer.'))
            cid = uuid4().hex
            body = {'input_id': binding[1], 'text': binding[2], 'consent': {'external_send': True},
                    'expected_quote_id': binding[3], 'command_id': cid, 'expected_server_instance_id': binding[0]}
            command = {'kind': 'quick_answer', 'identity': self.identity, 'server_instance_id': binding[0],
                       'command_id': cid, 'path': '/api/v1/quick_answers', 'body': body}
        except (ValueError, TypeError, KeyError):
            self._error('quick_consent_required', _ui('quick.consent_required', 'Check the quote for the current input and question, and agree to the external transfer.'))
            return
        if self._save_command(command):
            self._send_command()

    def _checked_quick(self, job, *, command=None):
        if not isinstance(job, dict) or job.get('state') not in IMPROVEMENT_STATES or job.get('server_instance_id') != self.state['server_instance_id']:
            raise ValueError(_ui('quick.state_invalid', "The quick answer's server or status could not be verified."))
        _id(job.get('quick_answer_id')); _id(job.get('input_id'))
        if command:
            body = command['body']
            if (job.get('command_id') != command['command_id'] or job.get('input_id') != body['input_id']
                    or job.get('text') != body['text'] or job.get('quote_id') != body['expected_quote_id']):
                raise ValueError(_ui('quick.command_mismatch', 'The quick answer differs from the approved command, input, question or quote.'))
        if not isinstance(job.get('note'), str):
            raise ValueError(_ui('quick.note_missing', 'The quick answer is missing its evidence limitation notice.'))
        return job

    def _remember_quick(self, job):
        self._quick_jobs[job['quick_answer_id']] = job
        while len(self._quick_jobs) > 100:
            terminal = next((qid for qid, value in self._quick_jobs.items() if value.get('state') != 'running'), None)
            if terminal is None:
                break
            self._quick_jobs.pop(terminal)
    @Slot()
    def refreshQuickAnswer(self):
        current = self.state.get('quick_answer') or {}
        if not current.get('quick_answer_id'):
            return
        self._refresh_quick(current)

    def _refresh_quick(self, current):
        qid = _id(current['quick_answer_id'])
        def receive(data):
            job = self._checked_quick(data.get('quick_answer'))
            if job.get('quick_answer_id') != qid or job.get('input_id') != current['input_id'] or job.get('text') != current['text'] or job.get('command_id') != current.get('command_id') or job.get('quote_id') != current.get('quote_id'):
                raise ValueError(_ui('quick.record_mismatch', 'The quick answer record differs from the original request.'))
            self._remember_quick(job)
            if (self.state.get('quick_answer') or {}).get('quick_answer_id') == qid:
                self.state['quick_answer'] = job
            self._emit()
        self._request('GET', '/api/v1/quick_answers/' + qid, receive, key='quick-answer:' + qid)

    @Slot()
    def listQuickAnswers(self):
        item = self.state.get('input') or {}
        if not item.get('input_id'):
            return
        input_id = _id(item['input_id'])
        def receive(data):
            rows = data.get('quick_answers')
            if not isinstance(rows, list) or len(rows) > 2000:
                raise ValueError(_ui('quick.list_invalid', 'The quick answer record list could not be verified.'))
            for row in rows:
                if not isinstance(row, dict) or row.get('state') not in IMPROVEMENT_STATES:
                    raise ValueError(_ui('quick.list_state', "A quick answer record's status could not be verified."))
                _id(row.get('quick_answer_id'))
            self.state['quick_answers'] = rows
            self._emit()
        self._request('GET', '/api/v1/inputs/' + input_id + '/quick_answers', receive, epoch=self._epoch, key='quick-list:' + input_id)

    @Slot(str)
    def selectQuickAnswer(self, quick_answer_id):
        item = self.state.get('input') or {}
        if not any(row.get('quick_answer_id') == quick_answer_id for row in self.state.get('quick_answers', [])):
            self._error('quick_not_listed', _ui('quick.not_listed', "Choose from this input's quick answer records."))
            return
        def receive(data):
            job = self._checked_quick(data.get('quick_answer'))
            if job['quick_answer_id'] != quick_answer_id or job['input_id'] != item.get('input_id'):
                raise ValueError(_ui('quick.selection_mismatch', "The selected quick answer's input or record differs."))
            self._remember_quick(job)
            self.state['quick_answer'] = job
            self._emit()
        self._request('GET', '/api/v1/quick_answers/' + _id(quick_answer_id), receive, epoch=self._epoch)

    @Slot()
    def recoverQuickAnswerCommand(self):
        command = self._command
        if not command or command['kind'] != 'quick_answer' or command['server_instance_id'] != self.state['server_instance_id']:
            self._error('quick_recovery_unavailable', _ui('quick.recovery_unavailable', "Connect to the original server, then check the transfer command's record."))
            return
        advertised = ((self.state.get('capabilities') or {}).get('commands') or {}).get('by_command', [])
        if '/api/v1/quick_answers/by-command/{command_id}' in advertised:
            def receive(data):
                bound = data.get('command')
                if (not isinstance(bound, dict) or bound.get('command_id') != command['command_id']
                        or bound.get('kind') != 'quick_answer.start' or bound.get('state') != 'succeeded'
                        or bound.get('server_instance_id') != command['server_instance_id']):
                    raise ValueError(_ui('quick.command_server', "The external transfer command's server or ID differs."))
                job = self._checked_quick(data.get('quick_answer'), command=command)
                if (bound.get('receipt') or {}).get('quick_answer_id') != job['quick_answer_id']:
                    raise ValueError(_ui('quick.receipt_mismatch', 'The external transfer receipt differs from the result.'))
                if self._command is command and self._clear_command():
                    self._remember_quick(job)
                    self.state.update(quick_answer=job, busy=False, error=None,
                                      message=_ui('quick.recovered_by_command', "Checked the earlier external transfer's result by command ID. Nothing new was sent."))
                    self._emit()
            self._request('GET', '/api/v1/quick_answers/by-command/' + command['command_id'], receive, key='quick-recovery')
            return
        # List summaries omit command_id. Resolve each record by GET, never
        # replaying the paid/external command to discover its outcome.
        def receive(data):
            rows = data.get('quick_answers')
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError(_ui('quick.recovery_too_large', 'The quick answer recovery list is too large. Check the command record on the server.'))
            pending = list(rows)
            def next_record():
                if self._command is not command:
                    return
                if not pending:
                    self.state.update(message=_ui('quick.record_not_found', 'No record was found for that command. The external transfer was not requested again.'), busy=False)
                    self._emit()
                    return
                row = pending.pop(0)
                qid = _id(row.get('quick_answer_id'))
                def detail(data):
                    job = self._checked_quick(data.get('quick_answer'))
                    if job.get('quick_answer_id') != qid or job.get('input_id') != command['body']['input_id']:
                        raise ValueError(_ui('quick.recovery_mismatch', "The recovered record's input or ID differs."))
                    if job.get('command_id') == command['command_id']:
                        self._checked_quick(job, command=command)
                        self._remember_quick(job)
                        if self._clear_command():
                            self.state.update(quick_answer=job, busy=False, error=None,
                                              message=_ui('quick.recovered', "Checked the earlier external transfer command's record. Nothing new was sent."))
                            self._emit()
                    else:
                        next_record()
                self._request('GET', '/api/v1/quick_answers/' + qid, detail, key='quick-recovery-detail:' + qid)
            next_record()
        self._request('GET', '/api/v1/inputs/' + _id(command['body']['input_id']) + '/quick_answers', receive, key='quick-recovery')

    @Slot()
    def refreshConfirmation(self):
        self.confirmation_client.refresh()

    @Slot(str, str)
    def loadConfirmationCrop(self, object_id, condition_id):
        self.confirmation_client.load_crop(object_id, condition_id)

    @Slot(str)
    def startConfirmation(self, packet):
        try:
            body = json.loads(packet)
            if isinstance(body, dict): self.confirmation_client.start(body)
        except (ValueError, TypeError):
            self._error('confirmation_invalid', _ui('confirmation.choose_again', 'Choose a check method again.'))

    @Slot(str)
    def resendConfirmation(self, packet):
        try:
            body = json.loads(packet)
            if isinstance(body, dict): self.confirmation_client.start(body, resend=True)
        except (ValueError, TypeError):
            self._error('confirmation_invalid', _ui('confirmation.choose_again', 'Choose a check method again.'))

    @Slot(str, str, str)
    def reviewConfirmation(self, object_id, condition_id, verdict):
        if verdict in ('true', 'false', 'unset'):
            self.confirmation_client.review(object_id, condition_id, None if verdict == 'unset' else verdict)

    def close(self):
        if self._closed:
            return
        # A transport can close while this window remains visible. Deliver the
        # final state before suppressing signals, so no inert wait clock or
        # write control survives in the renderer. Execution receipts stay put.
        self._finish_interpretation_wait()
        self.state.update(connection='unavailable', connection_reason='transport_error',
                          connection_observed_at=datetime.now(timezone.utc).isoformat(), busy=False)
        self._posting.clear()
        self._emit()
        self.confirmation_client.timer.stop()
        self._closed = True
        self._reset_language_diagnostics()
        self.app_capture.close()
        self.poll.stop()
        for reply in list(self._requests.values()):
            reply.abort()
        self._requests.clear()
