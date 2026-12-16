"""Native stop/exit decisions. Minimizing never tears down a workspace."""
import hashlib
import ipaddress
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import urllib.parse


from importlib.util import module_from_spec as _module_from_spec, spec_from_file_location as _spec_from_file_location
from pathlib import Path as _Path


def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

_inline_spec = _spec_from_file_location('efantas_inline_ui', _Path(__file__).with_name('inline_dialogs.py'))
_inline = _module_from_spec(_inline_spec)
_inline_spec.loader.exec_module(_inline)
_locale_spec = _spec_from_file_location('efantas_lifecycle_locale', _Path(__file__).with_name('app_locale.py'))
_locale = _module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

from PySide6.QtCore import QObject, QTimer, Signal, Slot, Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QLabel, QPushButton, QVBoxLayout


def _installation():
    spec = _spec_from_file_location('efantas_lifecycle_installation', _Path(__file__).with_name('installation.py'))
    module = _module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def local_server_unit(origin, receipts, tunnel_origin=None):
    """The user service of this PC's installed analysis server behind origin, or None.

    Only a server this app's installation records list as installed, reached directly at its 127.0.0.1 port,
    counts; an SSH tunnel's local port never does. The unit name is the one the installation manager gives it."""
    if not isinstance(origin, str) or (tunnel_origin and origin.rstrip('/') == str(tunnel_origin).rstrip('/')):
        return None
    origin = origin.rstrip('/')
    for receipt in receipts or []:
        root = receipt.get('root') if isinstance(receipt, dict) else None
        servers = receipt.get('servers') if isinstance(receipt, dict) else None
        if not isinstance(root, str) or not _Path(root).is_absolute() or not isinstance(servers, dict):
            continue
        for mode, server in servers.items():
            if mode not in ('local', 'remote', 'sample') or not isinstance(server, dict) or server.get('status') != 'installed':
                continue
            port = server.get('port')
            if type(port) is int and 1 <= port <= 65535 and origin in ('http://127.0.0.1:' + str(port), 'http://localhost:' + str(port)):
                return {'unit': 'efantas-desktop-' + hashlib.sha256(str(_Path(root)).encode()).hexdigest()[:12] + '-' + mode + '.service',
                        'origin': origin}
    return None


# A user service the close question may stop when it was found by its listening port: an Efantas one only.
_EFANTAS_UNIT = re.compile(r'efantas[A-Za-z0-9_.@-]*\.service')
_PROC_ADDRESS = re.compile(r'[0-9A-Fa-f]{8}|[0-9A-Fa-f]{32}')


def loopback_origin(origin):
    """Whether origin names this PC: localhost or a loopback address (127.0.0.0/8, ::1)."""
    try:
        host = urllib.parse.urlsplit(origin).hostname if isinstance(origin, str) else None
    except ValueError:
        return False
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _origin_port(origin, tunnel_origin=None):
    """The port of http://127.0.0.1:<port>, http://localhost:<port> or http://[::1]:<port> (a local connection's
    origins), unless it is the SSH tunnel's local end."""
    if not isinstance(origin, str):
        return None
    origin = origin.rstrip('/')
    if tunnel_origin and origin == str(tunnel_origin).rstrip('/'):
        return None
    match = re.fullmatch(r'http://(?:127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})', origin)
    return int(match[1]) if match and int(match[1]) <= 65535 else None


def _proc_address(text):
    """An address as /proc/net/tcp and tcp6 print it: 32-bit words in this machine's byte order, in hex."""
    if not _PROC_ADDRESS.fullmatch(text):
        raise ValueError(text)
    address = ipaddress.ip_address(b''.join(struct.pack('=I', int(text[at:at + 8], 16)) for at in range(0, len(text), 8)))
    return getattr(address, 'ipv4_mapped', None) or address


def _listening_sockets(proc, port, uid):
    """The inodes of uid's TCP sockets that listen on port at a loopback or the any-address (IPv4 and IPv6)."""
    inodes = set()
    for table in ('tcp', 'tcp6'):
        try:
            rows = (proc / 'net' / table).read_text(encoding='ascii', errors='replace').splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            fields = row.split()
            if len(fields) < 10 or fields[3] != '0A':  # 0A: LISTEN
                continue
            address, _, hex_port = fields[1].rpartition(':')
            try:
                if int(hex_port, 16) != port or int(fields[7]) != uid:
                    continue
                address, inode = _proc_address(address), int(fields[9])
            except ValueError:
                continue
            if inode > 0 and (address.is_loopback or address.is_unspecified):
                inodes.add(inode)
    return inodes


def _user_service(cgroup, uid):
    """The systemd user service a process runs in, read from its /proc/<pid>/cgroup: the first .service below
    user@<uid>.service (this user's service manager). A system service has none."""
    manager = 'user@%d.service' % uid
    for line in cgroup.splitlines():
        path = line.split(':', 2)[-1].split('/')
        if manager in path:
            for segment in path[path.index(manager) + 1:]:
                if segment.endswith('.service'):
                    return segment
    return None


def listening_user_unit(origin, tunnel_origin=None, proc=None, uid=None):
    """The Efantas user service of this user that listens on origin's port on this PC, or None. Linux only.

    For a server started outside the installation manager, such as a developer server (efantas-ops.service): the LISTEN
    sockets on the port at a loopback or the any-address (/proc/net/tcp, tcp6), the processes of this user that hold
    one (/proc/<pid>/fd; another user's processes are not readable) and their service (/proc/<pid>/cgroup). Only a
    name like efantas….service counts, and only when exactly one such service holds the socket. proc (the /proc root)
    and uid are injectable for tests."""
    port = _origin_port(origin, tunnel_origin)
    if port is None:
        return None
    if proc is None:
        if not sys.platform.startswith('linux'):
            return None
        proc = '/proc'
    proc = _Path(proc)
    uid = os.getuid() if uid is None else uid
    sockets = {'socket:[%d]' % inode for inode in _listening_sockets(proc, port, uid)}
    if not sockets:
        return None
    try:
        with os.scandir(proc) as entries:
            pids = [entry.name for entry in entries if entry.name.isascii() and entry.name.isdigit()]
    except OSError:
        return None
    units = set()
    for pid in pids:
        try:
            unit = _user_service((proc / pid / 'cgroup').read_text(encoding='utf-8', errors='replace'), uid)
            if not unit or unit in units or not _EFANTAS_UNIT.fullmatch(unit):
                continue
            with os.scandir(proc / pid / 'fd') as descriptors:
                links = [descriptor.path for descriptor in descriptors]
        except OSError:  # gone, or another user's process
            continue
        for link in links:
            try:
                if os.readlink(link) in sockets:
                    units.add(unit)
                    break
            except OSError:
                continue
    return {'unit': units.pop(), 'origin': origin.rstrip('/')} if len(units) == 1 else None


def _ui(key, fallback, values=None, locale=None):
    return _locale.text('lifecycle.native.' + key, values, locale=locale, fallback=fallback)


# Why the close question cannot stop a server (LifecycleClient._close_server): lifecycle.native.close_with_server_<reason>.
_SERVER_REASONS = {
    'none': 'No server is connected.',
    'remote': 'The connected server runs on another device. It cannot be stopped from here.',
    'unknown': 'Could not find an analysis server on this PC that the app can stop.',
}


class LifecycleClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.api, self.chain = window.api_client, window.chain_client
        self.state, self.received = {}, 0
        self.observed_source = None
        self.connected = False
        self.dialog = None
        self.photo_dialog = None
        self.local_llm_dialog = None
        self.close_dialog = None
        # Injected in tests: installation receipts, the command runner for stopping this PC's server and the /proc root
        # that finds a server started outside the installation manager (listening_user_unit).
        self.receipts = None
        self.run_command = None
        self.proc_root = None
        # Set by the window while it handles a close event. Qt ignores a close() made then, so an exit decided during
        # that event finishes on the next turn of the event loop (finish_exit).
        self.in_close_event = False
        self.photo_exit_target = None
        self.photo_session_target = None
        self.photo_exit_pending = False
        self.confirmed_source = None
        self.busy = self.closed = False
        self.exit_after = False
        self.cancel_exit_wait = False
        self.message = ''
        self.app_message_key = ''
        self.app_message_args = {}
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        if self.api:
            self.api.snapshotReady.connect(self.observe)
            self.api.connectionChanged.connect(self.connection)
        if self.chain:
            self.chain.stateChanged.connect(self.command_changed)
        photo = getattr(window, 'photo_tasks', None)
        if photo:
            photo.stateChanged.connect(self.photo_changed)

    @Slot(str)
    def observe(self, raw):
        if self.api is not self.window.api_client or self.sender() not in (None, self.api):
            return
        try:
            value = json.loads(raw)['state']
            if not isinstance(value, dict): return
            if not self.busy and self.state.get('search_generation') != value.get('search_generation'):
                self._clear_message()
            # Invalidate the old source/confirmation before replacing its receipt.
            self.fresh()
            self.state, self.received = value, time.monotonic()
            self.observed_source = self._source_identity()
        except (ValueError, KeyError, TypeError): return
        self.refresh()

    @Slot(str)
    def connection(self, raw):
        if self.api is not self.window.api_client or self.sender() not in (None, self.api):
            return
        try: self.connected = json.loads(raw).get('status') == 'ready'
        except (ValueError, AttributeError): self.connected = False
        if not self.connected:
            self.received = 0
            self.observed_source = None
        self.refresh()

    def preparing(self):
        flow = self.window.prompt_flow
        return bool(flow and (flow.active or flow.loading or flow.state.get('phase') in ('review', 'question')))

    def pending(self):
        clients = (getattr(self.window,'task_extensions',None), getattr(self.window,'local_llm_client',None), getattr(self.window,'insights',None), self.chain, self.window.promotion_client, self.window.registration_client, self.window.control_client)
        source = getattr(self.window, 'source_client', None)
        return bool(source and (source.transfer.busy or source.node_busy)) or any(c and any(getattr(c, k, False) for k in ('busy', 'unresolved', 'journal_error', 'inflight')) for c in clients)

    def _source_identity(self):
        if self.api is not self.window.api_client:
            return None
        return (id(self.api), getattr(self.api, 'identity', None), getattr(self.api, 'origin', None))

    def fresh(self):
        source = self._source_identity()
        if self.confirmed_source is not None and self.confirmed_source != source:
            self.confirmed_source = None
        if self.observed_source is not None and self.observed_source != source:
            self.received = 0
            self.observed_source = None
        return (self.connected and bool(self.received) and self.observed_source is not None
                and self.observed_source == source and time.monotonic() - self.received < 25)

    def _clear_message(self):
        self.message = self.app_message_key = ''
        self.app_message_args = {}

    def _message(self, key, fallback, values=None):
        self.app_message_key = 'lifecycle.native.' + key
        self.app_message_args = dict(values or {})
        self.message = _ui(key, fallback, values)

    @staticmethod
    def _report_text(report, name, locale):
        key = report.get('app_' + name + '_key')
        return (_locale.text(key, report.get('app_' + name + '_args'), locale=locale,
                             fallback=report[name]) if key else report[name])

    def snapshot(self):
        search = self.state.get('search')
        search = search if isinstance(search, dict) else {}
        running = search.get('status') in ('running', 'deploying', 'error')
        permission = bool(self.chain and self.chain.allow_stop)
        reason_key, reason_fallback = (('stop_unavailable', _copy('lifecycle.native.stop_unavailable', 'Stop search is not available for this connection.')) if not permission else
                  ('check_connection', _copy('lifecycle.native.check_connection', 'Check the connection and current search status.')) if not self.fresh() else
                  ('no_search', _copy('lifecycle.native.no_search', 'No search is running.')) if not running else
                  ('request_pending', _copy('lifecycle.native.request_pending', 'Checking the previous request. You can cancel the next steps.')) if self.pending() else ('', ''))
        reason = _ui(reason_key, reason_fallback) if reason_key else ''
        message = (_locale.text(self.app_message_key, self.app_message_args, fallback=self.message)
                   if self.app_message_key else self.message)
        report = {'active': bool(self.api and (not self.fresh() or running or self.pending() or self.preparing())),
                'can_stop': not reason and not self.busy, 'can_cancel': self.preparing() and not self.busy,
                'can_cancel_deploy': bool(self.chain and getattr(self.chain, 'can_cancel_deployment', lambda: False)()),
                'deploy_cancel_message': getattr(self.chain, 'cancel_message', ''),
                'busy': self.busy, 'reason': reason, 'message': message,
                'app_reason_key': 'lifecycle.native.' + reason_key if reason_key else '', 'app_reason_args': {},
                'app_message_key': self.app_message_key, 'app_message_args': dict(self.app_message_args),
                'status': search.get('status') if self.fresh() else 'unknown',
                'status_message': str(search.get('message') or '') if self.fresh() else '',
                'generation': self.state.get('search_generation'), 'query_id': search.get('query_id'),
                'request': search.get('request') or '', 'connected': self.fresh()}
        # Omission is the legacy contract. Explicit null, unknown codes and
        # malformed JSON values must never fall back to matching server prose.
        if self.fresh() and 'message_code' in search:
            report['status_message_code'] = search['message_code']
        return report

    @Slot()
    def refresh(self):
        if self.closed: return
        if self.photo_dialog:
            self._update_photo_exit()
            if self.photo_exit_pending:
                self.window.photo_tasks.refresh()
        report = self.snapshot()
        if self.cancel_exit_wait and not self.pending() and self.fresh():
            self.cancel_exit_wait = False
            if (self.chain.state.get('restoration_failed') if self.chain else False):
                self._message('restore_check', _copy('lifecycle.native.restore_check', 'Deployment cancelled. The app stays open until it confirms that the previous model has been restored.'))
            elif report['status'] not in ('running', 'deploying', 'error'):
                QTimer.singleShot(0, self.finish_exit)
            else:
                self._message('search_still_running', _copy('lifecycle.native.search_still_running', 'A search is running on the server. Check the target, then choose to stop the search or minimize the app.'))
        self.stateChanged.emit(json.dumps(report, ensure_ascii=False))
        if self.dialog:
            language = self.dialog.property('efantas_language')
            message = (_locale.text(self.app_message_key, self.app_message_args, locale=language, fallback=self.message)
                       if self.app_message_key else self.message)
            self.detail.setText(message or self._report_text(report, 'reason', language)
                                or _ui('stop_detail', 'Stop the current search and the next steps. Saved models and results are kept.', locale=language))
            current = (report['generation'], report['query_id'])
            same = current == self.confirmed and self.confirmed_source == self._source_identity()
            self.stop_button.setEnabled(report['can_stop'] and same)
            if not same:
                self.detail.setText(_ui('search_changed', 'The search has changed. Go back and check the new search.', locale=language))
            self.cancel_button.setEnabled(report['can_cancel'])
            self.cancel_button.setVisible(report['can_cancel'] or self.preparing())
            self.deploy_button.setVisible(report['can_cancel_deploy'] or bool(getattr(self.chain, 'cancel_requested', False)))
            self.deploy_button.setEnabled(report['can_cancel_deploy'])
            if report['deploy_cancel_message']: self.detail.setText(report['deploy_cancel_message'])

    def _dialog(self, exiting):
        if self.dialog:
            self.dialog.raise_(); self.dialog.activateWindow(); return
        self._clear_message()
        report = self.snapshot()
        self.confirmed = (report['generation'], report['query_id'])
        self.confirmed_source = self._source_identity()
        dialog = self.dialog = QDialog(self.window)
        language = _locale.language()
        dialog.setProperty('efantas_language', language)
        def ui(key, fallback, values=None): return _ui(key, fallback, values, locale=language)
        dialog.setObjectName('lifecycle-dialog')
        dialog.setWindowTitle(ui('exit_title', 'Exit app') if exiting else ui('stop_title', 'Stop current search'))
        dialog.setMinimumWidth(460)
        layout = QVBoxLayout(dialog)
        title = QLabel(ui('exit_question', 'Stop the search when exiting the app?') if exiting else ui('stop_question', 'Stop this search?'))
        title.setWordWrap(True); layout.addWidget(title)
        target = QLabel(ui('target', 'Connection: {connection}\nSearch: {request}', {
            'connection': self.api.identity if self.api else ui('not_connected', 'Not connected'),
            'request': report['request'] or ui('check_current', 'Current status needs checking')}))
        target.setWordWrap(True); target.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(target)
        self.detail = QLabel(); self.detail.setWordWrap(True); self.detail.setTextFormat(Qt.TextFormat.PlainText); layout.addWidget(self.detail)
        self.stop_button = QPushButton(ui('stop_exit', 'Stop search and exit') if exiting else ui('stop', 'Stop search'))
        self.stop_button.setObjectName('lifecycle-stop')
        self.stop_button.clicked.connect(lambda: self._stop(exiting))
        layout.addWidget(self.stop_button)
        self.cancel_button = QPushButton(ui('cancel_flow_exit', 'Cancel next steps and exit') if exiting and report['status'] not in ('running', 'deploying', 'error') else ui('cancel_flow', 'Cancel next steps'))
        self.cancel_button.setObjectName('lifecycle-cancel-flow')
        self.cancel_button.clicked.connect(lambda: self.cancelPreparation(exiting and report['status'] not in ('running', 'deploying', 'error'))); layout.addWidget(self.cancel_button)
        self.deploy_button = QPushButton(ui('cancel_deploy_exit', 'Cancel deployment and exit') if exiting else ui('cancel_deploy', 'Cancel current deployment'))
        self.deploy_button.setObjectName('lifecycle-cancel-deploy')
        self.deploy_button.clicked.connect(lambda: self._cancel_deployment(exiting)); layout.addWidget(self.deploy_button)
        if exiting:
            minimize = QPushButton(ui('minimize_search', 'Keep searching and minimize'))
            minimize.setObjectName('lifecycle-minimize')
            minimize.clicked.connect(self.minimize); layout.addWidget(minimize)
            note = QLabel(ui('minimize_note', 'Minimizing keeps the connection and work active. The device may keep searching after the app exits or the server restarts. To end the search, choose “Stop search and exit”.'))
            note.setWordWrap(True); layout.addWidget(note)
            if getattr(getattr(self.window, 'source_client', None), 'capture', None) and self.window.source_client.capture.active:
                capture_note = QLabel(ui('screen_capture_note', 'Screen capture is active. Exiting the app also stops sending the screen. Minimize the app to keep analyzing.'))
                capture_note.setWordWrap(True); layout.addWidget(capture_note)
            only = QPushButton(ui('exit_only_more', 'Exit app only…'))
            only.setObjectName('lifecycle-exit-only')
            # These dialogs are built after the page has subscribed to this object: their buttons go through lambdas, since a
            # plain method wired now would add a meta-object method and stop stateChanged reaching the page (bridge_slot_signature_test).
            only.clicked.connect(lambda: self._exit_only()); layout.addWidget(only)
        back = QPushButton(ui('back', 'Go back')); back.setObjectName('lifecycle-back')
        back.setDefault(True); back.clicked.connect(dialog.reject); layout.addWidget(back)
        dialog.finished.connect(self.dismissed)
        self.refresh()
        if exiting:
            # Exiting decides about the whole app: ask in a small window over it, not in place of the workspace.
            _inline.present_window(dialog, self.window, focus=back)
        else:
            _inline.present_dialog(dialog, self.window); back.setFocus()

    @Slot(int)
    def dismissed(self, _):
        dialog, self.dialog = self.dialog, None
        if dialog: dialog.deleteLater()
        # Closing the confirmation while a submitted stop is pending must not
        # schedule a later, surprising application exit.
        self.exit_after = False
        self.cancel_exit_wait = False

    @Slot()
    def requestStop(self):
        if not self.closed: self._dialog(False)

    @Slot()
    def requestExit(self):
        if self.closed: return
        local_llm = getattr(self.window, 'local_llm_client', None)
        if local_llm and local_llm.blocker():
            self._show_local_llm_exit()
            return
        photo = self._photo_state()
        if self.photo_dialog:
            self.photo_dialog.raise_()
            self.photo_dialog.activateWindow()
            return
        if self._photo_needs_review(photo):
            self._show_photo_exit(photo)
            return
        if not self.snapshot()['active'] and not self.window.connection_blocker():
            self.finish_exit(); return
        self._dialog(True)

    def _photo_needs_review(self, photo):
        return bool(photo and ((photo.get('run') or {}).get('state') in ('queued', 'preparing', 'running', 'cancelling')
                               or self._other_active_photo_runs(photo) or self._capture_active(photo)
                               or self._quick_active(photo)
                               or photo.get('session_uncertain') or photo.get('pending_command') or photo.get('busy')))

    def _work_needs_review(self):
        """Whatever requestExit would review first: running work, an open review, or a connection step."""
        local_llm = getattr(self.window, 'local_llm_client', None)
        if (local_llm and local_llm.blocker()) or self.photo_dialog or self.local_llm_dialog or self.dialog:
            return True
        if self._photo_needs_review(self._photo_state()):
            return True
        return bool(self.snapshot()['active'] or self.window.connection_blocker())

    @Slot()
    def requestClose(self):
        """The window's close button. Running work keeps its own review (requestExit). With nothing running it
        offers, in a small window of its own, to minimize, to close the app only, or also to stop this PC's analysis
        server (disabled, with the reason, when there is none the app may stop), unless the user saved a choice for the
        close button (minimize or close; stopping the server is offered only by the question)."""
        if self.closed: return
        if self.close_dialog:
            self._show_window()
            self.close_dialog.raise_()
            self.close_dialog.activateWindow()
            return
        if self._work_needs_review():
            self._show_window()
            self.requestExit()
            return
        action = getattr(getattr(self.window, 'desktop_settings', None), 'close_action', '')
        if action == 'minimize':
            self.window.showMinimized()
            return
        if action == 'quit':
            self.finish_exit()
            return
        self._show_window()
        self._show_close_choice()

    def _show_window(self):
        """A close from the taskbar or dock can reach a minimized window: restore it (a maximized one stays maximized)
        and bring it forward, so the question asked inside it is seen."""
        window = self.window
        if window.isMinimized():
            window.setWindowState((window.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        window.raise_()
        window.activateWindow()

    def _close_server(self):
        """(server, reason): this PC's analysis server the close question may stop, or why it cannot.

        The server comes from the installation records (source 'installed': the installation manager's unit, which
        starts again at sign-in) or else from the process listening on the connection's port (source 'detected':
        listening_user_unit, such as a developer server). reason is '' with a server, otherwise 'none' (no server
        connection), 'remote' (a server on another device, also through an SSH or existing tunnel) or 'unknown' (this
        PC's address, but no server the app may stop)."""
        origin = getattr(self.api, 'origin', None) if self.api else None
        if not isinstance(origin, str) or not origin.strip():
            return None, 'none'
        transport = getattr(self.window, 'connection_transport', None)
        tunnel = getattr(transport, 'origin', None) if transport else None
        profile = getattr(self.window, 'connection_profile', None)
        method = profile.get('method') if isinstance(profile, dict) else None
        if (method == 'ssh' or (tunnel and origin.rstrip('/') == str(tunnel).rstrip('/'))
                or not loopback_origin(origin)):
            return None, 'remote'
        try:
            receipts = self.receipts() if self.receipts else _installation().receipts()
        except Exception:  # A broken installation record must not block closing the app.
            receipts = []
        server = local_server_unit(origin, receipts, tunnel)
        if server:
            return dict(server, source='installed'), ''
        try:
            server = listening_user_unit(origin, tunnel, self.proc_root)
        except Exception:  # Nor may an unreadable process table.
            server = None
        if server:
            return dict(server, source='detected'), ''
        # An existing tunnel's local port leads to another device when no server of this PC listens there.
        return None, 'remote' if method == 'forwarded' else 'unknown'

    def _stop_local_server(self, server):
        """'stopped', 'failed', or 'stopping' when systemctl stopped waiting for the stop job (systemd keeps the job).
        Runs on a worker thread (_show_close_choice): it only runs the commands."""
        run = self.run_command or (lambda args: subprocess.run(args, capture_output=True, text=True, timeout=20))
        try:
            loaded = run(['systemctl', '--user', 'show', server['unit'], '--property=LoadState', '--value'])
            if loaded.returncode != 0 or (loaded.stdout or '').strip() != 'loaded':
                return 'failed'
        except (OSError, subprocess.SubprocessError):
            return 'failed'
        try:
            return 'stopped' if run(['systemctl', '--user', 'stop', server['unit']]).returncode == 0 else 'failed'
        except subprocess.TimeoutExpired:
            return 'stopping'
        except (OSError, subprocess.SubprocessError):
            return 'failed'

    def _show_close_choice(self):
        language = _locale.language()
        def ui(key, fallback, values=None): return _ui(key, fallback, values, locale=language)
        server, reason = self._close_server()
        dialog = self.close_dialog = QDialog(self.window)
        dialog.setProperty('efantas_language', language)
        dialog.setObjectName('close-choice-dialog')
        dialog.setWindowTitle(ui('close_title', 'Close the app'))
        layout = QVBoxLayout(dialog)
        # This PC's screen forwarding is not reviewed as running work, yet closing the app stops it: say that instead of
        # "No work is running".
        capture = getattr(getattr(self.window, 'source_client', None), 'capture', None)
        if capture and capture.active:
            capture_note = QLabel(ui('screen_capture_note', 'Screen capture is active. Exiting the app also stops sending the screen. Minimize the app to keep analyzing.'))
            capture_note.setObjectName('close-choice-capture-note')
            capture_note.setWordWrap(True)
            layout.addWidget(capture_note)
            detail = QLabel(ui('close_detail_local_capture', 'Closing the app does not stop the analysis server on this PC. It keeps running for other connections.') if server
                            else ui('close_detail_capture', 'Closing the app does not stop the analysis server. It keeps running separately.'))
        else:
            detail = QLabel(ui('close_detail_local', 'No work is running. Closing the app does not stop the analysis server on this PC. It keeps running for other connections.') if server
                            else ui('close_detail', 'No work is running. Closing the app does not stop the analysis server. It keeps running separately.'))
        detail.setObjectName('close-choice-detail')
        detail.setWordWrap(True)
        detail.setMinimumWidth(420)
        layout.addWidget(detail)
        minimize = QPushButton(ui('close_minimize', 'Minimize'))
        minimize.setObjectName('close-choice-minimize')
        layout.addWidget(minimize)
        app_only = QPushButton(ui('close_app_only', 'Close the app only'))
        app_only.setObjectName('close-choice-app')
        layout.addWidget(app_only)
        # Always offered, so that it can be found; enabled only for a server of this PC the app may stop, otherwise
        # the line under it says why.
        stop = QPushButton(ui('close_with_server', 'Close the app and stop this PC’s analysis server'))
        stop.setObjectName('close-choice-server')
        layout.addWidget(stop)
        if server and server.get('source') == 'installed':
            stop.setToolTip(ui('close_with_server_tip', 'Stops the analysis server installed on this PC. Other apps and connections lose it too. It starts again the next time you sign in to this PC.'))
        elif server:
            # Found by its listening port: whether it starts again by itself is its own setting.
            stop.setToolTip(ui('close_with_server_tip_detected', 'Stops the analysis server that runs on this PC as the service {unit}. Other apps and connections lose it too. Whether it starts again depends on the service’s own settings.',
                               {'unit': server['unit']}))
        else:
            stop.setEnabled(False)
            why = QLabel(ui('close_with_server_' + reason, _SERVER_REASONS[reason]))
            why.setObjectName('close-choice-server-reason')
            why.setProperty('efantasRole', 'muted')
            why.setTextFormat(Qt.TextFormat.PlainText)
            why.setWordWrap(True)
            stop.setToolTip(why.text())
            stop.setAccessibleDescription(why.text())
            layout.addWidget(why)
        remember = QCheckBox(ui('close_remember', 'Do not ask again when I close the window'))
        remember.setObjectName('close-choice-remember')
        remember.setToolTip(ui('close_remember_tip', 'Remembers Minimize or Close the app only. Change it in App settings under Closing the window.'))
        layout.addWidget(remember)
        status = QLabel('')
        status.setObjectName('close-choice-status')
        status.setWordWrap(True)
        status.hide()
        layout.addWidget(status)
        back = QPushButton(ui('back', 'Go back'))
        back.setObjectName('close-choice-back')
        back.setDefault(True)
        back.clicked.connect(dialog.reject)
        layout.addWidget(back)
        def remembered(checked):
            stop.setEnabled(bool(server) and not checked)
        remember.toggled.connect(remembered)
        def choose(action):
            if remember.isChecked():
                try:
                    self.window.desktop_settings.save(close_action=action)
                    client = getattr(self.window, 'settings_client', None)
                    if client: client.publish()
                except (OSError, ValueError, AttributeError):
                    status.setText(ui('close_remember_failed', 'Could not save this choice. Nothing was changed.'))
                    status.show()
                    return
            dialog.accept()
            if action == 'minimize': self.window.showMinimized()
            else: self.finish_exit()
        minimize.clicked.connect(lambda: choose('minimize'))
        app_only.clicked.connect(lambda: choose('quit'))
        if server:
            def stop_server():
                # systemctl waits for the stop job (at least the server's graceful shutdown): wait off the GUI thread,
                # so the window keeps drawing and says what it is waiting for.
                for choice in (minimize, app_only, stop, remember):
                    choice.setEnabled(False)
                status.setText(ui('close_server_stopping', 'Stopping the analysis server on this PC…'))
                status.show()
                outcome = []
                def work():
                    try:
                        outcome.append(self._stop_local_server(server))
                    except Exception:  # An injected runner's own error must not leave the question waiting.
                        outcome.append('failed')
                worker = threading.Thread(target=work, name='efantas-stop-local-server', daemon=True)
                poll = QTimer(dialog)
                poll.setInterval(100)
                def finished():
                    if self.close_dialog is not dialog:
                        # Go back (or the app closing) dropped the question while the stop ran: no later, surprising exit.
                        poll.stop()
                        return
                    if worker.is_alive():
                        return
                    poll.stop()
                    poll.deleteLater()
                    if outcome == ['stopped']:
                        dialog.accept()
                        self.finish_exit()
                        return
                    status.setText(ui('close_server_pending', 'The analysis server on this PC is still stopping. The app stays open.')
                                   if outcome == ['stopping'] else
                                   ui('close_server_failed', 'Could not stop the analysis server on this PC. The app stays open.'))
                    for choice in (minimize, app_only, remember):
                        choice.setEnabled(True)
                    stop.setEnabled(not remember.isChecked())
                poll.timeout.connect(finished)
                worker.start()
                poll.start()
            stop.clicked.connect(stop_server)
        def dismissed(_):
            self.close_dialog = None
            dialog.deleteLater()
        dialog.finished.connect(dismissed)
        # A small window over the app: the question does not take the workspace's place.
        _inline.present_window(dialog, self.window, focus=back)

    def _show_local_llm_exit(self):
        if self.local_llm_dialog:
            self.local_llm_dialog.raise_()
            self.local_llm_dialog.activateWindow()
            return
        dialog = self.local_llm_dialog = QDialog(self.window)
        language = _locale.language()
        dialog.setProperty('efantas_language', language)
        def ui(key, fallback): return _ui(key, fallback, locale=language)
        dialog.setObjectName('local-llm-exit-dialog')
        dialog.setWindowTitle(ui('local_llm_title', 'Model installation and app exit'))
        layout = QVBoxLayout(dialog)
        detail = QLabel(ui('local_llm_detail', 'Checking the local LLM request. Server installation or analysis may continue after the app exits. To cancel installation, go back and choose Cancel installation in app settings. Reconnecting checks the result using the saved command.'))
        detail.setWordWrap(True)
        detail.setMinimumWidth(400)
        layout.addWidget(detail)
        minimize = QPushButton(ui('minimize_work', 'Keep monitoring and minimize'))
        minimize.setObjectName('local-llm-exit-minimize')
        minimize.clicked.connect(self.minimize)
        layout.addWidget(minimize)
        only = QPushButton(ui('exit_only_review', 'Review exiting the app only'))
        only.setObjectName('local-llm-exit-only')
        only.clicked.connect(lambda: self._exit_only())
        layout.addWidget(only)
        back = QPushButton(ui('back', 'Go back'))
        back.setObjectName('local-llm-exit-back')
        back.setDefault(True)
        back.clicked.connect(dialog.reject)
        layout.addWidget(back)
        def dismissed(_):
            self.local_llm_dialog = None
            dialog.deleteLater()
        dialog.finished.connect(dismissed)
        _inline.present_window(dialog, self.window, focus=back)

    def _photo_state(self):
        client = getattr(self.window, 'photo_tasks', None)
        if not client:
            return None
        try:
            value = json.loads(client.getState())
            return value if isinstance(value, dict) else None
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _quick_active(state):
        return ((state.get('quick_answer') or {}).get('state') == 'running'
                or any(isinstance(row, dict) and row.get('state') == 'running'
                       for row in (state.get('quick_active') or [])))

    @staticmethod
    def _capture_active(state):
        selected = state.get('session') or {}
        return (selected.get('state') in ('starting', 'active', 'stalled')
                or any(isinstance(row, dict) and row.get('state') in ('starting', 'active', 'stalled')
                       for row in (state.get('sessions') or [])))

    @staticmethod
    def _other_active_photo_runs(state):
        """History informs the exit decision, but never selects a cancel target.

        The selected RunRecord is newer than its list entry after a cancel
        response, so ignore that entry instead of reviving its old state.
        """
        server_id = state.get('server_instance_id')
        selected_id = (state.get('run') or {}).get('run_id')
        return [run for run in (state.get('runs') or [])
                if isinstance(run, dict) and server_id and run.get('server_instance_id') == server_id
                and run.get('run_id') and run.get('run_id') != selected_id
                and run.get('state') in ('queued', 'preparing', 'running', 'cancelling')]

    def _show_photo_exit(self, state):
        run = state.get('run') or {}
        self.photo_exit_target = (state.get('server_instance_id'), run.get('run_id'))
        self.photo_session_target = (state.get('server_instance_id'), (state.get('session') or {}).get('session_id'))
        dialog = self.photo_dialog = QDialog(self.window)
        language = _locale.language()
        dialog.setProperty('efantas_language', language)
        def ui(key, fallback): return _ui(key, fallback, locale=language)
        dialog.setObjectName('photo-exit-dialog')
        dialog.setWindowTitle(ui('photo_title', 'Analysis, capture and app exit'))
        dialog.setMinimumWidth(440)
        layout = QVBoxLayout(dialog)
        title = QLabel(ui('photo_heading', 'Review the work in progress.'))
        title.setWordWrap(True)
        layout.addWidget(title)
        self.photo_detail = QLabel()
        self.photo_detail.setWordWrap(True)
        self.photo_detail.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.photo_detail)
        self.photo_stop = QPushButton(ui('photo_stop_exit', 'Stop current analysis and exit'))
        self.photo_stop.setObjectName('photo-exit-stop')
        self.photo_stop.clicked.connect(lambda: self._stop_photo_for_exit())
        layout.addWidget(self.photo_stop)
        self.photo_session_stop = QPushButton(ui('photo_session_stop', 'Stop current capture session'))
        self.photo_session_stop.setObjectName('photo-exit-session-stop')
        self.photo_session_stop.clicked.connect(lambda: self._stop_capture_for_exit())
        layout.addWidget(self.photo_session_stop)
        minimize = QPushButton(ui('minimize_analysis', 'Keep analyzing and minimize'))
        minimize.setObjectName('photo-exit-minimize')
        minimize.clicked.connect(lambda: (dialog.reject(), self.window.showMinimized()))
        layout.addWidget(minimize)
        exit_only = QPushButton(ui('exit_only', 'Exit app only'))
        exit_only.setObjectName('photo-exit-only')
        exit_only.clicked.connect(lambda: self._exit_only())
        layout.addWidget(exit_only)
        back = QPushButton(ui('back', 'Go back'))
        back.setObjectName('photo-exit-back')
        back.clicked.connect(dialog.reject)
        layout.addWidget(back)
        dialog.finished.connect(lambda result: self._photo_dismissed(result))
        self._update_photo_exit(state)
        # Go back becomes the default and takes focus: in a window of its own, Enter would otherwise press the first
        # button, which stops the analysis.
        _inline.present_window(dialog, self.window, focus=back)

    def _photo_dismissed(self, _):
        dialog, self.photo_dialog = self.photo_dialog, None
        self.photo_exit_pending = False
        self.photo_exit_target = None
        self.photo_session_target = None
        if dialog:
            dialog.deleteLater()

    @Slot(str)
    def photo_changed(self, raw):
        if self.closed or not self.photo_dialog:
            return
        self._update_photo_exit()

    def _update_photo_exit(self, state=None):
        if not self.photo_dialog:
            return
        language = self.photo_dialog.property('efantas_language')
        def ui(key, fallback): return _ui(key, fallback, locale=language)
        state = state or self._photo_state() or {}
        run = state.get('run') or {}
        same = self.photo_exit_target == (state.get('server_instance_id'), run.get('run_id'))
        terminal = run.get('state') in ('succeeded', 'failed', 'cancelled', 'interrupted')
        session = state.get('session') or {}
        same_session = self.photo_session_target == (state.get('server_instance_id'), session.get('session_id'))
        self.photo_session_stop.setVisible(self._capture_active(state) or bool(state.get('session_uncertain')))
        self.photo_session_stop.setEnabled(bool(same_session and session.get('session_id')
                                               and session.get('state') in ('starting', 'active', 'stalled')
                                               and state.get('can_write') and not state.get('busy')
                                               and not state.get('session_uncertain') and not state.get('pending_command')))
        self.photo_stop.setEnabled(bool(same and run.get('run_id')
                                       and run.get('state') in ('queued', 'preparing', 'running', 'cancelling')
                                       and state.get('can_write') and not state.get('busy')
                                       and not state.get('pending_command') and not self.photo_exit_pending))
        if not same:
            message = ui('photo_changed', 'The work you were reviewing has changed. Go back and check the current analysis.')
        elif self.photo_exit_pending:
            message = ui('photo_stop_pending', 'Checking the stop result. The app stays open until the stop is confirmed.')
        elif state.get('pending_command'):
            message = ui('photo_command_pending', 'Checking whether the server handled the request. Review the result on the analysis screen.')
        elif self._other_active_photo_runs(state) and run.get('state') not in ('queued', 'preparing', 'running', 'cancelling'):
            message = ui('other_analysis_running', 'An analysis is running on the server. Go back and select the work to stop in the run history. Minimize the app to keep analyzing. Server work may continue if you exit only the app.')
        else:
            message = ui('photo_server_work', 'Analysis is running on the server. Minimize the app to keep checking results. Server work may continue if you exit only the app.')
        if state.get('error'):
            message += '\n' + str(state['error'].get('message') or '')
        if self._capture_active(state):
            message += '\n' + ui('capture_separate', 'Stopping screen or camera capture is separate from stopping analysis. Stop capture, then check server status. If you exit only the app, capture may continue until the server stops it automatically.')
        if self._quick_active(state):
            message += '\n' + ui('quick_answer_running', 'The external AI is preparing a quick answer. The server cannot cancel this work. Exiting the app does not cancel the transfer or charges.')
        if state.get('session_uncertain'):
            message += '\n' + ui('session_uncertain', 'The capture request result is not confirmed. Go back and refresh the session list. The same request has not been sent again.')
        self.photo_detail.setText(message)
        if same and terminal and self.photo_exit_pending:
            self.photo_exit_pending = False
            self.photo_dialog.accept()
            # An independent live search may still need its own exit decision.
            QTimer.singleShot(0, self.requestExit)

    def _stop_capture_for_exit(self):
        state = self._photo_state() or {}
        session = state.get('session') or {}
        if (not self.photo_dialog or not self.photo_session_stop.isEnabled()
                or self.photo_session_target != (state.get('server_instance_id'), session.get('session_id'))):
            return
        self.window.photo_tasks.stopSession()
        self._update_photo_exit()

    def _stop_photo_for_exit(self):
        state = self._photo_state() or {}
        run = state.get('run') or {}
        if (not self.photo_dialog or self.photo_exit_pending or not self.photo_stop.isEnabled()
                or self.photo_exit_target != (state.get('server_instance_id'), run.get('run_id'))):
            return
        self.photo_exit_pending = True
        self.window.photo_tasks.cancelRun()
        self._update_photo_exit()

    @Slot()
    def minimize(self):
        if self.local_llm_dialog: self.local_llm_dialog.reject()
        if self.dialog: self.dialog.reject()
        self.window.showMinimized()

    @Slot()
    def cancelPreparation(self, exit_when_done=False):
        if self.closed or self.busy: return
        if self.window.prompt_flow: self.window.prompt_flow.cancel()
        self.cancel_exit_wait = exit_when_done
        self._message('flow_cancelled', _copy('lifecycle.native.flow_cancelled', 'The next steps were cancelled. The app keeps checking the results of work already sent to the server.'))
        self.refresh()

    @Slot()
    def requestCancelDeployment(self):
        if not self.closed: self._dialog(False)

    def _cancel_deployment(self, exiting=False):
        if not self.chain or not self.chain.can_cancel_deployment(): return
        if self.window.prompt_flow: self.window.prompt_flow.cancel()
        self.cancel_exit_wait = exiting
        self.chain.cancelDeployment()
        self.refresh()

    def _stop(self, exiting):
        report = self.snapshot()
        if (not report['can_stop'] or (report['generation'], report['query_id']) != self.confirmed
                or self.confirmed_source != self._source_identity()): return
        if self.window.prompt_flow: self.window.prompt_flow.cancel()
        self.busy, self.exit_after = True, exiting
        self._message('stop_requesting', _copy('lifecycle.native.stop_requesting', 'Checking the confirmed search again and requesting a stop.'))
        self.chain.workflow_owner = self
        self.chain.prepare(json.dumps({'action': 'stop_search', 'expected_generation': report['generation']}), owner=self)
        self.refresh()

    @Slot(str)
    def command_changed(self, raw):
        if self.closed: return
        value = json.loads(raw)
        if not self.busy or self.chain.workflow_owner is not self:
            self.refresh(); return
        if value.get('action') != 'stop_search': return
        if value.get('message'):
            self._clear_message()
            self.message = value['message']
        else:
            self._message('stop_checking', _copy('lifecycle.native.stop_checking', 'Checking stop result'))
        if value.get('outcome') == 'review':
            review = value.get('review') or {}
            baseline = (review.get('command') or {}).get('baseline') or {}
            if ((baseline.get('generation'), baseline.get('query_id')) != self.confirmed
                    or self.confirmed_source != self._source_identity()):
                self._message('stop_search_changed', _copy('lifecycle.native.stop_search_changed', 'The search has changed. Review it again.'))
                self._release(); return
            self.chain.submit(review['token'], owner=self)
            return
        if value.get('outcome') in ('stopped', 'rejected', 'stop_failed') and not value.get('unresolved'):
            close = self.exit_after and value['outcome'] == 'stopped'
            self._release()
            if close: QTimer.singleShot(0, self.finish_exit)
        self.refresh()

    def _release(self):
        self.busy = self.exit_after = False
        if self.chain and self.chain.workflow_owner is self:
            self.chain.workflow_owner = None
            self.chain.review = None
            QTimer.singleShot(0, self.chain._emit)

    def _exit_only(self):
        from PySide6.QtWidgets import QMessageBox
        parent = self.local_llm_dialog or self.photo_dialog or self.dialog
        language = _locale.language(parent.property('efantas_language') if parent else None)
        result = _inline.question(parent, _ui('exit_only', 'Exit app only', locale=language),
            _ui('exit_only_question', 'Exit without checking whether the search or deployment has stopped. Server work may continue, and the app stops its remaining steps. If screen capture is active, the screen stops being sent. Exit only the app?', locale=language),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if result == QMessageBox.StandardButton.Yes: self.finish_exit()

    def finish_exit(self):
        if self.in_close_event:
            # Qt ignores a close() made while the window handles its close event (the window's close button, Alt+F4,
            # the taskbar): close on the next turn of the event loop, after that event.
            QTimer.singleShot(0, self.finish_exit)
            return
        setup=getattr(self.window,'setup_client',None)
        if setup and setup.phase=='installing':
            self._message('setup_installing', _copy('lifecycle.native.setup_installing', 'The analysis environment is being prepared. You can exit the app when preparation is complete.'));self.refresh();return
        self.window.exit_approved = True
        if not self.window.close() or self.window.isVisible():
            # The window did not close: an approval left behind would let the next close skip the work review.
            self.window.exit_approved = False

    def close(self):
        self.closed = True; self.timer.stop()
        if self.local_llm_dialog: self.local_llm_dialog.reject()
        if self.photo_dialog: self.photo_dialog.reject()
        if self.dialog: self.dialog.reject()
        if self.close_dialog: self.close_dialog.reject()
        self._release()
