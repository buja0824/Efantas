"""Isolated actual ops API fixture, with optional fenced no-edge sample commands.

No existing server is contacted. A new loopback port and temporary data root are used.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'sample_server.json').read_text(encoding='utf-8'))


import argparse
import asyncio
import copy
import json
import os
from pathlib import Path
import platform
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
import types

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = 'efantas-desktop-sample-control-v1'
# Python 3.12 resolves this metadata with uname before the fixture installs its
# subprocess fence. Reading cached host facts must not look like a device command.
platform.processor()


class SampleServer:
    def __init__(self, data_dir: Path, port=0, controls=False, restore_controls=False, feedback=False, backend_root=None):
        data_dir = data_dir.resolve()
        if not data_dir.is_relative_to(Path(tempfile.gettempdir()).resolve()):
            raise ValueError(_KO['text_001'])
        data_dir.mkdir(parents=True, exist_ok=True)
        if any(data_dir.iterdir()):
            raise ValueError(_KO['text_002'])
        os.environ['EFANTAS_HOME'] = str(data_dir)
        os.environ.setdefault('EFANTAS_LANG', 'ko')   # the app tests read a Korean server's texts (the server's language follows the system otherwise, 2026-12-05)
        # External backends must be disposable snapshots, never another worktree.
        self.backend_root = Path(backend_root or ROOT).resolve()
        if self.backend_root != ROOT:
            if not self.backend_root.is_relative_to(Path(tempfile.gettempdir()).resolve()):
                raise ValueError(_KO['text_003'])
            # Install before imports: Python backend writes, including accidental
            # default registry paths, must stay inside this test's output root.
            write_root = data_dir.parent
            def fenced_writes(event, args):
                paths = []
                if event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                    paths = [args[0]]
                elif event in ('os.rename', 'os.link', 'os.symlink'):
                    paths = list(args[:2])
                elif event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.chown', 'os.utime'):
                    paths = [args[0]]
                for path in paths:
                    if isinstance(path, (str, bytes, os.PathLike)) and not Path(os.fsdecode(path)).resolve().is_relative_to(write_root):
                        raise RuntimeError(_KO['text_004'] + str(path))
            sys.addaudithook(fenced_writes)
        sys.path.insert(0, str(self.backend_root / 'deploy/ops_web'))
        self.blocked = []
        def no_model(*args, **kwargs):
            self.blocked.append('model')
            raise RuntimeError(_KO['text_005'])
        # GET handlers do not need torch/transformers. Fail if the embedding boundary is used.
        embeddings = types.ModuleType('make_query')
        embeddings.build = no_model
        sys.modules['make_query'] = embeddings
        import server
        if Path(server.__file__).resolve() != self.backend_root / 'deploy/ops_web/server.py':
            raise ValueError(_KO['text_006'])
        self.ops = server
        self.requests = []
        self.bad_response = False
        self.monitor_responses = {}
        self.operation_responses = {}  # Optional endpoint failures, local tests only.
        self.model_responses = {}
        self.promotion_responses = {}
        self.config_responses = {}
        self.task_responses = {}
        self.health_responses = {}
        self.domain_responses = {}
        self.models_seeded = False
        self.layer_responses = {}
        if controls and restore_controls:
            raise ValueError(_KO['text_007'])
        if feedback and (controls or restore_controls):
            raise ValueError(_KO['text_008'])
        self.feedback = feedback
        self.feedback_override = None
        self.feedback_drop = False
        self.feedback_before = None
        self.restore_controls = restore_controls
        self.controls = controls
        self.token = secrets.token_hex(32)
        self.revision = 0
        self.commands = {}
        self.command_lock = None
        self.response_delay = 0  # Test-only loss of the acknowledgement, after processing.

        def audit(event, args):
            denied = event in ('subprocess.Popen', 'os.system', 'os.exec', 'os.posix_spawn')
            if event == 'socket.connect':
                address = args[1]
                denied = isinstance(address, tuple) and address[0] not in ('127.0.0.1', '::1', 'localhost')
            if denied:
                self.blocked.append(event)
                raise RuntimeError(_KO['text_009'] + event)
        sys.addaudithook(audit)
        server.build_config(['--no-edge', '--source', 'fixture=0', '--pc-ip', '127.0.0.1', '--edge-sync-s', '0', '--port', str(port or 8792)])

        server.cq.compile_request = server.build_embeddings = server.select_backend = no_model
        self.data_dir = data_dir
        (data_dir / 'ops').mkdir()
        (data_dir / 'logs').mkdir()
        self.port = port
        self.seed()
        if feedback:
            assert server.FEEDBACK_DIR.is_relative_to(data_dir)
            server.STATE['events'][0]['origin'] = {'session': 'fixture-session', 'tracks': [7], 'processed_seq': 20, 'pts': 2.0}
            server.STATE['events'][1]['origin'] = {'session': None, 'tracks': [4]}
        if controls:
            server.STATE['search'] = None
        if restore_controls:
            from restore_fixture import seed_restore
            seed_restore(self)
        self.thread = None
        self.server = None

    def seed(self):
        now = time.time()
        ops = self.ops
        with ops._lock:
            ops.STATE['search'] = {'query_id': 'fixture-search', 'request': _KO['text_010'], 'status': 'running',
                                   'message': _KO['text_011'], 'channels': [{'id': 'fixture', 'source': '0'}],
                                   'deployed_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now - 60))}
            ops.STATE['events'] = [
                {'id': 9002, 'camera': 'fixture', 'query_id': 'fixture-search', 'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                 'attributes': {_KO['text_012']: {'label': _KO['text_013'], 'prob': .87}}, 'score': .87,
                 'thumb_url': '/api/events/9002/thumb.jpg', 'report_status': 'done', 'report': _KO['text_014'], 'sample': True},
                {'id': 9001, 'camera': 'history', 'query_id': 'previous-query', 'ts': now - 300,
                 'report_status': 'stale', 'sample': True},
            ]
            ops.MON['cams'] = {'fixture': {'frame': None, 'frame_ts': now - 2, '_frame_mono': time.monotonic() - 2, 'pipeline': {'fps': 5}}, 'silent': {'frame': None, 'frame_ts': 0, 'pipeline': None}}

    def seed_operations(self):
        """Fixed synthetic metadata; no candidate file, embedding, or original video is read."""
        with self.ops._lock:
            search = self.ops.STATE['search']
            if not search:
                raise ValueError(_KO['text_015'])
            spec = copy.deepcopy(self.ops.SAMPLE_SPEC)
            spec.update({'query_id': search['query_id'], 'target_type': 'compound',
                         'report_policy': {'priority': ['state_margin', 'size', 'object_class_order'], 'object_class_order': ['bus', 'truck']},
                         'aux_groups': {'riding': {'candidate_id': 'sample-riding-candidate', 'variant': 'sample-context',
                            'tau': 0.5, 'delta': 0, 'valid_s': 5, 'combine_policy': 'geo_priority', 'prompt_set': 'sample-prompts',
                            'approved_by': _KO['text_016'], 'attached_at': '2026-09-09 00:00:00'}}})
            search['spec_full'] = spec
            # configured only means a path is present, independently of attached metadata.
            self.ops.CFG.aux_candidate = str(self.data_dir / 'sample-candidate-not-loaded.json')
            self.ops.CFG.riding_aux = 'auto'
            # Synthetic last-start record, independent of the missing candidate file.
            self.ops.RUNNER.update({'gen': 1, 'aux_mode': 'auto', 'query_id': search['query_id'],
                                    'started_at': '2026-09-09 00:01:00', 'channels': ['fixture']})

    def seed_models(self):
        """Use temporary registry files with the actual device GET handler."""
        from model_fixture import seed_models
        seed_models(self)
        self.models_seeded = True

    def seed_tasks(self):
        from task_fixture import seed_tasks
        seed_tasks(self)

    def seed_domains(self):
        """Copy registered definitions into the fixture's disposable data directory."""
        definitions = self.data_dir / 'domains'
        definitions.mkdir()
        for path in self.ops.domain_defs.DOMAIN_DIR.glob('*.json'):
            (definitions / path.name).write_bytes(path.read_bytes())
        self.ops.domain_defs.DOMAIN_DIR = definitions
        with self.ops._lock:
            if self.ops.STATE['search']:
                self.ops.STATE['search'].setdefault('spec_full', {}).update({
                    'query_id': self.ops.STATE['search']['query_id'], 'domain': 'urban_street', 'domain_version': '1'})

    def seed_configuration(self):
        from configuration_fixture import seed_configuration
        seed_configuration(self)

    def seed_capability(self):
        from capability_fixture import seed_capability
        seed_capability(self)

    def seed_aux_groups(self):
        self.seed_operations()
        with self.ops._lock:
            spec = self.ops.STATE['search']['spec_full']
            spec['aux_groups']['load_present'] = {'subject': 'forklift', 'labels': ['loaded', 'empty'],
                'candidate_id': 'sample-load-candidate', 'enabled': True, 'tau': 0.5, 'delta': 0}

    async def app(self, scope, receive, send):
        if scope['type'] == 'http':
            path, method = scope['path'], scope['method']
            self.requests.append((method, path))
            if getattr(self, 'sllm_enabled', False) and (path.startswith('/api/sllm/') or (method=='GET' and path.startswith('/api/device/command/'))):
                if getattr(self, 'sllm_drop', '') == path and method in ('POST','PUT'):
                    self.sllm_drop = ''
                    async def discard(packet): pass
                    await self.ops.app(scope, receive, discard)
                    await send({'type':'http.response.start','status':502,'headers':[(b'content-type',b'application/json')]})
                    await send({'type':'http.response.body','body':b'{"error":"fixture lost acknowledgement"}'})
                else:
                    await self.ops.app(scope, receive, send)
                return
            # Specialist UI tests only: real pages and no-edge handlers, fresh
            # datasets. Other fixture modes retain their original read gate.
            if getattr(self, 'legacy_tools_enabled', False):
                legacy_get = (path in ('/', '/offline', '/logs', '/review', '/device', '/search', '/monitor',
                                      '/api/offline', '/api/logs', '/api/review/sessions', '/api/monitor/stream.mjpg')
                              or path.startswith('/api/review/')
                              or path.startswith('/static/'))
                legacy_post = path in ('/api/offline', '/api/chat', '/api/chat/stream', '/api/review/label', '/api/review/pair')
                if (method == 'GET' and legacy_get) or (method == 'POST' and legacy_post):
                    await self.ops.app(scope, receive, send)
                    return
            if ((getattr(self, 'registration_enabled', False) and method == 'POST' and path == '/api/models/registration/prepare')
                    or (getattr(self, 'registration_writes', False) and
                        ((method == 'POST' and path == '/api/models/registration') or
                         (method == 'GET' and path.startswith('/api/device/command/'))))):
                from registration_fixture import registration_app
                await registration_app(self, scope, receive, send)
                return
            if getattr(self, 'stop_enabled', False) and ((method == 'POST' and path == '/api/search/stop') or (method == 'GET' and any(path == '/api/device/command/' + b['command_id'] for b in self.stop_posts))):
                from stop_fixture import stop_app
                await stop_app(self, scope, receive, send)
                return
            if getattr(self, 'restart_enabled', False) and ((method == 'POST' and path == '/api/search') or (method == 'GET' and path.startswith('/api/device/command/'))):
                from restart_fixture import restart_app
                await restart_app(self, scope, receive, send)
                return
            if getattr(self, 'server_restore_enabled', False) and ((method == 'POST' and path == '/api/device/restore_layer') or path.startswith('/api/device/command/')):
                from restore_fixture import restore_app
                await restore_app(self, scope, receive, send, sample_session=False)
                return
            if getattr(self, 'deploy_enabled', False) and ((method == 'POST' and path == '/api/device/deploy') or path.startswith('/api/device/command/') or path == '/api/device/job'):
                from deploy_fixture import deploy_app
                await deploy_app(self, scope, receive, send)
                return
            if getattr(self, 'chain_enabled', False) and ((method == 'POST' and path in ('/api/device/layer', '/api/device/remove_layer')) or path.startswith('/api/device/command/')):
                from chain_fixture import chain_app
                await chain_app(self, scope, receive, send)
                return
            if getattr(self, 'approval_enabled', False) and (path.startswith('/api/promotion/') or path.startswith('/api/device/command/')):
                from approval_fixture import approval_app
                await approval_app(self, scope, receive, send)
                return
            if self.restore_controls and (path == '/api/desktop-sample/session' or method == 'POST' or path.startswith('/api/device/command/')):
                from restore_fixture import restore_app
                await restore_app(self, scope, receive, send)
                return
            if self.controls and (path == '/api/desktop-sample/session' or method == 'POST'):
                await self.control_app(scope, receive, send)
                return
            if self.feedback and method == 'POST' and re.fullmatch(r'/api/events/\d{1,20}/feedback', path):
                if self.feedback_before:
                    self.feedback_before()
                if self.feedback_override:
                    status, value = self.feedback_override
                    await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', b'application/json')]})
                    await send({'type': 'http.response.body', 'body': json.dumps(value).encode()})
                elif self.feedback_drop:
                    async def discard(_packet):
                        pass
                    await self.ops.app(scope, receive, discard)
                    await send({'type': 'http.response.start', 'status': 502, 'headers': [(b'content-type', b'application/json')]})
                    await send({'type': 'http.response.body', 'body': b'{"error":"synthetic lost reply"}'})
                else:
                    await self.ops.app(scope, receive, send)
                return
            if method == 'POST' and path == '/api/search/preview' and getattr(self, 'preview_enabled', False):
                await self.ops.app(scope, receive, send)
                return
            if ((getattr(self, 'preview_enabled', False) and path in ('/api/chain/capabilities', '/api/chain/validate', '/api/device/job/cancel'))
                    or (getattr(self, 'inputs_enabled', False) and (path.startswith('/api/inputs/') or path in ('/api/device/inputs', '/api/connection/descriptor')))):
                await self.ops.app(scope, receive, send)
                return
            operation = path in ('/api/search/aux', '/api/search/policy')
            layer = path in ('/api/runs', '/api/models/io', '/api/llm/capabilities', '/api/llm/status') or bool(re.fullmatch(r'/api/runs/[A-Za-z0-9_-]{1,128}', path))
            layer = layer or (path == '/api/discovery/devices' and path in self.layer_responses)
            insights = path in ('/api/search/calibration','/api/search/summaries','/api/search/summary','/api/llm/routing','/api/llm/usage')
            layer = layer or (insights and method == 'GET')
            if getattr(self,'insights_enabled',False) and method == 'POST' and path in ('/api/search/calibration','/api/search/summary'):
                # Real endpoints in no-edge sample mode cannot run calibration or call LLMs.
                await self.ops.app(scope, receive, send)
                return
            if method == 'GET' and layer:
                if path in self.layer_responses:
                    status, value, delay = self.layer_responses[path]
                    if delay:
                        await asyncio.sleep(delay)
                    await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', b'application/json')]})
                    await send({'type': 'http.response.body', 'body': json.dumps(value).encode()})
                    return
                await self.ops.app(scope, receive, send)
                return
            promotion = path.startswith('/api/promotion/')
            overrides = self.monitor_responses if path.startswith('/api/monitor') else self.promotion_responses if promotion else self.health_responses if path == '/api/health' else self.config_responses if path == '/api/device/config' else self.domain_responses if path == '/api/domains' else self.task_responses if path == '/api/tasks' else self.model_responses if path == '/api/device' else self.operation_responses
            if method == 'GET' and (promotion or operation or path in ('/api/device', '/api/device/config', '/api/tasks', '/api/domains', '/api/health', '/api/monitor', '/api/monitor/frame.jpg')) and path in overrides:
                status, value, delay = overrides[path]
                if delay:
                    await asyncio.sleep(delay)
                await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', b'application/json')]})
                await send({'type': 'http.response.body', 'body': json.dumps(value).encode()})
                return
            allowed = operation or ((promotion or path in ('/api/device', '/api/device/config', '/api/health')) and self.models_seeded) or path in ('/api/home', '/api/state', '/api/runtime', '/api/stream', '/api/tasks', '/api/domains', '/api/monitor', '/api/monitor/frame.jpg') or (self.feedback and path == '/api/events/feedback') or re.fullmatch(r'/api/events/\d+/thumb\.jpg', path)
            if method != 'GET' or not allowed or (self.bad_response and path == '/api/home'):
                status = 503 if self.bad_response and path == '/api/home' else 405
                await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', b'application/json')]})
                await send({'type': 'http.response.body', 'body': b'{"error":"fixture read-only gate"}'})
                return
        await self.ops.app(scope, receive, send)

    async def control_app(self, scope, receive, send):
        """Fixture-only fence. Production server does not implement this contract."""
        def record(command_id, outcome):
            self.commands[command_id] = {'outcome': outcome}
            # Unresolved commands outside this window stay locked in the app.
            while len(self.commands) > 128:
                self.commands.pop(next(iter(self.commands)))
        async def respond(status, value):
            await send({'type': 'http.response.start', 'status': status, 'headers': [(b'content-type', b'application/json'), (b'cache-control', b'no-store')]})
            await send({'type': 'http.response.body', 'body': json.dumps({'protocol': PROTOCOL, **value}, ensure_ascii=False).encode()})
        headers = dict(scope['headers'])
        if not secrets.compare_digest(headers.get(b'x-efantas-sample-token', b''), self.token.encode()):
            await respond(403, {'ok': False, 'error': _KO['text_017']})
            return
        path, method = scope['path'], scope['method']
        if method == 'GET' and path == '/api/desktop-sample/session':
            with self.ops._lock:
                search = self.ops.STATE['search'] or {}
                value = {'sample': True, 'revision': self.revision, 'status': search.get('status', 'idle'),
                         'query_id': search.get('query_id'), 'request': search.get('request', ''),
                         'job_busy': bool(self.ops.JOB['running']), 'commands': dict(self.commands),
                         'cameras': [{'id': 'fixture', 'name': _KO['text_018']}]}
            await respond(200, value)
            return
        if method != 'POST' or path not in ('/api/search', '/api/search/stop'):
            await respond(405, {'ok': False})
            return
        data = bytearray()
        while True:
            packet = await receive()
            if packet['type'] == 'http.disconnect':
                return
            data.extend(packet.get('body', b''))
            if len(data) > 16384:
                await respond(413, {'ok': False})
                return
            if not packet.get('more_body'):
                break
        try:
            body = json.loads(data)
            command_id = body['command_id']
            if not isinstance(command_id, str) or not re.fullmatch(r'[0-9a-f]{32}', command_id):
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            await respond(400, {'ok': False})
            return
        if self.command_lock is None:
            self.command_lock = asyncio.Lock()
        async with self.command_lock:
            search = self.ops.STATE['search'] or {}
            status = search.get('status', 'idle')
            error = None
            start = path == '/api/search'
            if command_id in self.commands:
                await respond(409, {'ok': False, 'command_id': command_id, 'error': _KO['text_019']})
                return
            if type(body.get('expected_revision')) is not int or body['expected_revision'] != self.revision:
                error = _KO['text_020']
            elif self.ops.JOB['running']:
                error = _KO['text_021']
            elif start and status not in ('idle', 'stopped', 'ended', 'error'):
                error = _KO['text_022']
            elif not start and status != 'running':
                error = _KO['text_023']
            if error:
                record(command_id, 'rejected')
                await respond(409, {'ok': False, 'command_id': command_id, 'error': error})
                return
            if start and (body.get('camera') != 'fixture' or not isinstance(body.get('request'), str) or not 1 <= len(body['request'].strip()) <= 1000):
                record(command_id, 'rejected')
                await respond(400, {'ok': False, 'command_id': command_id, 'error': _KO['text_024']})
                return
            # Only this fixture resolves the ID to a source. Never accept a path from the UI.
            payload_data = {'request': body['request'].strip(), 'source': 'fixture=0'} if start else {}
            if start:
                for key in ('domain', 'domain_version'):
                    if key in body:
                        payload_data[key] = body[key]
            payload = json.dumps(payload_data).encode()
            async def replay():
                return {'type': 'http.request', 'body': payload, 'more_body': False}
            captured = []
            async def capture(packet):
                captured.append(packet)
            await self.ops.app(scope, replay, capture)
            code = next(packet['status'] for packet in captured if packet['type'] == 'http.response.start')
            actual = json.loads(b''.join(packet.get('body', b'') for packet in captured))
            accepted = code == 200 and actual.get('ok') is True
            if accepted:
                self.revision += 1
            record(command_id, 'accepted' if accepted else 'rejected')
        if self.response_delay:
            await asyncio.sleep(self.response_delay)
        await respond(code, {**actual, 'command_id': command_id})

    def start(self):
        import uvicorn
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', self.port))
        self.port = listener.getsockname()[1]
        listener.listen(128)
        self.server = uvicorn.Server(uvicorn.Config(self.app, interface='asgi3', lifespan='on', log_level='error', timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, kwargs={'sockets': [listener]}, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                if self.controls or self.restore_controls:
                    self.descriptor = self.data_dir / 'desktop-session.json'
                    descriptor = {'protocol': PROTOCOL, 'origin': f'http://127.0.0.1:{self.port}', 'token': self.token}
                    # The capability belongs to this disposable fixture, not an existing ops server.
                    fd = os.open(self.descriptor, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                        json.dump(descriptor, stream)
                return
            if not self.thread.is_alive():
                raise RuntimeError(_KO['text_025'])
            time.sleep(.02)
        raise TimeoutError(_KO['text_026'])

    def stop(self):
        if self.server:
            self.server.should_exit = True
            self.thread.join(3)
            if self.thread.is_alive():
                raise TimeoutError(_KO['text_027'])

    def changed(self, kind='event'):
        self.ops._broadcast(kind, {})


def main():
    parser = argparse.ArgumentParser(description=_KO['text_028'])
    parser.add_argument('--port', type=int, default=8792)
    parser.add_argument('--feedback', action='store_true', help=_KO['text_029'])
    parser.add_argument('--restore-controls', action='store_true', help=_KO['text_030'])
    parser.add_argument('--controls', action='store_true', help=_KO['text_031'])
    parser.add_argument('--operations', action='store_true', help=_KO['text_032'])
    parser.add_argument('--models', action='store_true', help=_KO['text_033'])
    parser.add_argument('--promotion', action='store_true', help=_KO['text_034'])
    parser.add_argument('--tasks', action='store_true', help=_KO['text_035'])
    parser.add_argument('--domains', action='store_true', help=_KO['text_036'])
    parser.add_argument('--aux-groups', action='store_true', help=_KO['text_037'])
    parser.add_argument('--configuration', action='store_true', help=_KO['text_038'])
    parser.add_argument('--capability', action='store_true', help=_KO['text_039'])
    args = parser.parse_args()
    if args.promotion and (args.controls or args.restore_controls or args.configuration or args.capability):
        parser.error(_KO['text_040'])
    if args.controls and (args.operations or args.models or args.tasks or args.aux_groups or args.capability or args.configuration):
        parser.error(_KO['text_041'])
    if args.capability and (args.operations or args.aux_groups):
        parser.error(_KO['text_042'])
    if args.configuration and (args.capability or args.operations or args.aux_groups):
        parser.error(_KO['text_043'])
    if args.feedback and (args.controls or args.restore_controls):
        parser.error(_KO['text_044'])
    if args.restore_controls and (args.controls or args.configuration or args.capability or args.operations or args.aux_groups or args.domains or args.tasks or args.models):
        parser.error(_KO['text_045'])
    fixture = SampleServer(Path(tempfile.mkdtemp(prefix='efantas-api-sample-')), args.port, controls=args.controls, restore_controls=args.restore_controls, feedback=args.feedback)
    if args.aux_groups:
        fixture.seed_aux_groups()
    elif args.operations:
        fixture.seed_operations()
    if args.models:
        fixture.seed_models()
    if args.promotion:
        from promotion_fixture import seed_promotion
        seed_promotion(fixture)
    if args.tasks:
        fixture.seed_tasks()
    if args.domains:
        fixture.seed_domains()
    if args.capability:
        fixture.seed_capability()
    if args.configuration:
        fixture.seed_configuration()
    fixture.start()
    print(json.dumps({'url': f'http://127.0.0.1:{fixture.port}', 'sample_root': str(fixture.data_dir),
                      **({'session_file': str(fixture.descriptor)} if args.controls or args.restore_controls else {})}, ensure_ascii=False), flush=True)
    try:
        fixture.thread.join()
    except KeyboardInterrupt:
        fixture.stop()


if __name__ == '__main__':
    main()
