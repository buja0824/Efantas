"""Desktop preflight and capacity estimates. Reads facts; never installs or runs models.

Host hardware and the server's execution target are deliberately independent.
Size-based ranges are planning allowances, not measured peak memory or guarantees.
"""
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import time
from urllib.parse import quote

from PySide6.QtCore import QObject, QProcess, QTimer, Signal, Slot

from importlib.util import module_from_spec, spec_from_file_location


def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _app_locale.text(key, values, fallback=fallback)

_spec = spec_from_file_location('efantas_compat_planner', Path(__file__).with_name('prompt_plan.py'))
_planner = module_from_spec(_spec)
_spec.loader.exec_module(_planner)
SLOTS, NAMES, resolve_models, model_id = _planner.SLOTS, _planner.NAMES, _planner.resolve_models, _planner.model_id
_locale_spec = spec_from_file_location('efantas_compat_locale', Path(__file__).with_name('app_locale.py'))
_app_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_app_locale)


def _source_copy(key, fallback):
    """Keep recorded compatibility facts independent of the current UI language."""
    return _app_locale.text(key, locale='ko', fallback=fallback)


def message_fields(field, key, args=None):
    """Identify only app-owned copy; raw server strings never receive message keys."""
    return {field + '_message_key': 'compatibility.' + key,
            field + '_message_args': args or {}}


def localized_field(value, field):
    key = value.get(field + '_message_key')
    if not isinstance(key, str) or not key.startswith('compatibility.'):
        return value.get(field, '')
    args = {k: (_app_locale.text('compatibility.unknown', fallback='Unknown') if v is None else v)
            for k, v in value.get(field + '_message_args', {}).items()}
    return _app_locale.text(key, args, fallback=value.get(field, ''))


def positive(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and 0 < value < 1e12



def local_facts(data_dir):
    result = {'os': platform.system(), 'release': platform.release(), 'arch': platform.machine(),
              'cpu': platform.processor() or platform.machine(), 'cores': os.cpu_count(),
              'libc': ' '.join(platform.libc_ver()), 'gpu_status': 'checking', 'gpus': [],
              'ram_mb': None, 'available_mb': None, 'disk_free_mb': None}
    try:
        fields = {line.split(':')[0]: int(line.split()[1]) // 1024 for line in Path('/proc/meminfo').read_text().splitlines() if ':' in line}
        result.update(ram_mb=fields.get('MemTotal'), available_mb=fields.get('MemAvailable'))
    except (OSError, ValueError):
        try: result['ram_mb'] = os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE') // 1048576
        except (ValueError, OSError, AttributeError): pass
    try: result['disk_free_mb'] = shutil.disk_usage(data_dir).free // 1048576
    except OSError: pass
    return result


def target_check(payload, device, host, *, same_pc=False):
    rt = payload.get('runtime') or {}
    supports = rt.get('supports') or {}
    rows = []
    def add(check_id, name, state, detail, name_key=None, detail_key=None, detail_args=None):
        # IDs are local to this calculation; stored check dictionaries stay unchanged.
        row = {'name': name, 'state': state, 'detail': detail}
        if name_key: row.update(message_fields('name', 'check.' + name_key))
        if detail_key: row.update(message_fields('detail', 'detail.' + detail_key, detail_args))
        rows.append((check_id, row))
    sample = rt.get('kind') == 'sample'
    facts = rt.get('facts') if isinstance(rt.get('facts'), dict) else None
    status = rt.get('status')
    add('connection', _source_copy('compatibility.check.connection', 'Analysis device connection'), 'pass' if status == 'online' else 'sample' if sample else 'unknown', str(rt.get('host') or rt.get('id') or _source_copy('p2.native.assistant.compatibility.choose_a_device_to_connect', 'Choose a device to connect')),
        'connection', None if rt.get('host') or rt.get('id') else 'selectDevice')
    add('os', _source_copy('compatibility.check.os', 'Operating system and architecture'), 'pass' if rt.get('os') == 'Linux' else 'unknown', ' / '.join(str(rt.get(k) or _source_copy('compatibility.unknown', 'Unknown')) for k in ('os', 'arch', 'kernel')),
        'os', 'os', {k: rt.get(k) or None for k in ('os', 'arch', 'kernel')})
    add('tensorrt', 'TensorRT', 'pass' if rt.get('tensorrt') else 'unknown', str(rt.get('tensorrt') or _source_copy('p2.native.assistant.compatibility.the_server_did_not_provide_its_tensorrt_version', 'The server did not provide its TensorRT version.')),
        None, None if rt.get('tensorrt') else 'trtUnknown')
    add('gpu', _source_copy('compatibility.check.gpu', 'GPU and driver'), 'pass' if same_pc and host.get('gpus') else 'unknown',
        ', '.join(g['name'] + ' / ' + g['driver'] for g in host.get('gpus', [])) if same_pc else str(rt.get('jetpack') or _source_copy('p2.native.assistant.compatibility.the_current_api_does_not_provide_the_remote', 'The current API does not provide the remote GPU driver version.')),
        'gpu', 'remoteDriverUnknown' if not same_pc and not rt.get('jetpack') else None)
    memory = (device.get('device') or {})
    probe = rt.get('probe') or {}
    probe_stale = False
    if probe.get('at') and payload.get('observed_at'):
        try:
            # Both timestamps use the server's clock; do not compare host zones.
            age = (datetime.fromisoformat(payload['observed_at']) - datetime.fromisoformat(probe['at'])).total_seconds()
            probe_stale = age < 0 or age > 610
        except (ValueError, TypeError): probe_stale = True
    # Pinned PC installer: TRT 10.12 + CUDA 12. NVIDIA 10.12 release notes require r535.
    # Jetson's JetPack driver has a different version scheme; never apply this to it.
    driver_old = same_pc and str(rt.get('tensorrt') or '').startswith('10.12.') and any(
        re.match(r'^\d+\.', g.get('driver', '')) and int(g['driver'].split('.')[0]) < 535 for g in host.get('gpus', []))
    add('ram', 'RAM', 'pass' if rt.get('ram_mb') else 'unknown', str(rt.get('ram_mb') or memory.get('ram_total_mb') or _source_copy('compatibility.unknown', 'Unknown')) + ' MiB',
        None, 'memory', {'value': rt.get('ram_mb') or memory.get('ram_total_mb') or None})
    add('models', _source_copy('compatibility.check.models', 'Model files and engines'), 'pass' if device.get('manifest_synced') is True else 'unknown', _source_copy('p2.native.assistant.compatibility.the_device_and_saved_configuration_match', 'The device and saved configuration match.') if device.get('manifest_synced') is True else _source_copy('p2.native.assistant.compatibility.checked_after_deployment_or_applying_the_configuration', 'Checked after deployment or applying the configuration.'),
        'models', 'manifestSynced' if device.get('manifest_synced') is True else 'manifestPending')
    add('sllm', _source_copy('compatibility.check.sllm', 'sLLM service'), 'pass' if status == 'online' and memory.get('sllm') is True else 'unknown', _source_copy('p2.native.assistant.compatibility.generates_alert_text_separately_from_cv_analysis_response', 'Generates alert text separately from CV analysis. Response: ') + str(memory.get('sllm') if status == 'online' else _source_copy('compatibility.unknown', 'Unknown')),
        'sllm', 'sllm', {'response': memory.get('sllm') if status == 'online' else None})
    state, reason = 'unknown', _source_copy('compatibility.reason.waiting', 'Waiting to check the analysis device. Viewing and editing remain available.')
    reason_key = 'waiting'
    if sample:
        state, reason = 'sample', _source_copy('compatibility.reason.sample', 'Sample practice. This does not verify inference on a real device.')
        reason_key = 'sample'
    elif same_pc and host.get('gpu_status') == 'checking':
        state, reason = 'unknown', _source_copy('p2.native.assistant.compatibility.checking_this_pc_s_gpu_and_driver', "Checking this PC's GPU and driver.")
        reason_key = 'gpuChecking'
    elif same_pc and host.get('gpu_status') == 'unavailable':
        state, reason = 'unsupported', _source_copy('p2.native.assistant.compatibility.no_available_nvidia_gpu_and_driver_were_found', 'No available NVIDIA GPU and driver were found on this PC. Connect to a remote analysis device.')
        reason_key = 'gpuUnavailable'
    elif driver_old:
        state, reason = 'unsupported', _source_copy('p2.native.assistant.compatibility.the_pc_bundle_s_tensorrt_10_12_and', "The PC bundle's TensorRT 10.12 and CUDA 12 require NVIDIA driver r535 or newer. Update the driver or use a remote device.")
        reason_key = 'driverOld'
    elif status == 'offline':
        state, reason = 'unavailable', _source_copy('p2.native.assistant.compatibility.the_analysis_device_is_not_responding_it_will', 'The analysis device is not responding. It will be checked again after reconnecting.')
        reason_key = 'offline'
    elif (status == 'online' and rt.get('os') == 'Linux' and rt.get('tensorrt')
          and not probe.get('error') and not probe_stale
          and type(memory.get('gpu_pct')) in (int, float)):
        state, reason = 'available', _source_copy('p2.native.assistant.compatibility.linux_tensorrt_and_a_recent_gpu_observation_were', 'Linux, TensorRT, and a recent GPU observation were verified on the analysis device. Model deployment checks and input setup are separate.')
        reason_key = 'observed'
    permissions = {action: state in ('available', 'sample') and supports.get(cap) is True for action, cap in
                   [('start_search', 'search'), ('restart_search', 'search'), ('deploy', 'deploy'), ('offline', 'offline'), ('collect', 'collect')]}
    if not sample and 'facts' in rt:
        if facts is None or probe_stale or probe.get('error'):
            state, reason = 'unknown', _source_copy('p2.native.assistant.compatibility.environment_check_results_are_missing_or_outdated_waiting', 'Environment check results are missing or outdated. Waiting for new results without assuming a CPU-only device.')
            reason_key = 'factsUnknown'
            add('environment', _source_copy('compatibility.check.environment', 'Environment check'), 'unknown', str(rt.get('facts_error') or probe.get('error') or _source_copy('compatibility.detail.factsUnknown', 'Check data unavailable')),
                'environment', None if rt.get('facts_error') or probe.get('error') else 'factsUnknown')
        else:
            cuda = facts.get('cuda') or {}; gpu = cuda.get('gpu') or {}; python = facts.get('python') or {}
            rows = [(check_id, row) for check_id, row in rows if check_id not in ('gpu', 'tensorrt', 'ram')]
            add('python', _source_copy('compatibility.check.python', 'Runner Python'), 'pass' if facts.get('runner_python_ok') is True else 'fail', str(python.get('executable') or '') + ' · ' + str(python.get('version') or ''), 'python')
            for name, result in (facts.get('imports') or {}).items():
                add(('import', name), name, 'pass' if result.get('ok') is True else 'unknown' if name == 'gi_gst' else 'fail', str(result.get('version') or result.get('error') or (_source_copy('compatibility.detail.available', 'Available') if result.get('ok') else _source_copy('compatibility.detail.noInformation', 'No information'))),
                    None, None if result.get('version') or result.get('error') else 'available' if result.get('ok') else 'noInformation')
            add('gpu', _source_copy('compatibility.check.gpu', 'GPU and driver'), 'pass' if gpu.get('name') else 'unknown', str(gpu.get('name') or _source_copy('compatibility.unknown', 'Unknown')) + _source_copy('p2.native.assistant.compatibility.driver', ' · Driver ') + str(cuda.get('driver_version') or _source_copy('compatibility.unknown', 'Unknown')) + ' · CUDA ' + str(cuda.get('runtime_version') or _source_copy('compatibility.unknown', 'Unknown')),
                'gpu', 'gpu', {'name': gpu.get('name') or None, 'driver': cuda.get('driver_version') or None, 'cuda': cuda.get('runtime_version') or None})
            add('gpu_memory', _source_copy('local_models.gpu_memory', 'GPU memory'), 'pass' if gpu.get('vram_total_mb') else 'unknown', str(gpu.get('vram_free_mb')) + ' / ' + str(gpu.get('vram_total_mb')) + ' MiB' + (_source_copy('p2.native.assistant.compatibility.shared_ram', ' · Shared RAM') if gpu.get('unified_memory') else ' · VRAM'),
                'gpuMemory', 'gpuSharedMemory' if gpu.get('unified_memory') else 'gpuMemory', {'free': gpu.get('vram_free_mb'), 'total': gpu.get('vram_total_mb')})
            add('ram', 'RAM', 'pass' if (facts.get('memory') or {}).get('total_mb') else 'unknown', str((facts.get('memory') or {}).get('available_mb')) + ' / ' + str((facts.get('memory') or {}).get('total_mb')) + ' MiB')
            add('disk', _source_copy('compatibility.check.disk', 'Free analysis device storage'), 'pass' if (facts.get('disk') or {}).get('free_mb') else 'unknown', str((facts.get('disk') or {}).get('free_mb')) + ' MiB',
                'disk', 'memory', {'value': (facts.get('disk') or {}).get('free_mb')})
            add('capture', _source_copy('compatibility.check.capture', 'Video capture'), 'pass' if any((facts.get('capture') or {}).values()) else 'fail', ' / '.join(k for k,v in (facts.get('capture') or {}).items() if v) or _source_copy('compatibility.detail.captureUnavailable', 'No available capture path'),
                'capture', None if any((facts.get('capture') or {}).values()) else 'captureUnavailable')
            if status == 'offline':
                state, reason = 'unavailable', _source_copy('compatibility.reason.notResponding', 'The analysis device is not responding.')
                reason_key = 'notResponding'
            elif facts.get('runner_python_ok') is False:
                state, reason = 'unsupported', _source_copy('p2.native.assistant.compatibility.required_python_libraries_or_video_capture_support_are', 'Required Python libraries or video capture support are missing on the analysis device. Install them and check again.')
                reason_key = 'pythonUnavailable'
            elif status == 'online' and facts.get('runner_python_ok') is True and gpu.get('name') and (facts.get('os') or {}).get('system') == 'Linux' and not driver_old:
                state, reason = 'available', _source_copy('p2.native.assistant.compatibility.python_dependencies_gpu_and_video_capture_paths_were', "Python dependencies, GPU, and video capture paths were verified on the analysis device. Each model's compatibility is checked again during deployment.")
                reason_key = 'factsVerified'
            else:
                state, reason = 'unknown', _source_copy('p2.native.assistant.compatibility.the_analysis_device_s_gpu_and_environment_have', "The analysis device's GPU and environment have not yet been verified.")
                reason_key = 'gpuUnknown'
        permissions = {action: state == 'available' and supports.get(cap) is True for action, cap in
                       [('start_search','search'),('restart_search','search'),('deploy','deploy'),('offline','offline'),('collect','collect')]}
    return {'state': state, 'reason': reason, 'checks': [row for _check_id, row in rows], 'permissions': permissions, 'runtime': rt, 'facts': facts,
            **message_fields('reason', 'reason.' + reason_key)}


def capacity(device, metadata, selected, *, fresh=False):
    chain = device.get('chain') or {}
    layers = {n: dict(v) for n, v in (chain.get('layers') or {}).items() if isinstance(v, dict) and v.get('enabled', True)}
    for slot, card in selected.items():
        name = NAMES.get(slot, slot)
        if model_id(layers.get(name) or {}) != card:
            layers[name] = {'card_id': card, 'family': (metadata.get(card) or {}).get('family'), 'type': 'llm' if slot == 'edge_llm' else 'cv'}
    files = {f.get('name'): f.get('mb') for f in (device.get('remote') or {}).get('engines', []) if isinstance(f, dict)}
    device_id = chain.get('device')
    rows, low, high, unknown = [], 512, 1024, []
    for name, layer in layers.items():
        cid = model_id(layer); meta = metadata.get(cid) or {}; io = meta.get('io_contract') or {}
        llm = layer.get('type') == 'llm' or meta.get('family') == 'gguf'
        engines = meta.get('engines') or {}
        candidates = [v for k, v in engines.items() if k.startswith(str(device_id) + '/') and v in files]
        filename = layer.get('engine') or (io.get('file') if llm else candidates[0] if len(candidates) == 1 else None)
        mb = files.get(filename) if filename else None
        if not positive(mb) and llm:
            mb = next((f.get('size_mb') for f in io.get('files', []) if f.get('name') == filename), None)
        evidence = (meta.get('verified') or {}).get(device_id) or {}
        item = {'name': name, 'card': cid, 'file_mb': mb if positive(mb) else None,
                'latency_ms': evidence.get('latency_ms'), 'runner_fps': evidence.get('runner_fps'),
                'latency_s': evidence.get('latency_s'), 'tokens_per_s': evidence.get('tokens_per_s'),
                'sample': evidence.get('sample'), 'evidence_date': evidence.get('date'), 'build_resources': evidence.get('build_resources')}
        if positive(mb):
            a, b = (mb * 1.15 + 400, mb * 1.5 + 1024) if llm else (mb * 2 + 256, mb * 4 + 512)
            item.update(low_mb=round(a), high_mb=round(b)); low += a; high += b
        else: unknown.append(name)
        rows.append(item)
    stats = device.get('device') or {}
    total, used = stats.get('ram_total_mb'), stats.get('ram_used_mb')
    free = max(0, total - used) if fresh and positive(total) and isinstance(used, (float, int)) else None
    # Do not add current resident models a second time or subtract invented RSS.
    risk = 'unknown' if unknown or free is None else 'high' if high > free else 'allowance'
    return {'layers': rows, 'low_mb': round(low), 'high_mb': round(high), 'unknown': unknown,
            'risk': risk, 'ram_total_mb': total, 'ram_used_mb': used if fresh else None, 'free_mb': free,
            'cpu_pct': stats.get('cpu_pct') if fresh else None, 'gpu_pct': stats.get('gpu_pct') if fresh else None,
            'basis': _source_copy('p2.native.assistant.compatibility.planning_allowances_cv_engine_file_2_4_256', 'Planning allowances: CV = engine file × 2–4 + 256–512 MiB per layer; GGUF = file × 1.15–1.5 + 400–1024 MiB; video buffers and other overhead = 512–1024 MiB. These are not measured peaks. Input size, batch size, KV cache, or builds may exceed them.'),
            'note': _source_copy('p2.native.assistant.compatibility.available_ram_is_total_minus_current_usage_which', 'Available RAM is total minus current usage, which already includes loaded models. Do not add the estimate to infer final usage. This total does not assess separate PC VRAM. CPU/GPU utilization and overall FPS are not predicted without measurements.'),
            **message_fields('basis', 'capacity.basis'), **message_fields('note', 'capacity.note')}


class CompatibilityClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, api, data_dir, parent=None, *, same_host=True):
        super().__init__(parent)
        self.api, self.path = api, Path(data_dir) / 'model-preferences.json'
        self.same_host = same_host
        self.closed = self.busy = False
        self.epoch = 0
        self.host = local_facts(data_dir)
        self.values, self.metadata, self.preferences = {}, {}, {}
        self.error = ''; self.error_key = ''; self.last_received = 0; self.observed_at = None
        try:
            saved = json.loads(self.path.read_text())
            if isinstance(saved, dict): self.preferences = saved
        except (OSError, ValueError): pass
        self.probe = QProcess(self)
        self.probe.finished.connect(self._gpu_done)
        self.probe.errorOccurred.connect(self._gpu_error)
        self.deadline = QTimer(self); self.deadline.setSingleShot(True); self.deadline.timeout.connect(self.probe.kill)
        self.timer = QTimer(self); self.timer.setInterval(10000); self.timer.timeout.connect(self.refresh)
        if api: api.connectionChanged.connect(self._connection)
        QTimer.singleShot(0, self.recheck)

    def selections(self):
        value = self.preferences.get(self.api.identity if self.api else 'local', {})
        return {k: v for k, v in value.items() if k in SLOTS and isinstance(v, str) and v} if isinstance(value, dict) else {}

    @Slot()
    def recheck(self):
        if self.closed: return
        self.host = local_facts(self.path.parent)
        self.metadata = {}
        if self.probe.state() == QProcess.ProcessState.NotRunning:
            self.probe.start('nvidia-smi', ['--query-gpu=name,driver_version,memory.total,memory.free', '--format=csv,noheader,nounits'])
            self.deadline.start(4000)
        self.timer.start(); self.refresh()

    def _gpu_error(self, _):
        if not self.closed: self.host['gpu_status'] = 'unavailable'; self.publish()

    def _gpu_done(self, code, _):
        self.deadline.stop()
        if self.closed: return
        try:
            rows = list(csv.reader(bytes(self.probe.readAllStandardOutput()).decode().splitlines())) if code == 0 else []
            self.host['gpus'] = [{'name': r[0].strip(), 'driver': r[1].strip(), 'total_mb': float(r[2]), 'free_mb': float(r[3])} for r in rows if len(r) == 4]
        except (ValueError, UnicodeError): self.host['gpus'] = []
        self.host['gpu_status'] = 'available' if self.host['gpus'] else 'unavailable'; self.publish()

    @Slot(str)
    def _connection(self, raw):
        try: ready = json.loads(raw).get('status') == 'ready'
        except (ValueError, AttributeError): ready = False
        if not ready:
            self.epoch += 1; self.busy = False
            self.last_received = 0; self.publish()
        elif not self.last_received: self.refresh()

    @Slot()
    def refresh(self):
        self.publish()
        if self.closed or self.busy or not self.api or not self.api.running or not self.api.transport_available: return
        self.epoch += 1; epoch = self.epoch
        self.busy = True; values = {}; paths = ['/api/runtime', '/api/device', '/api/llm/capabilities']
        def next_read():
            if self.closed or epoch != self.epoch: return
            if not paths:
                self.values = values; self.last_received = time.monotonic(); self.observed_at = datetime.now(timezone.utc).isoformat(); self.busy = False
                self.publish(); self._load_metadata(); return
            path = paths.pop(0)
            def received(ok, raw, status):
                if self.closed or epoch != self.epoch: return
                try: value = json.loads(raw) if ok else {}
                except (ValueError, TypeError): value = {}
                value = value if isinstance(value, dict) else {}
                required = {'/api/runtime':'runtime', '/api/device':'chain', '/api/llm/capabilities':'profiles'}[path]
                values[path] = value if isinstance(value.get(required), dict) else {}
                next_read()
            self.api._get(path, received)
        next_read()

    def _load_metadata(self):
        device = self.values.get('/api/device') or {}
        ids = set(resolve_models(device, self.selections()).values()) | {model_id(v) for v in (device.get('chain') or {}).get('layers', {}).values()}
        for cid in sorted(ids - self.metadata.keys())[:16]:
            if not cid: continue
            self.metadata[cid] = {}  # Avoid overlapping requests on subsequent ticks.
            def received(ok, raw, status, cid=cid):
                if self.closed: return
                try: value = json.loads(raw) if ok else {}
                except (ValueError, TypeError): value = {}
                if isinstance(value, dict) and value.get('card_id') == cid: self.metadata[cid] = value
                else: self.metadata.pop(cid, None)
                self.publish()
            self.api._get('/api/models/io?card_id=' + quote(cid, safe=''), received)

    def snapshot(self):
        payload = self.values.get('/api/runtime') or {}; device = self.values.get('/api/device') or {}
        fresh = bool(self.last_received and time.monotonic() - self.last_received < 25)
        if not fresh: payload = {}
        same_pc = self.same_host and (payload.get('runtime') or {}).get('host') in ('local', 'localhost', 'pc-local')
        target = target_check(payload, device, self.host, same_pc=same_pc)
        selected = resolve_models(device, self.selections())
        cards = device.get('cards') or []
        return {'checked_at': self.observed_at, 'host': self.host, 'target': target,
                'fresh': fresh, 'busy': self.busy, 'error': self.error, 'selected': selected, 'selections': self.selections(),
                **(message_fields('error', self.error_key) if self.error_key else {}),
                'models': [{'slot': slot, 'label': label, 'resolved': selected[slot],
                            **message_fields('label', 'slot.' + slot),
                            'current': model_id(((device.get('chain') or {}).get('layers') or {}).get(NAMES[slot]) or {}),
                            'options': [c['card_id'] for c in cards if c.get('family') in ({'detector': ['rtdetr', 'owlvit'], 'matcher': ['clip'], 'edge_llm': ['gguf']}[slot])]} for slot, label in SLOTS.items()],
                'capacity': capacity(device, self.metadata, selected, fresh=fresh and target['runtime'].get('status') == 'online'),
                'edge_llm': (self.values.get('/api/llm/capabilities') or {}).get('edge_llm')}

    def blocker(self, action):
        if action not in ('start_search', 'restart_search', 'deploy', 'offline', 'collect'): return ''
        report = self.snapshot()
        return '' if report['target']['permissions'].get(action) else _app_locale.text(
            'compatibility.blocker', {'reason': localized_field(report['target'], 'reason')},
            fallback='Compatibility check: {reason}')

    def deployment_estimate(self, layer, card, device, ready):
        """A candidate review includes the rest of the configured architecture."""
        def finish():
            report = self.snapshot()
            ready(capacity(device, self.metadata, {layer: card}, fresh=report['fresh'] and report['target']['runtime'].get('status') == 'online'))
        if self.metadata.get(card):
            finish(); return
        def received(ok, raw, status):
            if self.closed: return
            try: value = json.loads(raw) if ok else {}
            except (ValueError, TypeError): value = {}
            if isinstance(value, dict) and value.get('card_id') == card: self.metadata[card] = value
            finish()
        self.api._get('/api/models/io?card_id=' + quote(card, safe=''), received)

    @Slot(str, str)
    def chooseModel(self, slot, card):
        if self.closed or not self.api or slot not in SLOTS: return
        report = self.snapshot(); row = next(r for r in report['models'] if r['slot'] == slot)
        if card and card not in row['options']: return
        if getattr(self.parent(), 'connection_blocker', lambda: '')():
            self.error = _copy('p2.native.assistant.compatibility.wait_for_the_current_operation_to_finish_before', 'Wait for the current operation to finish before changing models.'); self.error_key = 'error.busy'; self.publish(); return
        selections = self.selections(); selections[slot] = card
        updated = {**self.preferences, self.api.identity: selections}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix('.tmp'); temp.write_text(json.dumps(updated, ensure_ascii=False), encoding='utf-8'); os.replace(temp, self.path)
            self.preferences = updated; self.error = ''; self.error_key = ''
        except OSError:
            self.error = _copy('compatibility.error.save', 'Could not save the model selection.'); self.error_key = 'error.save'
        self.publish(); self._load_metadata()

    def publish(self):
        if not self.closed: self.stateChanged.emit(json.dumps(self.snapshot(), ensure_ascii=False))

    def close(self):
        self.closed = True; self.timer.stop(); self.deadline.stop()
        if self.probe.state() != QProcess.ProcessState.NotRunning:
            self.probe.kill(); self.probe.waitForFinished(1000)
