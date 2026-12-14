"""Native input selection and receipt-tracked video delivery."""
import json
import os
from pathlib import Path
import re
import time
from PySide6.QtCore import QObject, Signal, Slot, Qt, QTimer
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton, QLineEdit, QDialogButtonBox, QFileDialog, QProgressBar, QMessageBox

from importlib.util import spec_from_file_location, module_from_spec
_spec = spec_from_file_location('efantas_input_transfer', Path(__file__).with_name('input_transfer.py'))
_transfer = module_from_spec(_spec); _spec.loader.exec_module(_transfer)


from importlib.util import module_from_spec as _module_from_spec, spec_from_file_location as _spec_from_file_location
from pathlib import Path as _InlinePath
_inline_spec = _spec_from_file_location('efantas_inline_dialogs', _InlinePath(__file__).with_name('inline_dialogs.py'))
_inline = _module_from_spec(_inline_spec); _inline_spec.loader.exec_module(_inline)
_selection_spec = _spec_from_file_location('efantas_selection_list', _InlinePath(__file__).with_name('selection_list.py'))
_selection = _module_from_spec(_selection_spec); _selection_spec.loader.exec_module(_selection)


_locale_spec = spec_from_file_location('efantas_source_picker_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec); _locale_spec.loader.exec_module(_locale)

def _ui(key, fallback, values=None, *, locale=None):
    return _locale.text('source_picker.' + key, values, locale=locale, fallback=fallback)

def server_sources(state, runtime, catalog=None, *, locale=None):
    """Only advertised inputs; a loopback API does not mean a local inference runtime."""
    ui = lambda key, fallback: _ui(key, fallback, locale=locale)
    result = []
    if catalog is not None and 'inputs' in catalog:
        for row in catalog.get('inputs', []):
            if not isinstance(row, dict) or not isinstance(row.get('source_id'), str): continue
            ready = row.get('available') is True and isinstance(row.get('runner_input'), str)
            result.append({'label': {'camera':ui('camera', 'Camera'), 'file':ui('video_file', 'Video file'), 'stream':ui('node_title', 'Camera stream')}.get(row.get('type'), ui('input', 'Input')) + ' · ' + str(row.get('name') or row['source_id']),
                           'input_type':row.get('type'), 'source_id':row['source_id'], 'source':row.get('runner_input') or '', 'kind':'catalog', 'usable':ready,
                           'reason':'' if ready else ui('input_unavailable', 'This input is currently unavailable. Refresh the list.')})
        return result[:128]
    source = state.get('source')
    if isinstance(source, str) and source.strip():
        result.append({'label':ui('current_source', "Use the server's current video source"), 'source':source, 'kind':'server', 'usable':True})
    search = state.get('search') if isinstance(state.get('search'), dict) else {}
    channels = search.get('channels') if isinstance(search.get('channels'), list) else []
    for channel in channels:
        if not isinstance(channel, dict): continue
        value = channel.get('source')
        if isinstance(value, str) and value.strip() and value != source:
            result.append({'label':str(channel.get('id') or ui('previous_video', 'Previous video')) + ' · ' + value, 'source':value, 'kind':'server', 'usable':True})
    rt = runtime.get('runtime') if isinstance(runtime.get('runtime'), dict) else {}
    cameras = rt.get('cameras') if isinstance(rt.get('cameras'), list) else []
    for value in cameras:
        if isinstance(value, str) and re.fullmatch(r'/dev/video[0-9]+', value):
            # The existing runner's camera input format is an index, not a PC path.
            number = value.removeprefix('/dev/video')
            result.append({'label':ui('analysis_camera', 'Camera on the analysis device: ') + number + ui('listed_camera', ' · Found in the device list'),
                           'source':number, 'input_type':'camera', 'kind':'server', 'usable':True})
    return result[:64]


class SourceDialog(QDialog):
    def __init__(self, state, runtime, help_module, settings, parent=None, *, catalog=None, client=None):
        super().__init__(parent)
        self.locale = _locale.language()
        self.setProperty('efantas_language', self.locale)
        self.catalog, self.client = catalog, client
        self.selection = None
        self.state, self.runtime = state, runtime
        self.setWindowTitle(self._ui('title', 'Choose the video for device search')); self.resize(700, 610)
        self.setMinimumSize(540, 480)
        box = QVBoxLayout(self)
        heading = QLabel(self._ui('title', 'Choose the video for device search')); heading.setStyleSheet('font-size:22px;font-weight:600;'); box.addWidget(heading)
        rt = runtime.get('runtime') if isinstance(runtime.get('runtime'), dict) else {}
        target = str(rt.get('host') or rt.get('id') or self._ui('unchecked', 'Not checked yet'))
        self.target = QLabel(self._ui('connected_device', 'Connected analysis device: ') + target + ' · ' + str(rt.get('status') or self._ui('unknown_status', 'Status not checked')))
        self.target.setTextFormat(Qt.TextFormat.PlainText); self.target.setWordWrap(True); box.addWidget(self.target)
        self.help_panel = QLabel(); self.help_panel.help_delay = lambda: settings.term_help_delay; self.help_panel.setWordWrap(True); self.help_panel.setMinimumHeight(62)
        self.help_panel.setStyleSheet('padding:10px;border-radius:6px;')
        self.mode = help_module.InlineChoice()
        for title, key in [(self._ui('server_option', 'Camera or video on the connected device'), 'server'), (self._ui('camera_option', 'Live camera on this PC'), 'camera'),
                           (self._ui('screen_option', 'Screen capture on this PC'), 'screen'), (self._ui('local_file', 'Video file on this PC'), 'file'), (self._ui('node_option', 'Camera stream from another device'), 'node'), (self._ui('manual_option', 'Enter a video address'), 'manual')]:
            self.mode.addItem(title, key)
        self.mode.configure_help({
            'server':self._ui('server_help', 'Videos and cameras advertised by the analysis server. Whether a listed camera is receiving video is checked after analysis starts.'),
            'camera':self._ui('camera_help', 'Cameras connected to the PC running this app. Listing them does not turn them on or send video. Remote analysis needs a separate video transfer feature.'),
            'screen':self._ui('screen_help', 'Use a display, window or selected region as live video. This requires an analysis server on the same PC. Video is sent only after you start capture.'),
            'file':self._ui('file_help', 'Choose a video on this PC. Send it to the analysis device and wait for validation before device search. Maximum size: 2 GB.'),
            'node':self._ui('node_help', 'The camera device sends video to the connected PC server for analysis. The camera device needs SSH and streaming tools; stop its device search first.'),
            'manual':self._ui('manual_help', 'Enter a video path or stream address the analysis device can read. Entering a PC path does not copy its file to a remote device.')}, self.help_panel, lambda:settings.term_help)
        box.addWidget(self.mode)
        self.note = QLabel(); self.note.setWordWrap(True); box.addWidget(self.note)
        self.list = _selection.ExplicitSelectionList(); self.list.setAccessibleName(self._ui('sources', 'Video sources')); box.addWidget(self.list, 1)
        self.list.setWordWrap(True); self.list.setSpacing(5)
        self.list.setStyleSheet('QListWidget::item {padding:12px 10px;min-height:32px;}')
        self.list.selectionMade.connect(lambda: self.picked(self.list.currentItem()))
        self.file_button = QPushButton(self._ui('choose_file', 'Choose a video file…')); self.file_button.clicked.connect(self.pick_file); box.addWidget(self.file_button)
        self.screen_button = QPushButton(self._ui('choose_screen', 'Choose a screen to capture…')); self.screen_button.clicked.connect(lambda: self.client.chooseScreen(self.runtime) if self.client else None); box.addWidget(self.screen_button)
        self.screen_stop = QPushButton(self._ui('stop_screen', 'Stop screen capture')); self.screen_stop.clicked.connect(lambda: self.client.capture.stopCapture() if self.client else None); box.addWidget(self.screen_stop)
        self.manual = QLineEdit(); self.manual.setPlaceholderText(self._ui('path_placeholder', 'Video path or stream address readable by the analysis device'))
        self.manual.setMaxLength(4096); self.manual.textChanged.connect(self.manual_changed); box.addWidget(self.manual)
        self.node_host = QLineEdit(); self.node_host.setPlaceholderText(self._ui('ssh_placeholder', 'Camera device SSH address: user@device')); box.addWidget(self.node_host)
        self.node_start = QPushButton(self._ui('connect_node', 'Connect camera stream')); self.node_start.clicked.connect(lambda: self.client.stream('start', self.node_host.text().strip()) if self.client else None); box.addWidget(self.node_start)
        self.node_stop = QPushButton(self._ui('stop_node', 'Stop the camera stream started by this app')); self.node_stop.clicked.connect(lambda: self.client.stream('stop') if self.client else None); box.addWidget(self.node_stop)
        self.upload_button = QPushButton(self._ui('send_file', 'Send file to the analysis device')); self.upload_button.clicked.connect(self.upload); box.addWidget(self.upload_button)
        self.progress = QProgressBar(); self.progress.hide(); box.addWidget(self.progress)
        self.cancel_upload = QPushButton(self._ui('cancel_transfer', 'Cancel video transfer')); self.cancel_upload.clicked.connect(lambda: self.client.cancelUpload() if self.client else None); box.addWidget(self.cancel_upload)
        self.status = QLabel(); self.status.setTextFormat(Qt.TextFormat.PlainText); self.status.setWordWrap(True); box.addWidget(self.status)
        box.addWidget(self.help_panel)
        export = QPushButton(self._ui('export', "Save this server's connection file…"))
        export.clicked.connect(lambda: self.client.exportConnection() if self.client else None)
        export.setEnabled(client is not None); box.addWidget(export)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(self._ui('cancel', 'Cancel'))
        self.buttons.accepted.connect(self.accept); self.buttons.rejected.connect(self.reject); box.addWidget(self.buttons)
        self.mode.currentIndexChanged.connect(self.changed)
        self.changed()

    def _ui(self, key, fallback, values=None):
        return _ui(key, fallback, values, locale=self.locale)

    def changed(self):
        kind = self.mode.currentData(); self.selection = None; self.items = []; self.list.clear(); self.status.clear()
        self.list.setVisible(kind in ('server','camera')); self.file_button.setVisible(kind == 'file'); self.manual.setVisible(kind == 'manual')
        self.screen_button.setVisible(kind == 'screen'); self.screen_stop.setVisible(kind == 'screen')
        screen_ok = bool(self.client and self.client.capture_allowed(self.runtime))
        self.screen_button.setEnabled(bool(screen_ok and not self.client.capture.active))
        self.screen_stop.setEnabled(bool(self.client and self.client.capture.active))
        for widget in (self.node_host, self.node_start, self.node_stop): widget.setVisible(kind == 'node')
        self.upload_button.setVisible(kind == 'file'); self.upload_button.setEnabled(False)
        self.cancel_upload.setVisible(bool(self.client and self.client.transfer.busy))
        local = (self.runtime.get('runtime') or {}).get('host') in ('local','localhost','pc-local')
        self.node_start.setEnabled(bool(local and self.client and self.client.allow_transfer))
        self.node_stop.setEnabled(bool(local and self.client and self.client.allow_transfer))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(self._ui('use_video', 'Use this video') if kind in ('server','manual') else self._ui('save_camera', 'Save camera selection'))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        if kind == 'server':
            self.items = server_sources(self.state, self.runtime, self.catalog, locale=self.locale)
            if isinstance(self.catalog, dict) and self.catalog.get('error'):
                self.note.setText(self._ui('sources_failed', "Could not load the analysis device's video list. This does not mean no camera exists. Check the server connection and runtime, then reopen this screen."))
                self.status.setText(self._ui('server_response', 'Server response: ') + str(self.catalog['error'])[:500])
            elif self.catalog is not None and self.catalog.get('inputs') == []:
                self.note.setText(self._ui('no_server_sources', 'No camera or video file was found on the analysis device. Check the USB connection, then reopen this screen.'))
            else:
                self.note.setText(self._ui('previous_sources', "Videos you used before are listed here. Cameras are the server's last known list; whether they are receiving video is checked after device search starts.") if self.items else self._ui('no_sources', 'Could not get video sources from the server. Check the connection or enter a video address.'))
        elif kind == 'camera':
            same_pc = bool(self.client and self.client.same_pc and local)
            camera_rows = [r for r in server_sources(self.state, self.runtime, self.catalog, locale=self.locale) if r.get('input_type') == 'camera']
            if same_pc:
                self.items = camera_rows
                self.note.setText(self._ui('local_cameras', 'USB and built-in cameras found by the analysis server on this PC. Choose the camera to use.') if camera_rows else self._ui('no_local_cameras', 'The PC server found no camera. Check the USB connection and camera permissions, then reopen this screen.'))
                if isinstance(self.catalog, dict) and self.catalog.get('error'):
                    self.note.setText(self._ui('local_cameras_failed', 'Could not load cameras from the PC server. This does not mean no camera exists. Check the connection and runtime, then reopen this screen.'))
                    self.status.setText(self._ui('server_response', 'Server response: ') + str(self.catalog['error'])[:500])
                self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(self._ui('use_camera', 'Use this camera'))
                for item in self.items: self.list.addItem(item['label'])
                return
            try:
                from PySide6.QtMultimedia import QMediaDevices
                self.items = [{'label':device.description(), 'camera_id':bytes(device.id()).hex(), 'kind':'camera', 'usable':False,
                               'reason':self._ui('camera_transfer_unavailable', "Sending this PC's camera to the analysis device is not supported here. Choose a camera or video on the connected device to start analysis.")}
                              for device in QMediaDevices.videoInputs()]
                self.note.setText(self._ui('camera_saved_only', 'The camera selection is saved on this PC. Sending its video to the analysis device is not supported here.') if self.items else self._ui('no_pc_camera', 'No camera was found on this PC. Check its connection and operating system permissions.'))
            except (ImportError, RuntimeError):
                self.note.setText(self._ui('camera_list_unavailable', "Could not read this PC's camera list. Use a camera on the connected device or choose a video file."))
        elif kind == 'screen':
            self.note.setText(self._ui('capture_available', 'Choose a screen, then start capture. Models on this PC analyze it; view the result in live monitoring.') if screen_ok else self._ui('capture_unavailable', 'Connect locally to an analysis server on this PC and enable device search. Sending the screen to a remote or SSH-connected server is not supported here.'))
        elif kind == 'file':
            self.note.setText(self._ui('file_transfer_help', 'Choose a video and send it to the analysis device. You can use it for device search after validation.'))
        elif kind == 'node':
            self.note.setText(self._ui('node_pc_runtime', "Analysis runs on this server's PC runtime. Stop device search on the camera device first.") if local else self._ui('node_pc_required', 'Connect to a local PC analysis server. Sending a PC camera to an embedded analysis device is not supported here.'))
        else:
            self.note.setText(self._ui('manual_help_note', 'A file on the analysis device, or a video address it can access. Use the list above if you do not know the address.'))
            self.manual_changed()
        for item in self.items: self.list.addItem(item['label'])

    def picked(self, _item):
        index = self.list.currentRow()
        if 0 <= index < len(self.items):
            self.selection = self.items[index]; self.status.setText(self.selection.get('reason') or self.selection['label'])
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(self.selection.get('usable', False) or self.selection.get('kind') == 'camera')
        else:
            self.selection = None
            self.status.clear()
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def manual_changed(self):
        if self.mode.currentData() != 'manual': return
        value = self.manual.text().strip()
        self.selection = {'label':self._ui('custom_source', 'Custom video source'), 'kind':'manual', 'source':value, 'usable':True} if value else None
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(value))

    def pick_file(self):
        path, _ = _inline.get_open_file_name(self, self._ui('local_file', 'Video file on this PC'), '', self._ui('file_filter', 'Videos (*.mp4 *.mkv *.avi *.mov *.webm *.m4v);;All files (*)'))
        if path and Path(path).is_file():
            self.selection = {'label':Path(path).name, 'path':path, 'kind':'file', 'usable':False,
                'reason':self._ui('file_unsent', 'This file has not been sent yet. Send it to the analysis device and wait for validation before using it.')}
            self.status.setText(Path(path).name + '\n' + self.selection['reason'])
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            self.upload_button.setEnabled(bool(self.client and self.client.allow_transfer and not self.client.transfer.busy))

    def upload(self):
        if self.client and self.selection and self.selection.get('path'):
            self.upload_button.setEnabled(False)
            self.client.transfer.upload(self.selection['path'])

    def transfer_changed(self, value):
        message = value.get('message') or ''
        key = value.get('message_key') or getattr(message, 'message_key', '')
        self.status.setText(_locale.text(key, locale=self.locale, fallback=str(message)) if key else str(message))
        self.progress.setVisible(bool(value.get('busy'))); self.cancel_upload.setVisible(bool(value.get('busy')))
        total, sent = value.get('total') or 0, value.get('bytes') or 0
        self.progress.setRange(0, 100 if total else 0)
        if total: self.progress.setValue(min(100, int(sent*100/total)))
        self.file_button.setEnabled(not value.get('busy'))

    def accept(self):
        if self.selection: super().accept()


class SourceClient(QObject):
    inlineChanged = Signal(str)
    stateChanged = Signal(str)

    def __init__(self, api, path, help_module, settings, parent=None):
        super().__init__(parent)
        self.api, self.path, self.help_module, self.settings = api, Path(path), help_module, settings
        self.selection = None; self.dialog = None; self.closed = self.busy = False; self.epoch = 0; self.replies = []
        profile = getattr(parent, 'connection_profile', None) or {}
        self.same_pc = not getattr(parent, 'connection_transport', None) and profile.get('method') == 'local'
        self.message = ''; self.upload_state = {}; self.node_busy = False
        self.inline_rows=[];self.inline_runtime={};self.inline_phase='idle';self.inline_error='';self.inline_file=None;self.open_after_inline=False
        self.catalog_at = 0; self.catalog_busy = False
        self.allow_transfer = bool(getattr(getattr(parent, 'chain_client', None), 'allow_search', False))
        spec = spec_from_file_location('efantas_screen_capture', Path(__file__).with_name('screen_capture.py'))
        self.capture_module = module_from_spec(spec); spec.loader.exec_module(self.capture_module)
        self.capture = self.capture_module.ScreenCapture(parent)
        # Lambdas, not Slots: the capture, transfer and dialog events below are not page calls. As Slots the page could
        # call them, and a dict Slot called from the page with another type crashes the app.
        self.capture.ready.connect(lambda selected: self.screen_ready(selected))
        self.capture.ended.connect(lambda message: self.screen_ended(message))
        self.screen_observed = False
        if hasattr(api, 'snapshotReady'): api.snapshotReady.connect(self.observe_screen)
        self.transfer = _transfer.InputTransfer(api, self.path.with_suffix('.upload.json'), self)
        self.transfer.changed.connect(lambda value: self.transfer_changed(value))
        self.transfer.completed.connect(lambda value: self.uploaded(value))
        try:
            data = json.loads(self.path.read_text())
            if data.get('origin') == api.identity and isinstance(data.get('selection'), dict):
                selected = data['selection']
                if selected.get('kind') in ('server','manual','camera','file','catalog','screen') and isinstance(selected.get('label'), str):
                    if selected['kind'] in ('server','manual') and isinstance(selected.get('source'), str) and 0 < len(selected['source']) <= 4096:
                        self.selection = {**selected, 'usable':True}
                    elif selected['kind'] == 'catalog':
                        self.selection = {**selected, 'usable':False, 'reason':_ui('recheck_after_connect', 'Check the input list again after connecting.')}
                    elif selected['kind'] in ('camera','file'):
                        self.selection = {**selected, 'usable':False}
                    elif selected['kind'] == 'screen':
                        self.selection = {'kind':'screen', 'label':selected['label'], 'usable':False, 'reason':_ui('capture_restart', 'Start screen capture again. The app does not capture automatically at startup.')}
        except (OSError, ValueError, TypeError, AttributeError): pass
        if hasattr(api, 'connectionChanged'): api.connectionChanged.connect(self.connection)

    @Slot()
    def refresh(self):
        self.stateChanged.emit(json.dumps({'selection':self.selection, 'busy':self.busy or self.transfer.busy or self.node_busy, 'upload':self.upload_state, 'message':self.message}, ensure_ascii=False))

    def publish_inline(self):
        self.inlineChanged.emit(json.dumps({'phase':self.inline_phase,'error':self.inline_error,
            'rows':[{'id':str(i),'label':r['label'],'type':r.get('input_type','file'),'usable':r.get('usable',False),
                     'reason':str(r.get('reason') or '')[:500],
                     'selected':bool(self.selection and (r.get('source_id') == self.selection.get('source_id') if r.get('source_id') else r.get('source') == self.selection.get('source')))} for i,r in enumerate(self.inline_rows)],
            'host':(self.inline_runtime.get('runtime') or {}).get('host',''),
            'screen_allowed':self.capture_allowed(self.inline_runtime),
            'file':self.inline_file.name if self.inline_file else None},ensure_ascii=False))

    @Slot()
    def loadInline(self):
        if self.closed or self.busy or self.dialog or self.transfer.busy:return
        if not self.api.running or not self.api.transport_available:return
        self.busy=True;self.epoch+=1;epoch=self.epoch
        self.inline_rows=[];self.inline_phase='loading';self.inline_error='';self.publish_inline();self.refresh()
        values={};pending={'/api/state','/api/runtime','/api/device/inputs?refresh=1'}
        def received(path,ok,body,status):
            if self.closed or epoch!=self.epoch:return
            try:value=json.loads(body) if ok and status==200 else {'error':_ui('invalid_connection', 'Could not confirm the connection response.')}
            except (ValueError,TypeError):value={'error':_ui('unreadable_list', 'Could not read the video list response.')}
            values[path]=value if isinstance(value,dict) else {'error':_ui('invalid_list', 'Check the video list response format.')}
            pending.discard(path)
            if pending:return
            self.replies=[];self.busy=False
            self.inline_runtime=values['/api/runtime'];catalog=values['/api/device/inputs?refresh=1']
            self.inline_error=str(catalog.get('error') or '')[:500]
            self.inline_rows=server_sources(values['/api/state'],self.inline_runtime,catalog) if not self.inline_error else []
            self.inline_phase='error' if self.inline_error else 'ready'
            self.publish_inline();self.refresh()
            if self.open_after_inline:
                self.open_after_inline=False;QTimer.singleShot(0,self.choose)
        for path in tuple(pending):
            self.replies.append(self.api._get(path,lambda ok,body,status,path=path:received(path,ok,body,status),limit=2*1024*1024))

    @Slot(str)
    def selectInline(self, identity):
        if self.closed or self.busy or self.inline_phase!='ready' or self.transfer.busy:return
        try:row=self.inline_rows[int(identity)] if identity.isdigit() else None
        except (IndexError,ValueError):return
        if row and row.get('usable'):self.remember(row)

    @Slot()
    def pickInlineFile(self):
        if self.closed or self.busy or self.transfer.busy:return
        path,_=_inline.get_open_file_name(self.parent(),_ui('pick_file', 'Choose a video'),'',_ui('file_filter', 'Videos (*.mp4 *.mkv *.avi *.mov *.webm *.m4v);;All files (*)'))
        if path and Path(path).is_file():self.inline_file=Path(path);self.publish_inline()

    @Slot()
    def sendInlineFile(self):
        if self.closed or not self.allow_transfer or not self.inline_file or self.transfer.busy:return
        self.transfer.upload(str(self.inline_file))

    @Slot()
    def captureInline(self):
        if self.closed or self.busy:return
        self.chooseScreen(self.inline_runtime)

    @Slot()
    def choose(self):
        if not self.closed and self.busy and self.inline_phase=='loading':
            self.open_after_inline=True;return
        if self.closed or self.busy or self.dialog: return
        blocker = getattr(self.parent(), 'connection_blocker', lambda:'')()
        if blocker:
            self.message = blocker; self.refresh(); return
        if not self.api.running or not self.api.transport_available:
            self.message = _ui('check_connection', 'Check the device connection first.'); self.refresh(); return
        self.busy = True; self.message = _ui('checking_sources', 'Checking connected devices and video sources…'); self.refresh()
        self.epoch += 1; epoch = self.epoch; values = {}; pending = {'/api/state','/api/runtime','/api/device/inputs?refresh=1'}
        def receive(path, ok, body, status):
            if self.closed or epoch != self.epoch: return
            try: value = json.loads(body) if ok else {}
            except (ValueError, TypeError): value = {}
            values[path] = value if isinstance(value, dict) else {}
            pending.discard(path)
            if pending: return
            self.replies = []; self.busy = False; self.message = ''; self.refresh()
            dialog = SourceDialog(values['/api/state'], values['/api/runtime'], self.help_module, self.settings, self.parent(), catalog=values.get('/api/device/inputs?refresh=1'), client=self)
            self.dialog = dialog
            dialog.finished.connect(lambda result: self.finished(result)); _inline.present_dialog(dialog, self.parent())
        for path in tuple(pending):
            reply = self.api._get(path, lambda ok, body, status, path=path:receive(path, ok, body, status), limit=2*1024*1024)
            self.replies.append(reply)

    def finished(self, result):
        dialog, self.dialog = self.dialog, None
        if dialog is None: return
        if result and not self.closed and dialog.selection:
            self.remember(dialog.selection)
        dialog.deleteLater()

    def remember(self, selected):
        # Choosing the next input must not cut off a currently running screen search.
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix('.tmp')
            saved = {'kind':'screen', 'label':selected['label'], 'usable':False} if selected.get('kind') == 'screen' else selected
            temp.write_text(json.dumps({'origin':self.api.identity,'selection':saved}, ensure_ascii=False), encoding='utf-8')
            os.replace(temp, self.path)
            self.selection = selected; self.message = selected.get('reason') or _ui('selection_saved', 'Video selection saved. Prepare the execution plan.')
        except OSError: self.message = _ui('selection_save_failed', 'Could not save the video selection. Check the app data folder.')
        self.publish_inline(); self.refresh()

    def capture_allowed(self, runtime):
        return self.allow_transfer and self.capture_module.local_capture_allowed(self.same_pc, self.api.origin, runtime)

    def chooseScreen(self, runtime):
        if self.closed or not self.capture_allowed(runtime): return
        self.capture.choose()

    def screen_ready(self, selected):
        if self.closed: return
        def received(ok, body, status):
            if self.closed or not self.capture.active or self.capture.stream.url != selected['source']: return
            try: runtime = json.loads(body) if ok and status == 200 else {}
            except (ValueError, TypeError): runtime = {}
            if not self.capture_allowed(runtime):
                self.capture.stop(_ui('capture_host_unconfirmed', 'Capture stopped because the analysis device could not be confirmed to be on this PC.')); return
            self.screen_observed = False; self.remember(selected)
            if self.selection != selected:
                self.capture.stop(_ui('capture_save_failed', 'Capture stopped because the screen selection could not be saved.')); return
            if self.dialog:
                self.dialog.selection = selected; self.dialog.accept()
        self.api._get('/api/runtime', received)

    def screen_ended(self, message):
        if self.closed: return
        if self.selection and self.selection.get('kind') == 'screen':
            self.selection = {**self.selection, 'usable':False, 'reason':message}
        self.message = message; self.refresh()
        if self.dialog and self.dialog.mode.currentData() == 'screen':
            self.dialog.selection = None
            self.dialog.status.setText(message)
            self.dialog.screen_button.setEnabled(self.capture_allowed(self.dialog.runtime))
            self.dialog.screen_stop.setEnabled(False)
            self.dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    @Slot(str)
    def observe_screen(self, raw):
        if not self.capture.active: return
        try:
            state = json.loads(raw)['state']; search = state.get('search') or {}
            sources = [state.get('source'), *[c.get('source') for c in search.get('channels', []) if isinstance(c, dict)]]
            ours = self.capture.stream.url in sources
            status = search.get('status')
            if ours and status in ('running','deploying'): self.screen_observed = True
            if self.screen_observed and (not ours or status in ('stopped','ended','error')):
                self.capture.stop(_ui('capture_search_ended', 'Screen capture stopped because its device search stopped or changed.'))
        except (ValueError, KeyError, TypeError, AttributeError): pass

    @Slot(str)
    def connection(self, raw):
        if self.closed: return
        try: ready = json.loads(raw).get('status') == 'ready'
        except (ValueError, AttributeError): return
        if not ready and self.capture.active: self.capture.stop(_ui('capture_disconnected', 'Screen capture stopped because the server disconnected. Reconnect, then start capture again.'))
        if ready and self.selection and self.selection.get('source_id') and not self.catalog_busy and time.monotonic()-self.catalog_at > 30:
            self.catalog_busy = True; self.catalog_at = time.monotonic()
            sid = self.selection['source_id']
            def received(ok, body, status):
                self.catalog_busy = False
                if self.closed or not self.selection or self.selection.get('source_id') != sid: return
                try: catalog = json.loads(body) if ok else {}
                except (ValueError, TypeError): catalog = {}
                match = next((r for r in server_sources({}, {}, catalog) if r.get('source_id') == sid), None)
                self.selection = match or {**self.selection, 'usable':False, 'reason':_ui('recheck_input', 'Check the selected input again.')}
                self.refresh()
            self.api._get('/api/device/inputs', received)
        self.transfer.refresh()

    def transfer_changed(self, value):
        if self.closed: return
        self.upload_state = value; self.message = value.get('message') or ''; self.refresh()
        if self.dialog: self.dialog.transfer_changed(value)

    def uploaded(self, value):
        if self.closed: return
        self.remember({'kind':'catalog', 'label':self.transfer.receipt.get('name') or value['source_id'],
                       'source_id':value['source_id'], 'source':value['runner_input'], 'usable':True})
        if self.dialog:
            self.dialog.selection = self.selection
            button = self.dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
            button.setText(_ui('use_video', 'Use this video')); button.setEnabled(True)

    @Slot()
    def cancelUpload(self):
        self.transfer.cancel()

    @Slot()
    def stopUploadTracking(self):
        if self.transfer.state.get('state') != 'unknown': return
        if _inline.question(self.parent(), _ui('transfer_unconfirmed', 'Transfer result not confirmed'),
                _ui('abandon_transfer', 'Stop checking this transfer in the app? The server operation is not cancelled and may continue. Its record is kept so you can choose another input.')) == QMessageBox.StandardButton.Yes:
            self.transfer.abandon()

    @Slot()
    def exportConnection(self):
        if self.closed: return
        method = 'ssh' if (getattr(self.parent(), 'connection_profile', None) or {}).get('method') == 'ssh' else 'direct'
        def received(ok, raw, status):
            if self.closed: return
            try:
                data = json.loads(raw)
                if not ok or status != 200 or data.get('format') != 'efantas-connection-v1': raise ValueError()
            except (ValueError, TypeError, AttributeError):
                self.message = _ui('export_read_failed', 'Could not read the server connection file.'); self.refresh(); return
            path, _ = _inline.get_save_file_name(self.dialog, _ui('export_title', 'Save connection file'), 'efantas-connection.json', _ui('export_filter', 'Connection file (*.json)'))
            if path:
                try:
                    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
                    self.message = _ui('export_saved', 'Connection file saved. Check that the server address is reachable from the other PC.')
                except OSError: self.message = _ui('export_save_failed', 'Could not save the connection file.')
                self.refresh()
        self.api._get('/api/connection/descriptor?method=' + method, received)

    def stream(self, action, host=None):
        if not self.allow_transfer or self.node_busy: return
        if action == 'start' and not re.fullmatch(r'[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+', host or ''):
            self.message = _ui('ssh_address', 'Enter the SSH address as user@device.'); self.refresh()
            if self.dialog: self.dialog.status.setText(self.message)
            return
        text = _ui('start_node_confirm', 'Start sending the camera stream?') if action == 'start' else _ui('stop_node_confirm', 'Stop the camera stream started by this app? Stop any search using it first.')
        if _inline.question(self.dialog, _ui('node_title', 'Camera stream'), text) != QMessageBox.StandardButton.Yes: return
        self.node_busy = True; self.message = _ui('node_busy', 'Working on the camera stream…'); self.refresh()
        def received(status, value, ok):
            self.node_busy = False
            if ok and status == 200 and isinstance(value, dict) and action == 'start' and value.get('source_id') and value.get('alive') is True:
                self.remember({'kind':'catalog', 'label':_ui('node_prefix', 'Camera stream · ')+host, 'source_id':value['source_id'], 'source':value['sdp_path'], 'usable':True})
                if self.dialog:
                    self.dialog.selection = self.selection
                    button = self.dialog.buttons.button(QDialogButtonBox.StandardButton.Ok); button.setText(_ui('use_video', 'Use this video')); button.setEnabled(True)
            else:
                self.message = _ui('node_stopped', 'Camera stream stopped.') if ok and status == 200 else str((value if isinstance(value, dict) else {}).get('error') or _ui('node_unconfirmed', 'Camera connection result is unconfirmed. Check the device before trying again.'))
                if ok and action == 'stop' and (self.selection or {}).get('source_id') == 'stream:desktop-camera':
                    self.selection['usable'] = False; self.selection['reason'] = self.message
                self.refresh()
            if self.dialog: self.dialog.status.setText(self.message)
        self.transfer.request('POST', '/api/inputs/stream', {'action':action, 'name':'desktop-camera', **({'host':host} if host else {})}, received)

    def close(self):
        if self.closed: return
        self.closed = True; self.epoch += 1
        self.capture.close()
        self.transfer.close()
        for reply in self.replies:
            try: reply.abort()
            except RuntimeError: pass
        self.replies = []
        if self.dialog: self.dialog.reject()
