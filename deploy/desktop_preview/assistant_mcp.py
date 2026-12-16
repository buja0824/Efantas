"""Opt-in Efantas stdio MCP reader. Never exposes write/confirm or arbitrary tools."""
import json
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec
from PySide6.QtCore import QObject, QProcess, QTimer, Signal



from pathlib import Path as _LocalePath
from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
_copy_spec = _locale_spec_for(__name__ + "_copy_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_copy_spec)
_copy_spec.loader.exec_module(_locale)

def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

_setup_spec = spec_from_file_location('efantas_assistant_setup', Path(__file__).with_name('assistant_setup.py'))
_setup = module_from_spec(_setup_spec)
_setup_spec.loader.exec_module(_setup)

ALLOWED = {'get_status': {}, 'get_stats': {'minutes': 60}, 'query_logs': {'store': 'events', 'limit': 5}}


class McpReader(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.pending = {}
        self.tools = set()
        self.status = _copy('assistant.mcp.disconnected', 'Not connected')
        self.state_code = 'disconnected'
        self.sequence = 0
        self.buffer = b''
        self.pages = 0

    def start(self, python, script, origin):
        self.close()
        if not all(Path(p).is_absolute() and Path(p).is_file() for p in (python, script)):
            raise ValueError(_copy('p2.native.assistant.assistant_mcp.select_absolute_paths_for_the_mcp_python_executable', 'Select absolute paths for the MCP Python executable and server file.'))
        self.status = _copy('assistant.mcp.connecting', 'Connecting')
        self.state_code = 'connecting'
        self.buffer = b''
        self.pages = 0
        proc = QProcess(self)
        self.process = proc
        # Do not forward API keys, .env secrets, or the user's arbitrary MCP write policy.
        env = _setup.process_environment()
        env.insert('EFANTAS_OPS_URL', origin)
        env.insert('EFANTAS_MCP_WRITE', 'off')
        env.insert('PYTHONUNBUFFERED', '1')
        env.insert('PYTHONDONTWRITEBYTECODE', '1')
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(Path(script).parent))
        proc.readyReadStandardOutput.connect(lambda: self._read(proc))
        proc.readyReadStandardError.connect(lambda: proc.readAllStandardError())
        proc.errorOccurred.connect(lambda _: self._failed(proc, _copy('p2.native.assistant.assistant_mcp.could_not_start_mcp_check_the_python_environment', 'Could not start MCP. Check the Python environment and mcp package.')))
        proc.finished.connect(lambda *_: self._failed(proc, _copy('p2.native.assistant.assistant_mcp.mcp_connection_closed', 'MCP connection closed')))
        proc.started.connect(lambda: self._rpc('initialize', {
            'protocolVersion': '2025-03-26', 'capabilities': {},
            'clientInfo': {'name': 'efantas-desktop', 'version': '0.96.0'}}, self._initialized))
        proc.start(python, ['-E', '-B', '-u', script])
        self.changed.emit()

    def _initialized(self, result):
        if 'error' in result or result.get('protocolVersion') not in ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25'):
            self._failed(self.process, _copy('p2.native.assistant.assistant_mcp.mcp_initialization_failed_check_protocol_compatibility', 'MCP initialization failed. Check protocol compatibility.'))
            return
        self._write({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        self._rpc('tools/list', {}, self._listed)

    def _listed(self, result):
        if 'error' in result or not isinstance(result.get('tools'), list):
            self._failed(self.process, _copy('p2.native.assistant.assistant_mcp.could_not_read_the_mcp_tool_list', 'Could not read the MCP tool list.'))
            return
        self.tools.update(t.get('name') for t in result['tools'] if isinstance(t, dict) and t.get('name') in ALLOWED)
        self.pages += 1
        if result.get('nextCursor'):
            if self.pages >= 8:
                self._failed(self.process, _copy('p2.native.assistant.assistant_mcp.mcp_tool_list_limit_exceeded', 'MCP tool list limit exceeded'))
            else:
                self._rpc('tools/list', {'cursor': result['nextCursor']}, self._listed)
            return
        self.status = _copy('assistant.mcp.ready', 'Read-only connection') if self.tools else _copy('p2.native.assistant.assistant_mcp.no_supported_read_tools', 'No supported read tools')
        self.state_code = 'ready' if self.tools else 'no_tools'
        self.changed.emit()

    def call(self, name, callback):
        if name not in self.tools or self.state_code != 'ready':
            callback({'error': _copy('p2.native.assistant.assistant_mcp.mcp_read_tools_are_not_connected', 'MCP read tools are not connected.')})
            return
        self._rpc('tools/call', {'name': name, 'arguments': ALLOWED[name]}, callback)

    def _rpc(self, method, params, callback):
        self.sequence += 1
        ident = self.sequence
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._failed(self.process, _copy('p2.native.assistant.assistant_mcp.mcp_response_timed_out', 'MCP response timed out')))
        self.pending[ident] = (callback, timer)
        timer.start(15000)
        self._write({'jsonrpc': '2.0', 'id': ident, 'method': method, 'params': params})

    def _write(self, message):
        if self.process:
            self.process.write((json.dumps(message) + '\n').encode())

    def _read(self, proc):
        if proc is not self.process:
            return
        self.buffer += bytes(proc.readAllStandardOutput())
        if len(self.buffer) > 262144:
            self._failed(proc, _copy('p2.native.assistant.assistant_mcp.mcp_response_size_exceeded', 'MCP response size exceeded'))
            return
        while b'\n' in self.buffer:
            line, self.buffer = self.buffer.split(b'\n', 1)
            try:
                data = json.loads(line)
                if not isinstance(data, dict):
                    raise ValueError()
                ident = data.get('id')
                if data.get('method'):
                    if ident is not None:
                        self._write({'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32601, 'message': 'Client requests unsupported'}})
                    continue
                if not isinstance(ident, (str, int)):
                    continue
                pending = self.pending.pop(ident, None)
                if pending:
                    callback, timer = pending
                    timer.stop()
                    timer.deleteLater()
                    result = data.get('result')
                    callback(result if isinstance(result, dict) else {'error': _copy('p2.native.assistant.assistant_mcp.mcp_tool_response_error', 'MCP tool response error')})
                    if proc is not self.process:
                        return
            except (ValueError, TypeError):
                self._failed(proc, _copy('p2.native.assistant.assistant_mcp.invalid_mcp_response_format', 'Invalid MCP response format'))
                return

    def _failed(self, proc, message):
        if proc is not self.process or proc is None:
            return
        self.close()
        self.status = message
        self.state_code = 'error'
        self.changed.emit()

    def close(self):
        proc, self.process = self.process, None
        self.tools.clear()
        self.buffer = b''
        self.status = _copy('assistant.mcp.disconnected', 'Not connected')
        self.state_code = 'disconnected'
        pending, self.pending = self.pending, {}
        for callback, timer in pending.values():
            timer.stop()
            timer.deleteLater()
            callback({'error': _copy('p2.native.assistant.assistant_mcp.mcp_connection_closed', 'MCP connection closed')})
        if proc:
            proc.kill()
            proc.waitForFinished(1000)
            proc.deleteLater()
        self.changed.emit()
