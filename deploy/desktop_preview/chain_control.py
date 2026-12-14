"""Opt-in configuration and restart operations with one native pending journal."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot, Property
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

PATHS = {'set_layer': '/api/device/layer', 'remove_layer': '/api/device/remove_layer', 'deploy': '/api/device/deploy', 'restore_layer': '/api/device/restore_layer'}
PATHS['stop_search'] = '/api/search/stop'
PATHS['restart_search'] = PATHS['start_search'] = '/api/search'
SERVER_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z')


def deploy_request(command):
    return {key: command[key] for key in ('layer', 'card', 'expected_revision', 'expected_server_instance_id')}


def request_digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def resource_identity(report):
    if not isinstance(report, dict):
        return report
    # Live CPU/GPU percentages and free memory naturally move between two GETs.
    # Bind approval to the selected model estimate and risk category instead.
    return {key: report.get(key) for key in ('layers', 'low_mb', 'high_mb', 'unknown', 'risk', 'ram_total_mb', 'basis')}


def local_module(name):
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('efantas_' + name, Path(__file__).with_name(name + '.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_preview_errors = local_module('preview_errors')
_locale = local_module('app_locale')


def source(value):
    chain = value.get('chain', {})
    layers, names = chain.get('layers'), chain.get('chain_names')
    if (not isinstance(layers, dict) or not isinstance(names, list)
            or any(not isinstance(n, str) or n not in layers or not isinstance(layers[n], dict) for n in names)
            or len(names) != len(set(names))):
        raise ValueError(_locale.text('native.p2.analysis.chain_control.a861b8696e', fallback='The original chain configuration is unavailable for editing.'))
    return {'layers': layers, 'chain': names}


def revision(man):
    # Public config_revision contract: native JSON preserves the server's numbers.
    return hashlib.sha256(json.dumps(man, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()[:12]


def plan(data, device, config):
    man = source(device)
    if data.get('source') != man or (config.get('requested') or {}).get('revision') != revision(man):
        raise ValueError(_locale.text('native.p2.analysis.chain_control.98dee16314', fallback='The configuration changed. Fetch the latest configuration before editing again.'))
    if (device.get('job') or {}).get('running') is not False:
        raise ValueError(_locale.text('native.p2.analysis.chain_control.a8e05ea22f', fallback='A device job is running, or its status could not be verified.'))
    name, action = data.get('name'), data.get('action')
    if not isinstance(name, str) or name not in man['layers'] or (name not in man['chain'] and not (name == 'edge_llm' and action == 'remove_layer')) or action not in ('set_layer', 'remove_layer'):
        raise ValueError(_locale.text('native.p2.analysis.chain_control.173a9f4bf5', fallback='Select the stage to change.'))
    layers, names = man['layers'], man['chain']
    kind = lambda n: layers[n].get('type') or ('detect' if (n.startswith('detector') or n == 'person_detector') else 'attribute')
    base = next((n for n in names if layers[n].get('base')), None) or next((n for n in names if kind(n) == 'detect'), None)
    matcher = next((n for n in names if kind(n) == 'attribute'), None)
    after = copy.deepcopy(man)
    command = {'name': name, 'expected_revision': revision(man)}
    if action == 'remove_layer':
        if name in (base, matcher):
            raise ValueError(_locale.text('native.p2.analysis.chain_control.9dec1f19bc', fallback='Prepare replacement models before changing the primary detector or matcher. They cannot be removed here.'))
        del after['layers'][name]
        if name in after['chain']: after['chain'].remove(name)
    else:
        enabled, make_base, targets = data.get('enabled'), data.get('base'), data.get('target_types')
        if (type(enabled) is not bool or type(make_base) is not bool or not isinstance(targets, list)
                or len(targets) > 32 or any(not isinstance(t, str) or not re.fullmatch(r'[\w][\w.-]{0,127}', t) for t in targets)
                or len(targets) != len(set(targets))):
            raise ValueError(_locale.text('native.p2.analysis.chain_control.13615b0a79', fallback='Check the enabled setting and target type input.'))
        if not enabled and name in (base, matcher):
            raise ValueError(_locale.text('native.p2.analysis.chain_control.e65fcd60fe', fallback='The primary detector and matcher cannot be disabled.'))
        if make_base and (kind(name) != 'detect' or not enabled):
            raise ValueError(_locale.text('native.p2.analysis.chain_control.fe0867f4ef', fallback='Only an enabled detection stage can be designated as the primary detector.'))
        current = layers[name]
        if enabled != bool(current.get('enabled', True)):
            command['enabled'] = enabled
            after['layers'][name]['enabled'] = enabled
        if targets != (current.get('target_types') or []):
            command['target_types'] = targets
            if targets:
                after['layers'][name]['target_types'] = targets
            else:
                after['layers'][name].pop('target_types', None)
        if make_base and name != base:
            command['base'] = True
            for layer in after['layers'].values():
                layer.pop('base', None)
            after['layers'][name].update(base=True, enabled=True)
        if len(command) == 2:
            raise ValueError(_locale.text('native.p2.analysis.chain_control.73a0439987', fallback='Enter settings that differ from the current configuration.'))
    changes = []
    next_base = next((n for n in after['chain'] if after['layers'][n].get('base')), None) or next((n for n in after['chain'] if kind(n) == 'detect'), None)
    for n in names + ([name] if name not in names else []):
        before, new = layers[n], after['layers'].get(n)
        if new is None:
            changes.append({'name': n, 'field': _locale.text('native.p2.analysis.chain_control.ada1468595', fallback='Remove stage'), 'before': before, 'after': None})
        else:
            for key in ('enabled', 'base', 'target_types'):
                default = True if key == 'enabled' else False if key == 'base' else []
                old_value = n == base if key == 'base' else before.get(key, default)
                new_value = n == next_base if key == 'base' else new.get(key, default)
                if old_value != new_value:
                    changes.append({'name': n, 'field': key, 'before': old_value, 'after': new_value})
    return {'action': action, 'command': command, 'source': man, 'changes': changes,
            'chain': {'before': names, 'after': after['chain']}}


def interpret(status, value, ok, command, lookup=False):
    unknown = {'outcome': 'unknown', 'unresolved': True, 'message': _locale.text('native.p2.analysis.chain_control.3eeb88d4c4', fallback='The save outcome is unknown. Checking command records without resending.')}
    if not isinstance(value, dict):
        return unknown
    matches = value.get('command_id') == command['command_id'] and value.get('kind', command['action']) == command['action']
    state = value.get('state')
    if matches:
        saved_layer = value.get('layer')
        valid_layer = saved_layer == command['name'] if command['action'] == 'remove_layer' else isinstance(saved_layer, dict)
        if (ok and status == 200 and value.get('ok') is True and valid_layer
                and value.get('command_tracked') is True and value.get('revision_checked') is True
                and isinstance(value.get('saved_revision'), str) and value['saved_revision']
                and type(value.get('restart_needed')) is bool
                and (('state' not in value and 'saved' not in value) or (state == 'done' and value.get('saved') is True))):
            return {'outcome': 'saved', 'unresolved': False, 'saved_revision': value['saved_revision'],
                    'message': _locale.text('native.p2.analysis.chain_control.99554106a7', fallback="The configuration was saved. Compare the device's saved configuration with the run-start record under applied settings. Restart execution separately.")}
        if ok and status in (200, 202) and state == 'in_progress' and value.get('saved') is False:
            return {'outcome': 'in_progress', 'unresolved': True, 'message': _locale.text('native.p2.analysis.chain_control.4aba215a65', fallback='The server is saving the configuration.')}
        if state == 'rejected' and value.get('saved') is False and ((lookup and ok and status == 200) or status in (400, 409, 422, 503)):
            return {'outcome': 'rejected', 'unresolved': False, 'message': str(value.get('error') or _locale.text('native.p2.analysis.chain_control.6b12edccdd', fallback='Rejected before saving.'))[:600]}
        if state == 'failed' and value.get('saved') == 'unknown':
            return {**unknown, 'outcome': 'failed', 'message': _locale.text('native.p2.analysis.chain_control.b2cd68279e', fallback='An error occurred while saving, so the outcome must be checked. Check the command records.')}
    if not lookup and 'state' not in value and 'saved' not in value and ('command_id' not in value or matches) and status in (400, 401, 403, 409, 422, 501, 503) and value.get('error'):
        return {'outcome': 'rejected', 'unresolved': False, 'message': str(value['error'])[:600]}
    return unknown


class ChainClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, read_client, journal_path, parent=None, *, allow_edit=True, allow_deploy=False, allow_restore=False, allow_restart=False, allow_search=False, allow_stop=False):
        super().__init__(parent)
        self.read_client, self.journal_path = read_client, Path(journal_path)
        self.allow_edit, self.allow_deploy = allow_edit, allow_deploy
        self.allow_restore = allow_restore
        self.allow_restart, self.allow_search = allow_restart, allow_search
        self.allow_stop = allow_stop
        self.stopping = local_module('search_stop')
        self.searching = local_module('search_request')
        self.restarting = local_module('search_restart')
        self.deployment = local_module('model_deploy')
        self.restoration = local_module('config_restore')
        self.action = None
        self.progress, self.job_checking = [], False
        self.job = {}
        self.cancel_busy = self.cancel_requested = False
        self.cancel_message = ''
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.closed = self.busy = self.checking = self.unresolved = self.journal_error = False
        self.command = self.review = None
        self.workflow_owner = None
        self.capability_guard = lambda action: ''
        self.state = {'outcome': 'idle', 'message': ''}
        self.pending, self.requests = set(), []
        self.poll = QTimer(self)
        self.poll.setInterval(2000)
        self.poll.timeout.connect(self.refresh)
        if self.journal_path.exists():
            try:
                stored = json.loads(self.journal_path.read_text(encoding='utf-8'))
                c = stored['command']
                if (stored['origin'] != getattr(read_client, 'identity', read_client.origin) or c['action'] not in PATHS
                        or not re.fullmatch(r'[0-9a-f]{32}', c['command_id']) or not isinstance(c['name'], str)):
                    raise ValueError()
                if c['action'] == 'stop_search':
                    if c.get('stop_receipt_version') != 1 or type(c.get('expected_generation')) is not int or c['expected_generation'] < 0 or not isinstance(c.get('baseline'), dict) or 'query_id' not in c['baseline']:
                        raise ValueError()
                if c['action'] in ('restart_search', 'start_search'):
                    if c.get('receipt_version') == 1:
                        self.searching.context_body({**c['body'], 'options': c['body']})
                        if type(c.get('expected_generation')) is not int or c['expected_generation'] < 0 or not isinstance(c.get('baseline'), dict):
                            raise ValueError()
                    elif c['action'] != 'restart_search' or not isinstance(c.get('body'), dict) or type(c.get('baseline', {}).get('runner', {}).get('generation')) is not int:
                        raise ValueError()
                if c['action'] == 'deploy' and c.get('receipt_contract') == 124:
                    if (not isinstance(c.get('expected_server_instance_id'), str)
                            or not SERVER_ID.fullmatch(c['expected_server_instance_id'])
                            or c.get('request_digest') != request_digest(deploy_request(c))
                            or (c.get('server_fingerprint') is not None
                                and not re.fullmatch(r'[a-f0-9]{12}', c['server_fingerprint']))):
                        raise ValueError()
                self.command, self.unresolved = c, True
                self.action = c['action']
                self.state = {'outcome': 'unknown', 'message': _locale.text('native.p2.analysis.chain_control.b058718281', fallback='Checking the previous configuration-change request outcome.')}
            except (OSError, ValueError, KeyError, TypeError):
                self.journal_error = True
                self.state = {'outcome': 'unknown', 'message': _locale.text('native.p2.analysis.chain_control.08d507a489', fallback='The previous request record could not be read. Check the request journal in the app data directory.')}

    @Property(bool, constant=True)
    def allowConfiguration(self):
        return self.allow_edit

    @Property(bool, constant=True)
    def allowModelDeploy(self):
        return self.allow_deploy

    @Property(bool, constant=True)
    def allowRestore(self):
        return self.allow_restore

    @Property(bool, constant=True)
    def allowRestart(self):
        return self.allow_restart

    @Property(bool, constant=True)
    def allowSearch(self):
        return self.allow_search

    @Property(bool, constant=True)
    def allowStop(self):
        return self.allow_stop

    @Property(str, constant=True)
    def deploySlots(self):
        return json.dumps({key: {**slot, 'label_key': self.deployment.SLOT_LABEL_KEYS[key]}
                           for key, slot in self.deployment.SLOTS.items()}, ensure_ascii=False)

    def _emit(self):
        if not self.closed:
            self.stateChanged.emit(json.dumps({**self.state, 'busy': self.busy or self.workflow_owner is not None, 'unresolved': self.unresolved or self.journal_error,
                'action': self.action, 'progress': self.progress, 'job': self.job,
                'cancel_busy': self.cancel_busy, 'cancel_requested': self.cancel_requested, 'cancel_message': self.cancel_message,
                'review': self.review, 'name': (self.command or {}).get('name'),
                'legacy_deployment': bool(self.command and self.command.get('action') == 'deploy'
                                          and self.command.get('receipt_contract') != 124),
                'confirmed': self.restoration.identity(self.command or {}),
                'card': (self.command or {}).get('card'), 'command_id': (self.command or {}).get('command_id')}, ensure_ascii=False))

    def _request(self, method, path, body, callback):
        assert ((method == 'GET' and (path in ('/api/state', '/api/device', '/api/device/config', '/api/device/job', '/api/domains', '/api/llm/capabilities', '/api/chain/capabilities', '/api/v1/capabilities', '/api/v1/setup') or re.fullmatch(r'/api/device/command/[0-9a-f]{32}', path)))
                or (method == 'POST' and (path in PATHS.values() or path in ('/api/search/preview', '/api/chain/validate', '/api/device/job/cancel'))))
        request = QNetworkRequest(QUrl(self.read_client.origin + path))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(480000 if path == '/api/search/preview' else 6000)
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setRawHeader(b'Content-Type', b'application/json')
        reply = self.network.get(request) if method == 'GET' else self.network.post(request, json.dumps(body, allow_nan=False).encode())
        self.pending.add(reply)
        self.requests.append((method, path))
        buffer = bytearray()
        def consume():
            if reply.isOpen():
                buffer.extend(bytes(reply.readAll()))
            if len(buffer) > 2 * 1024 * 1024:
                reply.abort()
        def done():
            consume()
            self.pending.discard(reply)
            try:
                value = json.loads(buffer) if len(buffer) <= 2 * 1024 * 1024 else None
            except (ValueError, UnicodeDecodeError):
                value = None
            if not self.closed:
                callback(reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute), value,
                         reply.error() == QNetworkReply.NetworkError.NoError)
            reply.deleteLater()
        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    def _reject(self, error, *, preview=None):
        self.busy = False
        self.review = None
        self.state = {'outcome': 'rejected', 'message': str(error)[:600]}
        if preview is not None:
            self.state['preview_error'] = preview['preview_error']
            if preview['message_key']:
                self.state['app_message_key'] = preview['message_key']
        self._emit()

    @Slot(str)
    def prepare(self, raw, *, owner=None):
        if self.workflow_owner is not None and self.workflow_owner is not owner:
            return
        if self.closed or self.busy or self.unresolved or self.journal_error or not self.read_client.running:
            return
        try:
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError()
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError()
            action = data.get('action')
            data.pop('_setup_repair_verified', None)
            allowed = {'set_layer': self.allow_edit, 'remove_layer': self.allow_edit, 'deploy': self.allow_deploy, 'restore_layer': self.allow_restore, 'restart_search': self.allow_restart, 'start_search': self.allow_search, 'stop_search': self.allow_stop}
            if not allowed.get(action):
                raise ValueError()
            self.action = action
            blocked = self.capability_guard(action)
            if blocked:
                self._reject(blocked)
                return
        except (ValueError, TypeError):
            self._reject(_locale.text('native.p2.analysis.chain_control.ce0f64249b', fallback='Review your edits.'))
            return
        if (action == 'restore_layer' and self.state.get('outcome') == 'rejected' and self.state.get('retryable') is False
                and self.restoration.identity(data) == self.restoration.identity(self.command or {})):
            self._emit()
            return
        self.busy, self.review = True, None
        self.action = action
        self.command = None
        self.progress = []
        self.job = {}
        self.cancel_requested = False
        self.cancel_message = ''
        self.state = {'outcome': 'checking', 'message': _locale.text('native.p2.analysis.chain_control.1220ea4779', fallback='Review the configuration and changes before saving.')}
        self._emit()
        def ready(prepared):
            self.review = {**prepared, 'token': uuid.uuid4().hex}
            self.busy = False
            self.state = {'outcome': 'review', 'message': _locale.text('native.p2.analysis.chain_control.4a930be9be', fallback='Review the current search before stopping it.') if self.action == 'stop_search' else _locale.text('native.p2.analysis.chain_control.0be72f58f0', fallback='Review the conditions before starting the search.') if self.action in ('restart_search', 'start_search') else _locale.text('native.p2.analysis.chain_control.80af5756c3', fallback='Review the changes before saving.')}
            self._emit()
        if action in ('restart_search', 'start_search') and owner is None:
            # Manual review compiles once only after the user's explicit click.
            data['_review_query'] = True
            for key in ('query_preview', 'preview_expires', 'preview_token', 'preview_query_id'):
                data.pop(key, None)
        if action == 'deploy':
            self._read_deploy_plan(data, ready)
        else:
            self._read_plan(data, ready)

    def _read_deploy_server(self, ready, expected=None, failed=None):
        """Bind deployment to a native GET, never to a renderer supplied ID."""
        def checked(status, packet, ok):
            try:
                sid = packet.get('server_instance_id') if isinstance(packet, dict) else None
                observed = getattr(self, 'setup_server_sid', lambda: None)()
                if (not ok or status != 200 or not isinstance(packet, dict)
                        or packet.get('api_version') != 'efantas.api/v0'
                        or not isinstance(sid, str) or not SERVER_ID.fullmatch(sid)):
                    raise ValueError(_locale.text('native.p2.analysis.chain_control.618c81b641', fallback='The deployment server could not be verified. Check the connection and prepare again.'))
                if (expected is not None and sid != expected) or (observed and observed != sid):
                    raise ValueError(_locale.text('native.p2.analysis.chain_control.d4031f14d6', fallback='The deployment server changed. Check the connection and analysis readiness again.'))
                ready(sid)
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                (failed or self._reject)(error)
        self._request('GET', '/api/v1/capabilities', None, checked)

    def _read_deploy_plan(self, intent, ready, expected=None):
        data = copy.deepcopy(intent)
        # Every invocation gets a new native proof, including the final confirmation.
        data.pop('_setup_repair_verified', None)
        repair = data.get('setup_repair') is True
        repair_rows = {'matcher': ('attribute_matcher', ('missing', 'incomplete')), 'detector': ('detector', ('missing',))}
        if repair and data.get('layer') not in repair_rows:
            self._reject(_locale.text('native.p2.analysis.chain_control.d02ff0a4d3', fallback='Only missing files for the primary detector or attribute matcher can be prepared again.'))
            return
        def identified(sid):
            for key in ('expected_server_instance_id', 'server_instance_id'):
                if key in data and data[key] != sid:
                    self._reject(_locale.text('native.p2.analysis.chain_control.cc57fea380', fallback='The supplied server information differs from the current connection. Check the connection again.'))
                    return
            def read_plan():
                def planned(prepared):
                    def confirmed(final_sid):
                        prepared['command']['expected_server_instance_id'] = final_sid
                        ready({**prepared, 'server_instance_id': final_sid, 'intent': copy.deepcopy(intent),
                               **({'setup_repair_sid': final_sid} if repair else {})})
                    # A changed server with an identical config revision is still rejected.
                    self._read_deploy_server(confirmed, sid)
                self._read_plan(data, planned)
            if not repair:
                read_plan()
                return
            def checked_setup(status, packet, ok):
                try:
                    if (not ok or status != 200 or not isinstance(packet, dict)
                            or packet.get('api_version') != 'efantas.api/v0' or packet.get('server_instance_id') != sid):
                        raise ValueError(_locale.text('native.p2.analysis.chain_control.1819c0b1cc', fallback='The server and readiness for restoring files could not be verified.'))
                    row_id, missing_states = repair_rows[data['layer']]
                    items = packet['data']['items']
                    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                        raise ValueError(_locale.text('native.p2.analysis.chain_control.c4637b531a', fallback='The model preparation item format could not be verified.'))
                    matches = [item for item in items if item.get('id') == row_id]
                    if len(matches) != 1:
                        raise ValueError(_locale.text('native.p2.analysis.chain_control.7d5a186238', fallback='A single model item to prepare again could not be identified.'))
                    row = matches[0]
                    if (row.get('state') not in missing_states or row.get('model', {}).get('card_id') != data.get('card')
                            or row.get('how', {}).get('kind') != 'deploy'
                            or row.get('how', {}).get('method') != 'POST'
                            or row.get('how', {}).get('path') != '/api/device/deploy'
                            or row.get('how', {}).get('body') != {'layer': data['layer'], 'card': data['card']}):
                        raise ValueError(_locale.text('native.p2.analysis.chain_control.1f0eb37baf', fallback='Readiness changed. Review the analysis preparation screen again.'))
                    data['_setup_repair_verified'] = True
                    read_plan()
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    self._reject(error)
            self._request('GET', '/api/v1/setup', None, checked_setup)
        self._read_deploy_server(identified, expected)

    def _read_plan(self, data, ready):
        if data['action'] == 'stop_search':
            def checked(state, device, config):
                try:
                    ready(self.stopping.plan(data, state, device))
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    self._reject(error)
            self._read_execution(checked, self._reject, stop=True)
            return
        if data['action'] in ('restart_search', 'start_search'):
            def catalog_received(status, catalog, ok):
                if not ok or status != 200 or not isinstance(catalog, dict):
                    self._reject(_locale.text('native.p2.analysis.chain_control.0b1399df97', fallback='The domain list could not be retrieved.'))
                    return
                def checked(state, device, config):
                    try:
                        prepared = self.searching.plan(data, state, device, config, catalog, source, revision)
                    except (ValueError, TypeError, KeyError, AttributeError) as error:
                        self._reject(error)
                        return
                    if data.get('query_preview'):
                        def verified(status, caps, ok):
                            try:
                                if not ok or status != 200:
                                    raise ValueError(_locale.text('native.p2.analysis.chain_control.c68969d87b', fallback='LLM settings could not be verified. Connect and review the conditions again.'))
                                self.searching.validate_preview(data, caps)
                                ready(prepared)
                            except (ValueError, TypeError, KeyError, AttributeError) as error:
                                self._reject(error)
                        self._request('GET', '/api/llm/capabilities', None, verified)
                    elif data.get('_review_query'):
                        body = prepared['command']['body']
                        def interpreted(status, value, ok):
                            if self.closed:
                                return
                            try:
                                if (not ok or type(status) is not int or status != 200 or not isinstance(value, dict)
                                        or value.get('ok') is not True or 'code' in value):
                                    advice = _preview_errors.classify(status, value)
                                    key, message = advice['message_key'], advice['message']
                                    self._reject(_locale.text(key, fallback=message) if key else message, preview=advice)
                                    return
                                bound = self.searching.bind_preview(data, prepared, value)
                                ready(self.searching.plan(bound, state, device, config, catalog, source, revision))
                            except (ValueError, TypeError, KeyError, AttributeError) as error:
                                self._reject(error)
                        self._request('POST', '/api/search/preview',
                                      {k: body[k] for k in ('request', 'domain', 'domain_version')}, interpreted)
                    else:
                        ready(prepared)
                self._read_execution(checked, self._reject)
            self._request('GET', '/api/domains', None, catalog_received)
            return
        def device_received(status, device, ok):
            if not ok or status != 200 or not isinstance(device, dict):
                self._reject(_locale.text('native.p2.analysis.chain_control.6ee5217e18', fallback='The current chain could not be retrieved.'))
                return
            def config_received(status, config, ok):
                try:
                    if not ok or status != 200 or not isinstance(config, dict):
                        raise ValueError(_locale.text('native.p2.analysis.chain_control.aa130de451', fallback='The configuration revision could not be retrieved.'))
                    if data['action'] == 'deploy':
                        prepared = self.deployment.plan(data, device, config, source, revision)
                    elif data['action'] == 'restore_layer':
                        prepared = self.restoration.plan(data, device, config, source, revision)
                    else:
                        prepared = plan(data, device, config)
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    self._reject(error)
                    return
                estimator = getattr(self, 'resource_estimator', None)
                if data['action'] == 'deploy' and estimator:
                    estimator(data['layer'], data['card'], device, lambda report: ready({**prepared, 'resource_review': report}))
                else:
                    ready(prepared)
            self._request('GET', '/api/device/config', None, config_received)
        self._request('GET', '/api/device', None, device_received)

    @Slot(str)
    def submit(self, token, *, owner=None):
        if self.workflow_owner is not None and self.workflow_owner is not owner:
            return
        if (self.closed or self.busy or self.unresolved or self.journal_error or not self.read_client.running
                or not self.review or token != self.review['token']):
            return
        review = self.review
        if review['action'] == 'deploy':
            self.busy = True
            self.state = {'outcome': 'checking', 'message': _locale.text('native.p2.analysis.chain_control.4a6f8eb41c', fallback='Rechecking the deployment server and model configuration before sending.')}
            self._emit()
            def rechecked(prepared):
                try:
                    if any(prepared.get(key) != review.get(key) for key in
                           ('server_instance_id', 'source', 'card_source', 'command', 'mode')):
                        raise ValueError(_locale.text('native.p2.analysis.chain_control.3175baa698', fallback='The deployment model or configuration changed. Review the changes again.'))
                    # Keep the reviewed resource report; a changed estimate needs a new review.
                    if resource_identity(prepared.get('resource_review')) != resource_identity(review.get('resource_review')):
                        raise ValueError(_locale.text('native.p2.analysis.chain_control.7902c0c45f', fallback='Estimated resource usage changed. Review the deployment again.'))
                    self._send(prepared)
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    self._reject(error)
            sid = review.get('server_instance_id')
            if not isinstance(sid, str) or not SERVER_ID.fullmatch(sid) or not isinstance(review.get('intent'), dict):
                self._reject(_locale.text('native.p2.analysis.chain_control.a51ca7c490', fallback='Verify the deployment server again. The previous review cannot authorize deployment.'))
                return
            self._read_deploy_plan(review['intent'], rechecked, sid)
            return
        if review['action'] in ('restore_layer', 'restart_search', 'start_search', 'stop_search'):
            self.busy = True
            self.state = {'outcome': 'checking', 'message': _locale.text('native.p2.analysis.chain_control.56947bd16d', fallback='Rechecking the confirmed request and device configuration before sending.')}
            self._emit()
            self._read_plan(review['intent'], lambda prepared: self._send(review))
        else:
            self._send(review)

    def _send(self, review):
        blocked = self.capability_guard(review['action'])
        if blocked:
            self._reject(blocked)
            return
        self.command = {**review['command'], 'action': review['action'], 'command_id': uuid.uuid4().hex}
        if review['action'] == 'deploy':
            try:
                sid = self.command.get('expected_server_instance_id')
                if not isinstance(sid, str) or not SERVER_ID.fullmatch(sid) or sid != review.get('server_instance_id'):
                    raise ValueError(_locale.text('native.p2.analysis.chain_control.a7fe9ab5b0', fallback='Verify the deployment server before requesting again.'))
                self.command.update(receipt_contract=124, request_digest=request_digest(deploy_request(self.command)))
            except (ValueError, TypeError, KeyError) as error:
                self._reject(error)
                return
        try:
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.journal_path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'origin': getattr(self.read_client, 'identity', self.read_client.origin), 'command': self.command}, allow_nan=False), encoding='utf-8')
            os.replace(temporary, self.journal_path)
        except (OSError, ValueError, TypeError) as error:
            self._reject(error)
            return
        self.busy = self.unresolved = True
        self.review = None
        self.state = {'outcome': 'sending', 'message': _locale.text('native.p2.analysis.chain_control.9016f16608', fallback='Requesting a stop for the reviewed search.') if self.action == 'stop_search' else _locale.text('native.p2.analysis.chain_control.178f6efc91', fallback='Requesting a search with the confirmed conditions.') if self.action in ('restart_search', 'start_search') else _locale.text('native.p2.analysis.chain_control.d2b71dfa21', fallback='Requesting model deployment. The request will not be resent while waiting for a response.') if self.action == 'deploy' else _locale.text('native.p2.analysis.chain_control.3ddfbecacb', fallback='Saving the updated configuration on the server.')}
        self._emit()
        self.poll.start()
        body = {k: v for k, v in self.command.items() if k not in (('action', 'name') if self.action == 'deploy' else ('action',))}
        if self.action == 'deploy':
            body = {**deploy_request(self.command), 'command_id': self.command['command_id']}
        if self.action in ('restart_search', 'start_search'):
            body = {**self.command['body'], 'command_id': self.command['command_id'],
                    'expected_generation': self.command['expected_generation']}
        if self.action == 'stop_search':
            body = {k: self.command[k] for k in ('command_id', 'expected_generation')}
        self._request('POST', PATHS[self.command['action']], body, self._result)

    def _result(self, status, value, ok, lookup=False):
        self.busy = self.checking = False
        if self.command['action'] == 'deploy':
            if not self._deploy_result_bound(status, value, ok, lookup):
                self._finish_state()
                return
        if self.command.get('stop_receipt_version') == 1:
            self.state = self.stopping.response(status, value, ok, self.command, lookup)
            self._finish_state()
            return
        if self.command.get('receipt_version') == 1:
            self.state = self.searching.response(status, value, ok, self.command, lookup)
            self._finish_state()
            return
        handler = self.deployment.interpret if self.command['action'] == 'deploy' else self.restoration.interpret if self.command['action'] == 'restore_layer' else interpret
        self.state = handler(status, value, ok, self.command, lookup)
        self._finish_state()
        if self.action == 'deploy':
            self._read_job()

    def _deploy_result_bound(self, status, value, ok, lookup):
        command = self.command
        unknown = {'outcome': 'unknown', 'unresolved': True, 'retryable': False,
                   'message': _locale.text('native.p2.analysis.chain_control.fd21461afc', fallback='The deployment server and command record could not be matched. Do not resend the same request; check the connection and job status.')}
        if command.get('receipt_contract') != 124:
            self.state = {**unknown, 'message': _locale.text('native.p2.analysis.chain_control.4fd3c70550', fallback="The old app's deployment record has no server-verification information. It will not be treated as completed or resent. Check the connection and current configuration.")}
            self.poll.stop()
            return False
        # An explicit SID refusal is authoritative before any deployment side effect.
        # Its direct response deliberately identifies the new (rejected) server.
        if (isinstance(value, dict) and value.get('command_id') == command['command_id']
                and value.get('reason') == 'server_instance_mismatch' and value.get('state') == 'rejected'
                and value.get('saved') is False and value.get('retryable') is False
                and ((not lookup and status == 409) or (lookup and ok and status == 200
                    and value.get('kind') == 'deploy'
                    and value.get('request') == deploy_request(command)))):
            self.state = {'outcome': 'rejected', 'unresolved': False, 'retryable': False, 'recheck': True,
                          'reason': 'server_instance_mismatch',
                          'message': _locale.text('native.command.deploy_server_changed', fallback='Deployment was rejected because the server changed. Check the connection and analysis setup before making a new request.')}
            return False
        if not lookup:
            # A direct acceptance has no request fingerprint; only receipt lookup can finish.
            if (isinstance(value, dict) and value.get('command_id') == command['command_id']
                    and value.get('kind') == 'deploy' and status in (200, 202)
                    and value.get('state') == 'in_progress' and value.get('saved') is False):
                return True
            if isinstance(value, dict) and value.get('state') == 'rejected' and value.get('saved') is False:
                # Legacy/plain rejection may precede a tracked command, without changing the device.
                return True
        sid = command['expected_server_instance_id']
        signature = value.get('fingerprint') if isinstance(value, dict) else None
        if (not ok or status != 200 or not isinstance(value, dict)
                or value.get('command_id') != command['command_id'] or value.get('kind') != 'deploy'
                or value.get('known') is not True or value.get('server_instance_id') != sid
                or value.get('request') != deploy_request(command)
                or not isinstance(signature, str) or not re.fullmatch(r'[a-f0-9]{12}', signature)
                or (command.get('server_fingerprint') is not None and command['server_fingerprint'] != signature)):
            self.state = unknown
            return False
        if command.get('server_fingerprint') is None:
            command['server_fingerprint'] = signature
            try:
                temporary = self.journal_path.with_suffix('.tmp')
                temporary.write_text(json.dumps({'origin': getattr(self.read_client, 'identity', self.read_client.origin),
                                                 'command': command}, allow_nan=False), encoding='utf-8')
                os.replace(temporary, self.journal_path)
            except (OSError, ValueError, TypeError):
                self.journal_error = True
                self.state = {**unknown, 'message': _locale.text('native.p2.analysis.chain_control.b63719dba1', fallback='The deployment command record could not be saved. Do not resend; check the app data directory and current configuration.')}
                return False
        return True

    def _finish_state(self):
        self.unresolved = self.state['unresolved']
        if not self.unresolved and self.cancel_requested:
            self.cancel_message = self.state.get('message', '')
        if not self.unresolved:
            self.poll.stop()
            try:
                self.journal_path.unlink(missing_ok=True)
            except OSError:
                pass  # A leftover receipt is only queried on reopening.
        self.read_client.refresh()
        self._emit()

    def _read_execution(self, ready, failed, stop=False):
        """Bracket config/device reads with state reads to reject mixed preflight snapshots."""
        values = []
        paths = ['/api/state', '/api/device', '/api/state'] if stop else ['/api/state', '/api/device', '/api/device/config', '/api/state']
        def next_read():
            if not paths:
                try:
                    if self.searching.canonical(self.searching.state_key(values[0])) != self.searching.canonical(self.searching.state_key(values[-1])):
                        raise ValueError(_locale.text('native.p2.analysis.chain_control.65e4bffc13', fallback='Search conditions or execution status changed during the query. Fetch them again.'))
                    ready(values[-1], values[1], None if stop else values[2])
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    failed(str(error))
                return
            path = paths.pop(0)
            def received(status, value, ok):
                if not ok or status != 200 or not isinstance(value, dict):
                    failed(_locale.text('native.p2.analysis.chain_control.bcd661bc73', fallback='Execution status and device configuration could not be retrieved. Fetch them again.'))
                    return
                values.append(value)
                next_read()
            self._request('GET', path, None, received)
        next_read()

    def _observe_restart(self):
        def failed(message):
            self.checking = False
            self.state = {**self.state, 'observation': None, 'message': message}
            self._emit()
        def received(state, device, config):
            self.checking = False
            self.state = self.restarting.observe(self.command, state, device, config)
            self._finish_state()
        self._read_execution(received, failed)

    def _read_job(self):
        if self.closed or self.job_checking or not self.command:
            return
        self.job_checking = True
        command_id = self.command['command_id']
        def received(status, value, ok):
            self.job_checking = False
            if self.closed or (self.command or {}).get('command_id') != command_id:
                return
            if (ok and status == 200 and isinstance(value, dict) and isinstance(value.get('job'), dict)
                    and value['job'].get('command_id') == command_id and isinstance(value.get('lines'), list)):
                self.progress = [{'t': str(v.get('t') or '')[:40], 'msg': v['msg'][:1500]} for v in value['lines'][-40:]
                                 if isinstance(v, dict) and isinstance(v.get('msg'), str)]
                self.job = value['job']
                self.cancel_requested = self.cancel_requested or bool(self.job.get('cancel_requested'))
                self._emit()
        self._request('GET', '/api/device/job', None, received)

    def can_cancel_deployment(self):
        return bool(self.allow_deploy and self.action == 'deploy' and self.command and self.unresolved
                    and self.command.get('receipt_contract') == 124
                    and not self.cancel_busy and not self.cancel_requested and not self.closed)

    @Slot(str)
    def archiveLegacyDeployment(self, raw):
        """Explicitly release an unprovable old receipt without claiming a result."""
        if (self.closed or self.busy or self.checking or self.cancel_busy or self.journal_error
                or self.workflow_owner is not None or not self.command or self.action != 'deploy'
                or self.command.get('receipt_contract') == 124 or not self.unresolved or not self.read_client.running):
            return
        try:
            if len(raw) > 200:
                return
            acknowledgement = json.loads(raw)
            if (not isinstance(acknowledgement, dict) or set(acknowledgement) != {'acknowledge_unknown'}
                    or acknowledgement['acknowledge_unknown'] is not True):
                return
        except (ValueError, TypeError):
            return
        self.busy = True
        self.state = {'outcome': 'checking', 'unresolved': True,
                      'message': _locale.text('native.p2.analysis.chain_control.ce9d3b8eab', fallback="Checking the current server's job status before archiving the previous record.")}
        self._emit()
        command = self.command
        def failed(error):
            self.busy = False
            self.state = {'outcome': 'unknown', 'unresolved': True,
                          'message': str(error)[:600]}
            self._emit()
        def identified(sid):
            def checked(status, packet, ok):
                job = packet.get('job') if isinstance(packet, dict) else None
                if not ok or status != 200 or not isinstance(job, dict) or job.get('running') is not False:
                    failed(_locale.text('native.p2.analysis.chain_control.c190f369fc', fallback='The current server job could not be confirmed as finished. Waiting for status confirmation without archiving the record.'))
                    return
                def archive_record(current_sid):
                    if self.command is not command or not self.unresolved:
                        failed(_locale.text('native.p2.analysis.chain_control.4bfe2181db', fallback='The active record changed, so it was not archived.'))
                        return
                    try:
                        archive = self.journal_path.with_name(self.journal_path.stem + '.unresolved.' + uuid.uuid4().hex + '.json')
                        os.chmod(self.journal_path, 0o600)
                        os.replace(self.journal_path, archive)
                    except OSError:
                        failed(_locale.text('native.p2.analysis.chain_control.153a95c288', fallback='The previous deployment record could not be archived. Check the app data directory.'))
                        return
                    self.poll.stop()
                    self.command = self.review = None
                    self.busy = self.unresolved = False
                    self.state = {'outcome': 'untracked', 'unresolved': False,
                                  'message': _locale.text('native.p2.analysis.chain_control.f938d1be4d', fallback='The unverifiable previous deployment record was archived separately. This does not mean deployment finished or was cancelled. Check the current server configuration and execution status.')}
                    self.read_client.refresh()
                    self._emit()
                self._read_deploy_server(archive_record, sid, failed)
            self._request('GET', '/api/device/job', None, checked)
        self._read_deploy_server(identified, failed=failed)

    @Slot()
    def cancelDeployment(self):
        if not self.can_cancel_deployment(): return
        cid = self.command['command_id']
        self.cancel_busy = True
        self.cancel_message = _locale.text('native.p2.analysis.chain_control.1cb234b486', fallback='Checking the deployment to cancel and its current stage.')
        self._emit()
        def finish(message):
            self.cancel_busy = False; self.cancel_message = message; self._emit(); self.refresh()
        def checked(status, value, ok):
            if not self.command or self.command['command_id'] != cid:
                finish(_locale.text('native.p2.analysis.chain_control.1701416e1e', fallback='The job changed, so no cancellation was sent.')); return
            job = value.get('job', {}) if isinstance(value, dict) else {}
            if not ok or status != 200 or job.get('command_id') != cid or job.get('running') is not True or job.get('kind') != 'deploy':
                finish(_locale.text('native.p2.analysis.chain_control.3d238e3572', fallback='Deployment could not be confirmed as active. Checking its outcome.')); return
            self.job = job
            if job.get('stage') == 'commit':
                finish(_locale.text('native.p2.analysis.chain_control.0a6abf06f0', fallback='The configuration is being recorded and cannot be cancelled. Waiting for completion.')); return
            def received(status, value, ok):
                if ok and status == 200 and isinstance(value, dict) and value.get('command_id') == cid and value.get('state') == 'cancel_requested':
                    self.cancel_requested = True
                    finish(_locale.text('native.p2.analysis.chain_control.bc4451c843', fallback='The cancellation request was accepted. Checking the cancellation result after the current stage finishes.'))
                else:
                    finish(str(value.get('error') or _locale.text('native.p2.analysis.chain_control.ae40bb5b78', fallback='Acceptance of the cancellation request is unconfirmed. Continuing to check the deployment outcome.')) if isinstance(value, dict) else _locale.text('native.p2.analysis.chain_control.ae40bb5b78', fallback='Acceptance of the cancellation request is unconfirmed. Continuing to check the deployment outcome.'))
            self._request('POST', '/api/device/job/cancel', {'command_id': cid}, received)
        self._read_deploy_server(lambda sid: self._request('GET', '/api/device/job', None, checked),
                                 self.command['expected_server_instance_id'],
                                 lambda error: finish(_locale.text('native.p2.analysis.chain_control.851aea3e96', fallback='The deployment server changed, so no cancellation was sent. Check the connection and job status.')))

    @Slot()
    def refresh(self):
        self._emit()
        if self.closed or self.busy or self.checking or self.journal_error or not self.unresolved:
            return
        self.checking = True
        self.poll.start()
        if self.action == 'restart_search' and self.command.get('receipt_version') != 1:
            self._observe_restart()
            return
        def lookup():
            self._request('GET', '/api/device/command/' + self.command['command_id'], None,
                          lambda status, value, ok: self._result(status, value, ok, True))
        if self.action == 'deploy':
            if self.command.get('receipt_contract') != 124:
                self._result(None, None, False, True)
                return
            def unavailable(error):
                self.checking = False
                self.state = {'outcome': 'unknown', 'unresolved': True, 'retryable': False, 'recheck': True,
                              'message': _locale.text('native.p2.analysis.chain_control.c684b0ee26', fallback='The previous deployment server could not be verified. Records on a new server will not complete it, and the request will not be resent. Check the connection and current configuration.')}
                self._emit()
            self._read_deploy_server(lambda sid: lookup(), self.command['expected_server_instance_id'], unavailable)
        else:
            lookup()

    def close(self):
        self.closed = True
        self.poll.stop()
        for reply in list(self.pending):
            reply.abort()
