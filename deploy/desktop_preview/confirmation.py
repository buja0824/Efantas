"""App-side confirmation ledger consumer. No model execution or credentials in state.

The immutable run remains untouched. Reads and writes are bound to the selected
run, its object/condition references and the server instance. Unknown model
commands are persisted and may be repeated only through an explicit user action.
"""
from __future__ import annotations
import base64
import json
import math
import os
from pathlib import Path
import re
from uuid import uuid4
from PySide6.QtCore import QBuffer, QIODevice, QTimer, Qt
from PySide6.QtGui import QImageReader

from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_from
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_from(__name__ + "_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z')
METHODS = ('user', 'local_vlm', 'external_vlm')
JOB_STATES = ('running', 'succeeded', 'failed', 'cancelled', 'interrupted')
BLUR_RULES = frozenset(('app_identity', 'app_general', 'out_identity', 'out_general', 'strict', 'unknown_run'))


def image_blur_metadata(headers):
    """Only recognized server labels become image annotations; old servers stay unknown.

    These labels describe server processing, not a promise that every face was
    found. Never infer blurring from the task, a query string or a model name.
    """
    blur, rule = headers.get('x-efantas-face-blur'), headers.get('x-efantas-face-blur-rule')
    if blur is None and rule is None:
        return {'blur': 'unknown'}
    if blur not in ('all', 'partial', 'none') or rule not in BLUR_RULES:
        raise ValueError(_locale.text('native.p2.analysis.confirmation.dd3be62fab', fallback="The image's face-blurring status could not be verified."))
    return {'blur': blur, 'rule': rule}


def checked_blur_note(value):
    """Optional v135 quote text is bounded plain text, not executable content."""
    if value is None:
        return
    if (not isinstance(value, dict) or type(value.get('applied')) is not bool
            or not isinstance(value.get('note'), str) or len(value['note']) > 4000):
        raise ValueError(_locale.text('native.p2.analysis.confirmation.8b9f9c6ded', fallback='The face-blurring note format could not be verified.'))


def ident(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError(_locale.text('native.p2.analysis.confirmation.1fd25019d8', fallback='The verification result ID could not be verified.'))
    return value


def applicable(run):
    return bool(run and run.get('state') == 'succeeded' and any(
        item.get('reason_code') == 'needs_confirmation' or any(
            c.get('reason_code') == 'needs_confirmation' for c in item.get('condition_results') or [])
        for item in (run.get('result') or {}).get('data', {}).get('items', [])))


def checked_job(value, run_id, *, sid=None, command_id=None, method=None):
    if not isinstance(value, dict) or value.get('run_id') != run_id or value.get('state') not in JOB_STATES or value.get('method') not in ('local_vlm', 'external_vlm'):
        raise ValueError(_locale.text('native.p2.analysis.confirmation.92f031c1dc', fallback="The verification job's run ID and state do not match."))
    ident(value.get('job_id'))
    if sid is not None and value.get('server_instance_id') != sid or command_id is not None and value.get('command_id') != command_id or method is not None and value.get('method') != method:
        raise ValueError(_locale.text('native.p2.analysis.confirmation.f55f44c58f', fallback="The confirmation command's server, method or command ID differs from the response."))
    for key in ('total', 'done', 'yes', 'no', 'unsure', 'error', 'skipped'):
        if type(value.get(key)) is not int or value[key] < 0:
            raise ValueError(_locale.text('native.p2.analysis.confirmation.eca2d09e64', fallback="The verification job's progress counts could not be verified."))
    if value['done'] > value['total']:
        raise ValueError(_locale.text('native.p2.analysis.confirmation.e0e44fd20a', fallback='The verification progress exceeds the total.'))
    return value


def checked_confirmation(value, run, task, sid):
    if not isinstance(value, dict) or value.get('run_id') != run.get('run_id') or value.get('server_instance_id') != sid or value.get('state') not in ('none', 'pending', 'complete'):
        raise ValueError(_locale.text('native.p2.analysis.confirmation.71751f0777', fallback='The verification result belongs to a different run or server.'))
    if value['state'] == 'none':
        if value.get('targets'):
            raise ValueError(_locale.text('native.p2.analysis.confirmation.39efbff637', fallback='A result with no verification target contains candidates.'))
        return value
    if value.get('about') not in ('person', 'object') or not task or task.get('task_id') != run.get('task_id'):
        raise ValueError(_locale.text('native.p2.analysis.confirmation.149c139365', fallback='Load the request to verify first.'))
    conditions = value.get('conditions')
    targets = value.get('targets')
    if not isinstance(conditions, list) or len(conditions) > 16 or not isinstance(targets, list) or len(targets) > 10000:
        raise ValueError(_locale.text('native.p2.analysis.confirmation.3895c34ede', fallback='The verification candidate format could not be verified.'))
    known = {c['condition_id']: c for c in task.get('conditions') or []}
    requested = {}
    for condition in conditions:
        cid = ident(condition.get('condition_id'))
        original = known.get(cid)
        if cid in requested or not original or original.get('kind') != 'attribute' or any(condition.get(k) != original.get(k) for k in ('attribute', 'operator', 'value')) or not isinstance(condition.get('claim'), str) or not 1 <= len(condition['claim']) <= 1000:
            raise ValueError(_locale.text('native.p2.analysis.confirmation.ed15604e81', fallback='The sentence to verify differs from the original condition.'))
        requested[cid] = condition
    items = (run.get('result') or {}).get('data', {}).get('items', [])
    detections = {json.dumps(i.get('object_ref'), sort_keys=True): i for i in items if i.get('kind') == 'detection'}
    seen = set()
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError(_locale.text('native.p2.analysis.confirmation.18df13343f', fallback='The verification candidate format is invalid.'))
        oid, cid = ident(target.get('object_id')), ident(target.get('condition_id'))
        key = (oid, cid)
        ref, frame, box = target.get('object_ref'), target.get('frame_ref'), target.get('bbox')
        detection = detections.get(json.dumps(ref, sort_keys=True))
        if key in seen or cid not in requested or not detection or not isinstance(ref, dict) or ref.get('object_id') != oid or ref.get('input_id') not in run.get('input_ids', []) or type(ref.get('frame_index')) is not int or ref['frame_index'] < 0:
            raise ValueError(_locale.text('native.p2.analysis.confirmation.88d373f539', fallback="The verification candidate differs from the run's target."))
        if not isinstance(frame, dict) or frame != detection.get('frame_ref') or frame.get('input_id') != ref['input_id'] or frame.get('frame_index') != ref['frame_index'] or box != detection.get('bbox') or not isinstance(box, list) or len(box) != 4 or not all(type(v) in (int, float) and math.isfinite(v) for v in box):
            raise ValueError(_locale.text('native.p2.analysis.confirmation.bd7fb4562f', fallback="The verification candidate's original scene or region differs."))
        if box[0] < 0 or box[1] < 0 or box[2] <= box[0] or box[3] <= box[1] or box[2] > frame.get('width', 0) or box[3] > frame.get('height', 0) or target.get('crop_uri') != f'/api/v1/runs/{run["run_id"]}/objects/{oid}/crop.jpg':
            raise ValueError(_locale.text('native.p2.analysis.confirmation.ea8ad9ca7b', fallback="The verification candidate's photo address or region could not be verified."))
        observations = [i for i in items if i.get('kind') == 'attribute' and i.get('object_ref') == ref and i.get('condition_id') == cid and i.get('reason_code') == 'needs_confirmation']
        if len(observations) != 1 or detection.get('role_id') != known[cid].get('role_id'):
            raise ValueError(_locale.text('native.p2.analysis.confirmation.5b4b63c9b7', fallback='The candidate differs from the condition that required verification in the run.'))
        if target.get('verdict') not in (None, 'true', 'false') or target.get('by') not in (*METHODS, None) or type(target.get('order')) is not int or target['order'] < 1:
            raise ValueError(_locale.text('native.p2.analysis.confirmation.6055626f03', fallback="The verification candidate's decision could not be verified."))
        score = target.get('similarity')
        if type(score) not in (int, float) or not math.isfinite(score):
            raise ValueError(_locale.text('native.p2.analysis.confirmation.0f84352253', fallback="The verification candidate's similarity could not be verified."))
        seen.add(key)
    counts, derived, methods = value.get('counts'), value.get('derived'), value.get('methods')
    if not isinstance(counts, dict) or not isinstance(derived, dict) or not isinstance(methods, list):
        raise ValueError(_locale.text('native.p2.analysis.confirmation.8d0348abb4', fallback="The verification result's aggregate format could not be verified."))
    for key in ('targets', 'confirmed', 'denied', 'pending', 'settled'):
        if type(counts.get(key)) is not int or counts[key] < 0:
            raise ValueError(_locale.text('native.p2.analysis.confirmation.55ad8ad372', fallback='The verification candidate aggregate could not be verified.'))
    for key in ('matched', 'not_matched', 'undecided'):
        if type(derived.get(key)) is not int or derived[key] < 0:
            raise ValueError(_locale.text('native.p2.analysis.confirmation.79df3119ae', fallback='The post-verification result could not be verified.'))
    objects = derived.get('objects')
    object_ids = {t['object_id'] for t in targets} | {i.get('object_ref', {}).get('object_id') for i in items if i.get('kind') == 'predicate'}
    if not isinstance(objects, list) or any(not isinstance(row, dict) or row.get('object_id') not in object_ids or row.get('original') not in ('true', 'false', 'unknown') or row.get('value') not in ('true', 'false', 'unknown') for row in objects):
        raise ValueError(_locale.text('native.p2.analysis.confirmation.3f97e0fe24', fallback="The verified target's provenance could not be verified."))
    if counts['targets'] != len(targets) or counts['confirmed'] + counts['denied'] + counts['pending'] + counts['settled'] != counts['targets']:
        raise ValueError(_locale.text('native.p2.analysis.confirmation.ff6233ede2', fallback='The verification candidate aggregates do not match the list.'))
    dc = derived.get('count')
    if dc is not None and (not isinstance(dc, dict) or dc.get('scope') not in ('frame', 'unique_tracks', 'appearances') or type(dc.get('complete')) is not bool or dc.get('value') is not None and (type(dc['value']) is not int or dc['value'] < 0)):
        raise ValueError(_locale.text('native.p2.analysis.confirmation.df7955dc8d', fallback='The post-verification aggregate could not be verified.'))
    method_names = set()
    for method in methods:
        name = method.get('method') if isinstance(method, dict) else None
        if name not in METHODS or name in method_names or type(method.get('available')) is not bool or method.get('sends_external') is not (name == 'external_vlm'):
            raise ValueError(_locale.text('native.p2.analysis.confirmation.86e4a39962', fallback="The verification method's transmission scope could not be verified."))
        if name == 'local_vlm' and any(key in method for key in ('quote_id', 'quote', 'consent_required')):
            raise ValueError(_locale.text('native.p2.analysis.confirmation.ed8575a7e6', fallback='Local verification includes external-transmission consent or an estimate.'))
        if name == 'external_vlm' and method['available'] and (method.get('consent_required') != 'external_send' or not re.fullmatch('[a-f0-9]{64}', str(method.get('quote_id', '')))):
            raise ValueError(_locale.text('native.p2.analysis.confirmation.99910e1538', fallback='The external verification transmission estimate could not be verified.'))
        checked_blur_note(method.get('face_blur'))
        method_names.add(name)
    if value.get('job') is not None:
        checked_job(value['job'], run['run_id'], sid=sid)
    return value


class ConfirmationClient:
    def __init__(self, photos):
        self.photos = photos
        self.admin = None
        self.command = None
        self.path = photos._journal.with_name(photos._journal.stem.replace('photo-command-', 'photo-confirmation-') + '.json')
        try:
            if self.path.stat().st_size > 4096:
                raise ValueError('large journal')
            row = json.loads(self.path.read_text())
            if set(row) != {'command_id', 'run_id', 'server_instance_id', 'method'} or row['method'] not in ('local_vlm', 'external_vlm'):
                raise ValueError()
            for k in ('command_id', 'run_id', 'server_instance_id'): ident(row[k])
            self.command = row
        except FileNotFoundError:
            pass
        except (ValueError, OSError, TypeError):
            self.command = {'invalid': True}
        self._seen = None
        photos.stateChanged.connect(self.changed)
        self.timer = QTimer(photos)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)

    def changed(self, _=None):
        p = self.photos
        run, task = p.state.get('run'), p.state.get('task')
        binding = (p.state.get('server_instance_id'), (run or {}).get('run_id'), p._epoch)
        if applicable(run) and task and task.get('task_id') == run.get('task_id') and binding != self._seen:
            self._seen = binding
            QTimer.singleShot(0, self.refresh)

    def snapshot(self):
        self.photos.state['confirmation_command'] = dict(self.command) if self.command else None
        self.photos.state['confirmation_can_user'] = bool(self.admin and getattr(self.admin, '_admin_eligible', lambda: False)())

    def clear_view(self):
        self.timer.stop()
        self.photos.state.update(confirmation=None, confirmation_images={}, confirmation_image_blur={}, confirmation_error=None)

    def bound(self, rid, sid=None):
        p = self.photos
        return bool(not p._closed and p._available() and p.state.get('connection') == 'ready' and (p.state.get('run') or {}).get('run_id') == rid and (sid is None or p.state.get('server_instance_id') == sid))

    def refresh(self):
        p = self.photos
        run = p.state.get('run')
        if not run or not self.bound(run['run_id']) or not applicable(run) or not p.state.get('task'):
            self.timer.stop(); return
        rid, sid, epoch = run['run_id'], p.state['server_instance_id'], p._epoch
        image_revision = getattr(p, '_face_blur_revision', 0)
        def receive(data):
            if image_revision != getattr(p, '_face_blur_revision', 0):
                # A policy update may overlap the one GET already in flight.
                # Its reply is discarded; fetch the new method notes/quote.
                QTimer.singleShot(0, self.refresh)
                return
            info = checked_confirmation(data.get('confirmation'), run, p.state.get('task'), sid)
            p.state.update(confirmation=info, busy=False)
            job = info.get('job') or {}
            if self.command and job.get('command_id') == self.command.get('command_id') and job.get('server_instance_id') == sid and self.command.get('run_id') == rid and self.command.get('method') == job.get('method'):
                self._clear_command()
            if job.get('state') == 'running': self.timer.start()
            else: self.timer.stop()
            p._emit()
        def failed(error):
            if image_revision != getattr(p, '_face_blur_revision', 0):
                return True
            p.state['busy'] = False
            p.state['confirmation_error'] = error; p._emit(); return True
        p._request('GET', f'/api/v1/runs/{ident(rid)}/confirmation', receive, epoch=epoch, on_error=failed,
                   face_blur_revision=image_revision)

    def load_crop(self, object_id, condition_id):
        p = self.photos
        info = p.state.get('confirmation') or {}
        if not self.bound(info.get('run_id'), info.get('server_instance_id')): return
        target = next((t for t in info.get('targets', []) if t['object_id'] == object_id and t['condition_id'] == condition_id), None)
        if not target: return
        uri, epoch = target['crop_uri'], p._epoch
        revision = getattr(p, '_face_blur_revision', 0)
        p.state['confirmation_images'].pop(uri, None)
        p.state.setdefault('confirmation_image_blur', {}).pop(uri, None)
        def receive(raw, headers):
            if revision != getattr(p, '_face_blur_revision', 0):
                return
            blur = image_blur_metadata(headers)
            if headers.get('x-efantas-run', info['run_id']) != info['run_id'] or headers.get('x-efantas-object', object_id) != object_id:
                raise ValueError(_locale.text('native.p2.analysis.confirmation.693ae5f870', fallback='The candidate image differs from the selected run or target.'))
            source = QBuffer(); source.setData(raw); source.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(source)
            size = reader.size()
            if size.width() < 1 or size.height() < 1 or size.width() * size.height() > 16_000_000:
                raise ValueError(_locale.text('native.p2.analysis.confirmation.d7189d7738', fallback='The candidate photo size could not be verified.'))
            if size.width() > 1024 or size.height() > 1024:
                reader.setScaledSize(size.scaled(1024, 1024, Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read()
            if image.isNull(): raise ValueError(_locale.text('native.p2.analysis.confirmation.f26ccb7241', fallback='The candidate photo could not be read.'))
            output = QBuffer(); output.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(output, 'JPEG')
            images = p.state['confirmation_images']
            images[uri] = 'data:image/jpeg;base64,' + base64.b64encode(bytes(output.data())).decode('ascii')
            p.state.setdefault('confirmation_image_blur', {})[uri] = blur
            while len(images) > 24 or sum(len(v) for v in images.values()) > 24 * 1024 * 1024:
                removed = next(iter(images)); images.pop(removed)
                p.state['confirmation_image_blur'].pop(removed, None)
            p.state['confirmation_error'] = None
            p._emit()
        def failed(error):
            if revision != getattr(p, '_face_blur_revision', 0):
                return True
            p.state['confirmation_error'] = error
            p._emit(); return True
        p._request('GET', uri, receive, epoch=epoch, image=True, image_headers=True, on_error=failed, limit=8 * 1024 * 1024)

    def _clear_command(self):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            self.photos._error('journal_unavailable', _locale.text('native.p2.analysis.confirmation.8f8927da6c', fallback='The verification command journal could not be cleared. No new request will be sent.'))
            return False
        self.command = None
        return True

    def start(self, body, *, resend=False):
        p = self.photos
        info = p.state.get('confirmation') or {}
        rid, sid = info.get('run_id'), info.get('server_instance_id')
        if not self.bound(rid, sid) or not p._write_ready(resend=resend, confirmation=True): return
        if not p.state.get('can_write') or p.busy or p.unresolved and not (resend and self.command and not p._command and not p._session_command): return
        method = body.get('method')
        option = next((m for m in info.get('methods', []) if m.get('method') == method), {})
        if method not in ('local_vlm', 'external_vlm', 'cancel') or set(body) - {'method', 'consent', 'expected_quote_id'}: return
        if method != 'cancel' and (not resend and option.get('available') is not True or info.get('blocked')): return
        if method == 'local_vlm' and set(body) != {'method'}: return
        if method == 'external_vlm' and (body.get('consent') != {'external_send': True} or body.get('expected_quote_id') != option.get('quote_id')): return
        if method == 'cancel' and (set(body) != {'method'} or (info.get('job') or {}).get('state') != 'running'): return
        if resend:
            if self.command.get('server_instance_id') != sid or self.command.get('run_id') != rid or self.command.get('method') != method: return
            cid = self.command['command_id']
        else: cid = uuid4().hex
        if method != 'cancel':
            row = {'command_id': cid, 'run_id': rid, 'server_instance_id': sid, 'method': method}
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temp = self.path.with_suffix('.tmp')
                fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, 'w') as out:
                    json.dump(row, out); out.flush(); os.fsync(out.fileno())
                temp.replace(self.path); self.command = row
            except OSError:
                p._error('journal_unavailable', _locale.text('native.p2.analysis.confirmation.ffcd72a9c0', fallback='The verification command was not sent because its record could not be saved.')); return
        p.state['confirmation_error'] = None
        payload = {**body, 'expected_server_instance_id': sid}
        if method != 'cancel': payload['command_id'] = cid
        epoch = p._epoch
        image_revision = getattr(p, '_face_blur_revision', 0)
        def receive(data):
            job = checked_job(data.get('job'), rid, sid=sid, command_id=cid if method != 'cancel' else None, method=method if method != 'cancel' else (info.get('job') or {}).get('method'))
            if method == 'cancel' and job.get('job_id') != (info.get('job') or {}).get('job_id'):
                raise ValueError(_locale.text('native.p2.analysis.confirmation.3aab15abf9', fallback='The stopped verification job differs from the requested job.'))
            if (method != 'cancel' and self.command and self.command.get('command_id') == cid
                    and not self._clear_command()): return
            p.state['busy'] = False
            current = p.state.get('confirmation')
            if (image_revision == getattr(p, '_face_blur_revision', 0) and isinstance(current, dict)
                    and current.get('run_id') == rid and current.get('server_instance_id') == sid):
                current['job'] = job
            # A policy update revokes loaded methods/quotes. Resolve the posted
            # command, then read fresh state without resurrecting its old view.
            p.state['confirmation_error'] = None
            self.refresh(); p._emit()
        def failed(error):
            if method != 'cancel' and error.get('code') in ('method_unavailable', 'quote_changed', 'quote_required', 'confirmation_not_applicable', 'policy_person_phrase_disabled', 'consent_required', 'confirmation_running', 'bad_request'):
                self._clear_command()
            p.state['busy'] = False
            p.state['confirmation_error'] = error
            # New quote requires a new explicit confirmation. Never replay.
            self.refresh(); p._emit(); return True
        p._request('POST', f'/api/v1/runs/{ident(rid)}/confirmation', receive, body=payload, epoch=epoch, on_error=failed)
        p._emit()

    def review(self, object_id, condition_id, verdict):
        p = self.photos
        info = p.state.get('confirmation') or {}
        rid, sid, epoch = info.get('run_id'), info.get('server_instance_id'), p._epoch
        image_revision = getattr(p, '_face_blur_revision', 0)
        if verdict not in ('true', 'false', None) or not self.admin or not self.admin._writable() or not p._write_ready() or not self.bound(rid, sid): return
        target = next((t for t in info.get('targets', []) if t['object_id'] == object_id and t['condition_id'] == condition_id), None)
        if not target or target['crop_uri'] not in p.state['confirmation_images'] or info.get('blocked'): return
        # Token stays in this native closure and native HTTP header only.
        def got_token(token):
            if (not self.bound(rid, sid) or p._epoch != epoch or not self.admin._writable()
                    or image_revision != getattr(p, '_face_blur_revision', 0)
                    or target['crop_uri'] not in p.state['confirmation_images']): return
            def receive(data):
                if image_revision != getattr(p, '_face_blur_revision', 0):
                    self.refresh()
                    return
                value = checked_confirmation(data.get('confirmation'), p.state['run'], p.state['task'], sid)
                p.state.update(confirmation=value, confirmation_error=None); p._emit()
            payload = {'method': 'user', 'verdicts': [{'object_id': object_id, 'condition_id': condition_id, 'verdict': verdict}], 'expected_server_instance_id': sid}
            p._request('POST', f'/api/v1/runs/{ident(rid)}/confirmation', receive, body=payload, token=token, epoch=epoch)
        self.admin._with_token(got_token)
