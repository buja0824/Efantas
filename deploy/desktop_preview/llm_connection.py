"""Native inline local-model selection. No model installation on navigation."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import math
import re
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QBoxLayout, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget


_locale_spec = spec_from_file_location('efantas_llm_connection_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)


# Recommendation order of the server's helper (local_llm.recommend): fits on the GPU leaving the video-analysis share, then
# sharing the GPU with video analysis, then CPU. The marks pair an icon with the server's own fit text, never colour alone.
FIT_ORDER = {'gpu': 0, 'gpu_shared': 1, 'cpu': 2}
FIT_MARKS = {'gpu': '\u2713', 'gpu_shared': '\u25d0', 'cpu': '\u25cb', 'too_big': '\u2715'}
# Model pages open only on huggingface.co, from a catalog repository id of the plain owner/name form.
HF_REPO = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}')
HF_REVISION = re.compile(r'[0-9a-f]{40}')
HF_FILE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,199}\.gguf')
# The first part of a model split into several files (llama.cpp's <name>-00001-of-0000N.gguf). The overview names only that part.
HF_SPLIT_FILE = re.compile(r'.*-\d{5}-of-(\d{5})\.gguf')


def _size_text(model, locale=None):
    size = (model or {}).get('size_mb')
    return f'{size:,.0f} MB' if type(size) in (int, float) and math.isfinite(size) and size > 0 else _locale.text('native.local_llm.unknown', locale=locale)


def _measured_score(model):
    """The server's pass rate: interpretation sentences plus purpose-compatibility cases."""
    measured = model.get('measured') if isinstance(model.get('measured'), dict) else {}
    passed = total = 0
    for key, default_total in (('interpret', 15), ('compat', 0)):
        part = measured.get(key) if isinstance(measured.get(key), dict) else {}
        count, size = part.get('passed'), part.get('total')
        passed += count if type(count) is int and count >= 0 else 0
        total += size if type(size) is int and size > 0 else default_total
    return passed / total if total else 0.0


def shortlist(models, recommended=None, limit=3):
    """Up to `limit` catalog models that fit this server, in the server's recommendation order, the server's pick first."""
    rows = []
    for model in models or []:
        if not isinstance(model, dict) or not model.get('id'):
            continue
        fit = model.get('fit') if isinstance(model.get('fit'), dict) else {}
        if fit.get('verdict') not in FIT_ORDER or fit.get('disk_ok') is not True:
            continue
        size = model.get('size_mb')
        size = size if type(size) in (int, float) and math.isfinite(size) else math.inf
        rows.append(((model.get('id') != (recommended or {}).get('id'), model.get('recommend', True) is False,
                      FIT_ORDER[fit['verdict']], -_measured_score(model), size), model))
    rows.sort(key=lambda row: row[0])
    return [model for _, model in rows[:limit]]


def pick_text(model, locale=None, selected=False):
    fit = model.get('fit') if isinstance(model.get('fit'), dict) else {}
    return _locale.text('native.local_llm.shortlist_item', {
        'mark': FIT_MARKS.get(fit.get('verdict'), ''), 'title': str(model.get('title') or model.get('id') or '')[:200],
        'selected': _locale.text('native.local_llm.shortlist_selected', locale=locale) if selected else '',
        'fit': str(fit.get('label') or _locale.text('native.local_llm.server_checking', locale=locale))[:200],
        'size': _size_text(model, locale), 'license': str(model.get('license') or _locale.text('native.local_llm.unknown', locale=locale))[:160]}, locale=locale)


def model_page_url(model):
    """https://huggingface.co/<owner>/<name> for a catalog model, or None. Nothing else is ever opened from here."""
    hf_id = (model or {}).get('hf_id')
    if not isinstance(hf_id, str) or not HF_REPO.fullmatch(hf_id) or '..' in hf_id:
        return None
    url = QUrl('https://huggingface.co/' + hf_id)
    return url.toString() if url.isValid() and url.scheme() == 'https' and url.host() == 'huggingface.co' else None


def download_note(model, locale=None):
    """The pinned file a user may fetch by hand on the server PC; the helper adopts it from the Hugging Face cache after its SHA-256 check.
    A model split into several files gets a note that the server downloads them itself instead."""
    model = model or {}
    hf_id, revision, name = model.get('hf_id'), model.get('revision'), model.get('file')
    if not (model_page_url(model) and isinstance(revision, str) and HF_REVISION.fullmatch(revision)
            and isinstance(name, str) and HF_FILE.fullmatch(name)):
        return None
    split = HF_SPLIT_FILE.fullmatch(name)
    if split and int(split[1]) > 1:
        # A one-file command would fetch only the first part; the helper downloads every part itself.
        return _locale.text('native.local_llm.manual_download_split', locale=locale)
    return _locale.text('native.local_llm.manual_download', {'command': f'hf download {hf_id} {name} --revision {revision}'}, locale=locale)


def selection_summary(model, locale=None):
    """Show only public catalog fields; keep unknown size and fit explicit."""
    if not isinstance(model, dict):
        return _locale.text('native.local_llm.model_list_hint', locale=locale)
    size_text = _size_text(model, locale)
    fit = model.get('fit') or {}
    url, note = model_page_url(model), download_note(model, locale)
    return '\n'.join((_locale.text('native.local_llm.model_line', {'model': str(model.get('title') or model.get('id') or '')[:200]}, locale=locale),
                      _locale.text('native.local_llm.size_line', {'size': size_text}, locale=locale),
                      _locale.text('native.local_llm.license_line', {'license': str(model.get('license') or _locale.text('native.local_llm.unknown', locale=locale))[:160]}, locale=locale),
                      _locale.text('native.local_llm.fit_line', {'fit': str(fit.get('label') or _locale.text('native.local_llm.server_checking', locale=locale))[:200]}, locale=locale),
                      _locale.text('native.local_llm.model_active', locale=locale) if model.get('active') is True else
                      _locale.text('native.local_llm.model_installed', locale=locale) if model.get('installed') else _locale.text('native.local_llm.install_review', locale=locale),
                      *((_locale.text('native.local_llm.source_line', {'url': url, 'file': str(model.get('file') or '')[:200]}, locale=locale),) if url else ()),
                      *((note,) if note and not model.get('installed') else ())))


def local_status_text(value, locale=None):
    """Translate app-written assistant states without changing the server contract."""
    if not value.get('supported'):
        key = {'old_server': 'assistant_old', 'sample_mode': 'assistant_sample',
               'context_too_small': 'assistant_context'}.get(value.get('reason'), 'assistant_unavailable')
    else:
        key = {'ready': 'assistant_ready', 'starting': 'assistant_starting',
               'loading': 'assistant_loading', 'failed': 'assistant_failed'}.get(value.get('state'), 'assistant_unknown')
        if value.get('state') == 'stopped':
            key = 'assistant_stopped_auto' if value.get('starts_on_request') else 'assistant_stopped'
    return _locale.text('native.local_llm.' + key, locale=locale)


def can_apply(state, model):
    overview = state.get('overview') or {}
    fit = (model or {}).get('fit') or {}
    return bool(model and state.get('connection') == 'ready' and state.get('can_write') is True
                and not state.get('busy') and not state.get('unresolved')
                and (state.get('job') or {}).get('running') is not True
                and overview.get('mode') in ('pc_local', 'remote_device')
                and overview.get('install_supported') is True
                and fit.get('verdict') in ('gpu', 'gpu_shared', 'cpu') and fit.get('disk_ok') is True)


def connection_guidance(state, local, selected_scopes, configured_scopes, locale=None):
    """Explain the next native action without inferring readiness or changing routing."""
    connection = state.get('connection')
    if connection == 'checking' or local.get('state') == 'checking':
        return _locale.text('native.local_llm.checking_title', locale=locale), _locale.text('native.local_llm.checking_hint', locale=locale)
    if connection != 'ready':
        if connection == 'unsupported':
            return _locale.text('native.local_llm.connection_required', locale=locale), _locale.text('native.local_llm.unsupported_hint', locale=locale)
        return _locale.text('native.local_llm.device_step', locale=locale), _locale.text('native.local_llm.device_hint', locale=locale)
    job = state.get('job') or {}
    if job.get('running') is True and job.get('kind') != 'local_llm':
        return _locale.text('native.local_llm.server_busy_title', locale=locale), _locale.text('native.local_llm.server_busy_hint', locale=locale)
    if job.get('running') is True or state.get('busy'):
        return _locale.text('native.local_llm.preparing_title', locale=locale), _locale.text('native.local_llm.preparing_hint', locale=locale)
    if state.get('unresolved'):
        return _locale.text('native.local_llm.receipt_title', locale=locale), _locale.text('native.local_llm.receipt_hint', locale=locale)
    if (state.get('error') or {}).get('message'):
        return _locale.text('native.local_llm.error_title', locale=locale), str(state['error']['message'])[:1200]
    if not (local.get('supported') and (local.get('ready') or local.get('starts_on_request'))):
        if local.get('reason') in ('old_server', 'sample_mode', 'context_too_small'):
            return _locale.text('native.local_llm.assistant_check_title', locale=locale), {
                'old_server': _locale.text('native.local_llm.old_server_hint', locale=locale),
                'sample_mode': _locale.text('native.local_llm.sample_hint', locale=locale),
                'context_too_small': _locale.text('native.local_llm.context_hint', locale=locale)
            }[local['reason']]
        if (state.get('overview') or {}).get('install_supported') is not True:
            return _locale.text('native.local_llm.prepare_check_title', locale=locale), _locale.text('native.local_llm.list_only_hint', locale=locale)
        if state.get('can_write') is not True:
            return _locale.text('native.local_llm.permission_title', locale=locale), _locale.text('native.local_llm.permission_hint', locale=locale)
        return _locale.text('native.local_llm.prepare_title', locale=locale), _locale.text('native.local_llm.prepare_hint', locale=locale)
    selected, configured = set(selected_scopes), set(configured_scopes)
    if configured and selected == configured:
        return _locale.text('native.local_llm.connected_title', locale=locale), _locale.text('native.local_llm.connected_hint', locale=locale)
    if configured and not selected:
        return _locale.text('native.local_llm.disconnect', locale=locale), _locale.text('native.local_llm.disconnect_hint', locale=locale)
    if not selected:
        return _locale.text('native.local_llm.assistant_step', locale=locale), _locale.text('native.local_llm.choose_use_hint', locale=locale)
    return _locale.text('native.local_llm.assistant_step', locale=locale), _locale.text('native.local_llm.confirm_use_hint', locale=locale)


class LocalModelPanel(QWidget):
    def __init__(self, assistant, dialog):
        super().__init__(dialog)
        self.assistant = assistant
        # Keep an open form in one language while asynchronous server updates arrive.
        self.locale = _locale.language()
        self.tr = lambda key, values=None: _locale.text(key, values, locale=self.locale)
        self.setObjectName('local-connection-panel')
        self.dialog = dialog
        self.client = getattr(assistant.parent(), 'local_llm_client', None)
        self.state = {}
        self.models = []
        self.catalog_signature = None
        self.last_applied_command = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setObjectName('local-connection-scroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget(scroll)
        body.setObjectName('local-connection-body')
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(12)
        title = QLabel(self.tr('native.local_llm.title'))
        title.setObjectName('local-connection-heading')
        title.setWordWrap(True)
        title.setStyleSheet('font-size:18px;font-weight:600;')
        layout.addWidget(title)
        note = QLabel(self.tr('native.local_llm.intro'))
        note.setWordWrap(True)
        layout.addWidget(note)
        steps = QLabel(self.tr('native.local_llm.steps'))
        steps.setObjectName('local-connection-steps')
        steps.setWordWrap(True)
        layout.addWidget(steps)
        self.next_title = QLabel()
        self.next_title.setObjectName('local-connection-next-title')
        self.next_title.setWordWrap(True)
        self.next_title.setTextFormat(Qt.TextFormat.PlainText)
        self.next_title.setStyleSheet('font-weight:600;padding-top:6px;')
        layout.addWidget(self.next_title)
        self.next_action = QLabel()
        self.next_action.setObjectName('local-connection-next-action')
        self.next_action.setTextFormat(Qt.TextFormat.PlainText)
        self.next_action.setWordWrap(True)
        layout.addWidget(self.next_action)
        self.connection = QPushButton(self.tr('native.local_llm.open_device'))
        self.connection.setObjectName('local-connection-open-device')
        self.connection.clicked.connect(self.open_connection)
        layout.addWidget(self.connection)
        self.status = QLabel()
        self.status.setObjectName('local-connection-status')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.model_heading = QLabel(self.tr('native.local_llm.model_heading'))
        self.model_heading.setStyleSheet('font-weight:600;padding-top:6px;')
        self.model_heading.setWordWrap(True)
        layout.addWidget(self.model_heading)
        self.picks_heading = QLabel(self.tr('native.local_llm.shortlist_heading'))
        self.picks_heading.setObjectName('local-connection-shortlist-heading')
        self.picks_heading.setWordWrap(True)
        layout.addWidget(self.picks_heading)
        self.picks, self.pick_models = [], []
        for index in range(3):
            pick = QPushButton()
            pick.setObjectName(f'local-connection-pick-{index}')
            pick.setCheckable(True)
            pick.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            pick.clicked.connect(lambda _checked=False, position=index: self.choose_pick(position))
            pick.hide()
            layout.addWidget(pick)
            self.picks.append(pick)
        self.picks_empty = QLabel(self.tr('native.local_llm.shortlist_empty'))
        self.picks_empty.setObjectName('local-connection-shortlist-empty')
        self.picks_empty.setWordWrap(True)
        self.picks_empty.hide()
        layout.addWidget(self.picks_empty)
        self.all_heading = QLabel(self.tr('native.local_llm.all_models'))
        self.all_heading.setObjectName('local-connection-all-heading')
        self.all_heading.setWordWrap(True)
        layout.addWidget(self.all_heading)
        self.choice = QComboBox()
        self.choice.setObjectName('local-connection-model')
        self.choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.choice.setMinimumContentsLength(25)
        self.choice.currentIndexChanged.connect(self.update_selection)
        layout.addWidget(self.choice)
        self.details = QLabel()
        self.details.setObjectName('local-connection-details')
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.model_summary = QLabel()
        self.model_summary.setObjectName('local-connection-model-summary')
        self.model_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.model_summary.setWordWrap(True)
        self.details_toggle = QPushButton(self.tr('native.local_llm.show_details'))
        self.details_toggle.setObjectName('local-connection-details-toggle')
        self.details_toggle.setCheckable(True)
        self.details_toggle.toggled.connect(self.show_model_details)
        self.model_page = QPushButton(self.tr('native.local_llm.model_page'))
        self.model_page.setObjectName('local-connection-model-page')
        self.model_page.clicked.connect(self.open_model_page)
        summary_row = QHBoxLayout()
        summary_row.addWidget(self.model_summary, 1)
        summary_row.addWidget(self.details_toggle)
        summary_row.addWidget(self.model_page)
        layout.addLayout(summary_row)
        self.details.hide()
        layout.addWidget(self.details)
        actions = QHBoxLayout()
        self.refresh = QPushButton(self.tr('native.local_llm.refresh_models'))
        self.refresh.setObjectName('local-connection-refresh')
        self.refresh.clicked.connect(self.refresh_models)
        self.apply = QPushButton(self.tr('native.local_llm.prepare'))
        self.apply.setObjectName('local-connection-apply')
        self.apply.clicked.connect(self.apply_model)
        actions.addWidget(self.refresh)
        actions.addWidget(self.apply)
        self.full = QPushButton(self.tr('native.local_llm.all_details'))
        self.full.setObjectName('local-connection-full')
        self.full.clicked.connect(self.open_details)
        actions.addWidget(self.full)
        layout.addLayout(actions)
        self.progress = QProgressBar()
        self.progress.setObjectName('local-connection-progress')
        self.progress.hide()
        layout.addWidget(self.progress)
        self.cancel = QPushButton(self.tr('native.local_llm.cancel'))
        self.cancel.setObjectName('local-connection-cancel')
        self.cancel.clicked.connect(self.cancel_install)
        self.cancel.hide()
        layout.addWidget(self.cancel)
        self.assistant_heading = QLabel(self.tr('native.local_llm.use_heading'))
        self.assistant_heading.setStyleSheet('font-weight:600;padding-top:6px;')
        self.assistant_heading.setWordWrap(True)
        layout.addWidget(self.assistant_heading)
        self.assistant_status = QLabel()
        self.assistant_status.setObjectName('local-assistant-status')
        self.assistant_status.setTextFormat(Qt.TextFormat.PlainText)
        self.assistant_status.setWordWrap(True)
        layout.addWidget(self.assistant_status)
        self.chat = QCheckBox(self.tr('native.local_llm.chat'))
        self.chat.setObjectName('local-assistant-chat')
        self.chat.setChecked('chat' in assistant.local_profiles)
        self.analysis = QCheckBox(self.tr('native.local_llm.analysis'))
        self.analysis.setObjectName('local-assistant-analysis')
        self.analysis.setChecked('analysis' in assistant.local_profiles)
        self.chat.toggled.connect(self.render_assistant)
        self.analysis.toggled.connect(self.render_assistant)
        scopes = QHBoxLayout()
        scopes.addWidget(self.chat)
        scopes.addWidget(self.analysis)
        scopes.addStretch()
        layout.addLayout(scopes)
        self.chat_connect = QPushButton(self.tr('native.local_llm.connect'))
        self.chat_connect.setObjectName('local-assistant-connect')
        self.chat_connect.clicked.connect(self.connect_assistant)
        self.chat_refresh = QPushButton(self.tr('native.local_llm.refresh_assistant'))
        self.chat_refresh.setObjectName('local-assistant-refresh')
        self.chat_refresh.clicked.connect(assistant.refreshLocalAssistant)
        assistant_actions = QHBoxLayout()
        assistant_actions.addWidget(self.chat_connect)
        assistant_actions.addWidget(self.chat_refresh)
        layout.addLayout(assistant_actions)
        self._adaptive_rows = [(actions, 640), (assistant_actions, 640), (summary_row, 560), (scopes, 480)]
        # Allow the containing panel to shrink before choosing stacked controls.
        for control in (self.refresh, self.apply, self.full, self.chat_connect, self.chat_refresh, self.chat, self.analysis):
            control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.privacy = QLabel(self.tr('native.local_llm.privacy'))
        self.privacy.setObjectName('local-connection-privacy')
        self.privacy.setWordWrap(True)
        layout.addWidget(self.privacy)
        layout.addStretch()
        if self.client:
            self.client.stateChanged.connect(self.render)
            self.render(self.client.getState())
        else:
            self.render({})
        self.render_assistant()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for row, threshold in getattr(self, '_adaptive_rows', []):
            widgets = [row.itemAt(index).widget() for index in range(row.count()) if row.itemAt(index).widget()]
            needed = sum(widget.sizeHint().width() for widget in widgets) + max(0, len(widgets) - 1) * row.spacing() + 24
            row.setDirection(QBoxLayout.Direction.TopToBottom if self.width() < max(threshold, needed) else QBoxLayout.Direction.LeftToRight)

    def refresh_models(self):
        if self.client:
            self.client.refresh()
        self.assistant.refreshLocalAssistant()

    def render_assistant(self, *_):
        if not hasattr(self, 'assistant_status'):
            return
        value = self.assistant.local_state
        checking = value.get('state') == 'checking'
        available = bool(value.get('supported') and (value.get('ready') or value.get('starts_on_request')))
        configured = bool(self.assistant.local_profiles)
        self.assistant_status.setText(self.tr('native.local_llm.assistant_checking') if checking else
            self.tr('native.local_llm.uses_available') if available and not configured else
            self.tr('native.local_llm.assistant_after_prepare') if not available and not configured and value.get('state') in ('unconnected', 'no_model') else local_status_text(value, self.locale))
        clearing = bool(self.assistant.local_profiles and not self.chat.isChecked() and not self.analysis.isChecked())
        selected = self.chat.isChecked() or self.analysis.isChecked()
        self.chat_connect.setEnabled(((available and selected) or clearing) and not self.assistant.busy)
        self.chat_connect.setText(self.tr('native.local_llm.disconnect') if clearing else self.tr('native.local_llm.connect'))
        self.chat_refresh.setEnabled(not checking and not self.assistant.busy)
        self.chat.setEnabled((available or 'chat' in self.assistant.local_profiles) and not self.assistant.busy)
        self.analysis.setEnabled((available or 'analysis' in self.assistant.local_profiles) and not self.assistant.busy)
        connected = self.state.get('connection') == 'ready'
        for field in (self.assistant_heading, self.assistant_status, self.chat_refresh):
            field.setVisible(connected or configured)
        for field in (self.chat, self.analysis, self.chat_connect, self.privacy):
            field.setVisible((connected and available) or configured)
        self.update_guidance()

    def update_guidance(self):
        if not hasattr(self, 'chat'):
            return
        selected = [scope for scope, field in (('chat', self.chat), ('analysis', self.analysis)) if field.isChecked()]
        title, action = connection_guidance(self.state, self.assistant.local_state, selected, self.assistant.local_profiles, self.locale)
        self.next_title.setText(title)
        self.next_action.setText(action)
        self.connection.setVisible(self.state.get('connection') not in ('ready', 'checking'))
        self.connection.setEnabled(bool(getattr(self.assistant.parent(), 'page', None)) and not self.assistant.busy)

    def show_model_details(self, expanded):
        self.details.setVisible(expanded)
        self.details_toggle.setText(self.tr('native.local_llm.hide_details') if expanded else self.tr('native.local_llm.show_details'))

    def open_connection(self):
        page = getattr(self.assistant.parent(), 'page', None)
        if page and not self.assistant.busy:
            self.dialog.reject()
            page.runJavaScript("location.hash='connections'")

    def connect_assistant(self):
        try:
            self.assistant.configureLocalScopes(self.chat.isChecked(), self.analysis.isChecked())
        except ValueError as exc:
            self.assistant_status.setText(str(exc))
            return
        selected = ', '.join(name for name, checked in ((self.tr('native.local_llm.chat'), self.chat.isChecked()), (self.tr('native.local_llm.analysis'), self.analysis.isChecked())) if checked)
        self.assistant_status.setText(self.tr('native.local_llm.connected_result', {'uses': selected}) if selected else self.tr('native.local_llm.disconnected_result'))
        self.update_guidance()

    def render(self, raw):
        try:
            state = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(state, dict):
                return
        except (ValueError, TypeError):
            return
        self.state = state
        overview = state.get('overview') or {}
        self.models = overview.get('models') or []
        signature = [(model.get('id'), str(model.get('title') or model.get('id') or '')[:200], model.get('active')) for model in self.models]
        if signature != self.catalog_signature:
            selected = self.choice.currentData()
            self.choice.blockSignals(True)
            self.choice.clear()
            self.choice.addItem(self.tr('native.local_llm.choose_model'), None)
            for ident, title, active in signature:
                self.choice.addItem(title + (self.tr('native.local_llm.active_suffix') if active else ''), ident)
            current = self.choice.findData(selected)
            if current <= 0:
                current = self.choice.findData(next((row.get('id') for row in self.models if row.get('active') is True),
                                                   (overview.get('recommended') or {}).get('id')))
            self.choice.setCurrentIndex(max(0, current))
            self.choice.blockSignals(False)
            self.catalog_signature = signature
        connected = state.get('connection')
        message_text = getattr(self.client, 'message_text', None)
        progress_message = message_text(state, self.locale) if callable(message_text) else state.get('message')
        message = progress_message or {'unavailable': self.tr('native.local_llm.device_status'),
                     'checking': self.tr('native.local_llm.checking_status'),
                     'unsupported': self.tr('native.local_llm.unsupported_status'),
                     'ready': self.tr('native.local_llm.ready_status')}.get(connected, self.tr('native.local_llm.not_connected_status'))
        if connected == 'unavailable' and not getattr(self.assistant, 'origin', None):
            message = self.tr('native.local_llm.connect_for_catalog')
        elif (state.get('error') or {}).get('message'):
            message = state['error']['message']
        if overview.get('mode') == 'remote_device':
            message += self.tr('native.local_llm.remote_model_note')
        self.status.setText(str(message)[:2400])
        self.status.setVisible(bool(connected == 'unavailable' or state.get('message') or state.get('error') or overview.get('mode') == 'remote_device'))
        self.refresh.setEnabled(bool(self.client and connected != 'unavailable' and not state.get('busy')))
        self.choice.setEnabled(bool(self.models and not state.get('busy')))
        for field in (self.model_heading, self.choice, self.model_summary, self.details_toggle,
                      self.refresh, self.apply, self.full, self.model_page):
            field.setVisible(connected == 'ready')
        self.details.setVisible(connected == 'ready' and self.details_toggle.isChecked())
        self.render_picks(connected == 'ready', overview.get('recommended'))
        self.update_selection()
        job = state.get('job') or {}
        receipt = state.get('receipt') or {}
        terminal = receipt.get('command_id') == job.get('command_id') and receipt.get('state') in ('done', 'failed', 'rejected', 'cancelled')
        installing = job.get('kind') == 'local_llm' and job.get('running') is True and not terminal
        self.progress.setVisible(installing)
        if installing:
            pct = (job.get('progress') or {}).get('pct') if job.get('stage') in ('runtime', 'download', None) else None
            if type(pct) in (int, float) and math.isfinite(pct) and 0 <= pct <= 100:
                self.progress.setRange(0, 100)
                self.progress.setValue(round(pct))
                self.progress.setFormat(self.tr('native.local_llm.file_progress'))
            else:
                self.progress.setRange(0, 0)
        self.cancel.setVisible(installing)
        requested = state.get('cancel_requested') or job.get('cancel_requested')
        self.cancel.setText(self.tr('native.local_llm.cancel_pending') if requested else self.tr('native.local_llm.cancel'))
        self.cancel.setEnabled(installing and state.get('can_cancel') is True and not requested)
        command = receipt.get('command_id')
        if command and command != self.last_applied_command and receipt.get('state') == 'done' and state.get('result'):
            self.last_applied_command = command
            self.assistant.refreshServer()
            self.assistant.refreshLocalAssistant()
        self.update_guidance()
        self.render_assistant()

    def render_picks(self, ready, recommended=None):
        picks = shortlist(self.models, recommended) if ready else []
        self.pick_models = picks
        listed = ready and bool(self.models)
        self.picks_heading.setVisible(listed)
        self.all_heading.setVisible(listed)
        self.picks_empty.setVisible(listed and not picks)
        for index, pick in enumerate(self.picks):
            model = picks[index] if index < len(picks) else None
            pick.setProperty('modelId', model.get('id') if model else None)
            pick.setVisible(model is not None)
            pick.setEnabled(model is not None and not self.state.get('busy'))
            if model:
                pick.setToolTip(selection_summary(model, self.locale))

    def choose_pick(self, index):
        ident = self.picks[index].property('modelId') if 0 <= index < len(self.picks) else None
        position = self.choice.findData(ident) if ident else -1
        if position > 0:
            self.choice.setCurrentIndex(position)
        self.update_selection()

    def open_model_page(self):
        url = model_page_url(next((row for row in self.models if row.get('id') == self.choice.currentData()), None))
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def update_selection(self, *_):
        model = next((row for row in self.models if row.get('id') == self.choice.currentData()), None)
        current = model.get('id') if model else None
        for index, pick in enumerate(self.picks):
            # The chosen pick says so in words and weight; the theme gives checked buttons no colour of their own.
            chosen = current is not None and pick.property('modelId') == current
            pick.setChecked(chosen)
            font = pick.font()
            font.setBold(chosen)
            pick.setFont(font)
            if index < len(self.pick_models):
                pick.setText(pick_text(self.pick_models[index], self.locale, chosen))
        url = model_page_url(model)
        self.model_page.setEnabled(bool(url))
        self.model_page.setToolTip(self.tr('native.local_llm.model_page_tip', {'url': url}) if url else self.tr('native.local_llm.model_page_none'))
        self.details.setText(selection_summary(model, self.locale))
        self.apply.setEnabled(bool(self.client and can_apply(self.state, model)))
        fit = (model or {}).get('fit') or {}
        if not model:
            summary = self.tr('native.local_llm.no_selection') if self.models else self.tr('native.local_llm.loading_models')
        elif fit.get('disk_ok') is False:
            summary = self.tr('native.local_llm.disk_full')
        else:
            summary = str(fit.get('label') or self.tr('native.local_llm.fit_checking'))[:200]
        self.model_summary.setText(summary)

    def apply_model(self):
        model = next((row for row in self.models if row.get('id') == self.choice.currentData()), None)
        if self.client and can_apply(self.state, model):
            self.client.install(model['id'])

    def cancel_install(self):
        job = self.state.get('job') or {}
        if (self.client and self.state.get('can_cancel') is True and job.get('kind') == 'local_llm'
                and job.get('running') is True and not self.state.get('cancel_requested') and not job.get('cancel_requested')):
            self.client.cancelInstall()

    def open_details(self):
        self.dialog.reject()
        parent = self.assistant.parent()
        if getattr(parent, 'page', None):
            parent.page.runJavaScript("location.hash='settings'; setTimeout(()=>document.getElementById('local-llm')?.scrollIntoView({block:'start'}),80)")
