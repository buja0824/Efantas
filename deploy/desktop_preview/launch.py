"""Efantas desktop preview host. Loads bundled UI, never starts the ops server.

Run: python deploy/desktop_preview/launch.py
The host is deliberately separate from the UI/data provider and production runner.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

try:
    from PySide6.QtCore import QByteArray, QCoreApplication, QEvent, QFile, QIODevice, QObject, QStandardPaths, QTimer, QUrl, Signal, qVersion
    from PySide6.QtGui import QAction, QIcon, QKeySequence, QShortcut
    from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox
    from PySide6.QtWebEngineCore import (
        QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
        QWebEngineUrlRequestInterceptor, QWebEngineScript,
    )
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebChannel import QWebChannel
except ImportError:
    raise SystemExit('PySide6 is required for the desktop preview. See requirements.txt.')

ASSET_DIR = (Path(sys._MEIPASS) / 'desktop-ui' if getattr(sys, 'frozen', False)
             else Path(__file__).resolve().parents[1] / 'ops_web' / 'static' / 'desktop')
APP_VERSION = '0.96.0'

CONNECTION_PERMISSIONS = ('allow_feedback', 'allow_promotion', 'allow_configuration',
                          'allow_model_deploy', 'allow_restore', 'allow_restart',
                          'allow_registration', 'allow_search', 'allow_stop', 'allow_server_tools')


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

def saved_connection_options(directory):
    """Only a current, explicitly opted-in, successfully connected profile resumes."""
    return local_module('connection_resume').restore(directory)


def remember_connection_permissions(directory, profile, permissions, *, binding=None, server_instance_id=None):
    """Confirm explicit consent once; regular refreshes never rewrite preferences."""
    return local_module('connection_resume').confirm(directory, profile, permissions,
        binding=binding, server_instance_id=server_instance_id)


def local_module(name):
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('efantas_desktop_' + name, Path(__file__).with_name(name + '.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_locale = local_module('app_locale')

def _ui(key, fallback, values=None):
    return _locale.text('native.launch.' + key, values, fallback=fallback)


def close_asks(spontaneous, user_close, saving_session):
    """Whether a close the window receives asks what to do (LifecycleClient.requestClose) or only reviews running work
    (requestExit, which closes at once when nothing runs).

    The user's close asks: the system title bar, Alt+F4, the taskbar or dock (a spontaneous close from the window
    manager) and the app's own close button (user_close). A close the app makes itself (the start-up screen giving up)
    and any close while the desktop session is ending only review."""
    return bool((spontaneous or user_close) and not saving_session)


class LocalAssetsOnly(QWebEngineUrlRequestInterceptor):
    """The preview can read its own UI assets; no HTTP/device requests."""
    def __init__(self, asset_dir: Path, parent=None):
        super().__init__(parent)
        self.asset_dir = asset_dir.resolve()
        self.blocked: list[str] = []

    def interceptRequest(self, info):
        url = info.requestUrl()
        allowed = url.scheme() in ('data', 'blob', 'about')
        if url.isLocalFile():
            allowed = Path(url.toLocalFile()).resolve().is_relative_to(self.asset_dir)
        if not allowed:
            self.blocked.append(url.scheme())
            info.block(True)


class PreviewPage(QWebEnginePage):
    def __init__(self, profile, asset_dir, parent=None, diagnostics=None):
        super().__init__(profile, parent)
        self.asset_dir = asset_dir.resolve()
        self.console_errors = []
        self.diagnostics = diagnostics

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        # Fragment navigation stays in the local shell. No external app/browser launch.
        return url.isLocalFile() and Path(url.toLocalFile()).resolve().is_relative_to(self.asset_dir)

    def javaScriptConsoleMessage(self, level, message, line, source):
        if self.diagnostics:
            self.diagnostics.console(message)
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.console_errors.append({'message': message, 'line': line})
            print(f'[UI] {message} (line {line})', file=sys.stderr)


class PreviewWindow(QMainWindow):
    connectionRequested = Signal()
    previewRequested = Signal()

    def __init__(self, data_dir: Path, save_picker=None, api_url=None, sample_session=None, restore_session=None, allow_feedback=False, allow_promotion=False, allow_configuration=False, allow_model_deploy=False, allow_restore=False, allow_restart=False, allow_registration=False, allow_search=False, allow_stop=False, allow_server_tools=False, connection_profile=None, connection_transport=None, connection_consent=None, connection_server_instance_id=None, welcome=False, choose_source=False, setup_route=False):
        super().__init__()
        self.closed = False
        self.resume_health_probe = None
        self.connection_consent = connection_consent
        self.interactive_exit = False
        self.exit_approved = False
        # Set by the app's own title bar close button: that close is the user's, like the system title bar's.
        self.user_close = False
        self.welcome = bool(welcome)
        if welcome and (api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.the_disconnected_home_page_cannot_be_opened_with_a_server_df38dc', 'The disconnected home page cannot be opened with a server or practice session.'))
        profiles = local_module('connection_profiles')
        self.connection_profile = profiles.normalize(connection_profile) if connection_profile else None
        self.connection_transport = connection_transport
        self.transport_failed = False
        self.connection_permissions = {key:value for key,value in locals().copy().items() if key.startswith('allow_')}
        if connection_transport:
            if (not self.connection_profile or self.connection_profile['method'] != 'ssh'
                    or connection_transport.origin != api_url or connection_transport.state != 'ready'
                    or profiles.identity(connection_transport.profile) != profiles.identity(self.connection_profile)):
                raise ValueError(_copy('p2.native.shell.launch.the_ssh_connection_does_not_match_the_selected_server_reco_f74021', 'The SSH connection does not match the selected server. Reconnect from the connection settings.'))
            connection_transport.setParent(self)
        elif self.connection_profile and (self.connection_profile['method'] not in ('local','forwarded')
                or self.connection_profile['origin'] != api_url):
            raise ValueError(_copy('p2.native.shell.launch.the_profile_does_not_match_the_actual_connection_url_59b169', 'The profile does not match the actual connection URL.'))
        storage_origin = profiles.identity(self.connection_profile) if self.connection_profile else api_url
        if allow_server_tools and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.server_tool_changes_are_available_only_on_a_regular_server_5abcda', 'Server tool changes are available only on a regular server connection.'))
        if allow_feedback and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.feedback_can_be_enabled_only_in_a_window_connected_to_a_se_44191b', 'Feedback can be enabled only in a window connected to a server URL.'))
        if allow_promotion and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.approval_saving_can_be_enabled_only_in_a_window_connected_faf4eb', 'Approval saving can be enabled only in a window connected to a server URL.'))
        if allow_configuration and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.configuration_saving_can_be_enabled_only_in_a_window_conne_d5173d', 'Configuration saving can be enabled only in a window connected to a server URL.'))
        if allow_model_deploy and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.model_deployment_can_be_enabled_only_in_a_window_connected_93fdbc', 'Model deployment can be enabled only in a window connected to a server URL.'))
        if allow_restore and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.configuration_restore_saving_can_be_enabled_only_in_a_wind_e0f2b8', 'Configuration restore saving can be enabled only in a window connected to a server URL.'))
        if allow_stop and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.stopping_a_search_is_available_only_on_a_regular_server_co_3d2b7d', 'Stopping a search is available only on a regular server connection.'))
        if allow_search and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.starting_a_new_search_is_available_only_on_a_regular_serve_abdafa', 'Starting a new search is available only on a regular server connection.'))
        if allow_restart and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.search_restart_can_be_enabled_only_in_a_window_connected_t_570944', 'Search restart can be enabled only in a window connected to a server URL.'))
        if allow_registration and (not api_url or sample_session or restore_session):
            raise ValueError(_copy('p2.native.shell.launch.new_model_registration_can_be_enabled_only_in_a_window_con_ee0bb9', 'New model registration can be enabled only in a window connected to a server URL.'))
        control_module = None
        if sample_session and restore_session:
            raise ValueError(_copy('p2.native.shell.launch.open_search_practice_and_restore_practice_in_separate_sess_39c4ee', 'Open search practice and restore practice in separate sessions.'))
        session_file = restore_session or sample_session
        if session_file:
            from importlib.util import module_from_spec, spec_from_file_location
            spec = spec_from_file_location('efantas_sample_control', Path(__file__).with_name('sample_control.py'))
            control_module = module_from_spec(spec)
            spec.loader.exec_module(control_module)
            descriptor = control_module.read_descriptor(session_file)
            if api_url and api_url != descriptor['origin']:
                raise ValueError(_copy('p2.native.shell.launch.do_not_specify_an_api_url_different_from_the_practice_sess_366211', 'Do not specify an --api-url different from the practice session.'))
            api_url = descriptor['origin']
        self.setWindowIcon(QIcon(str(ASSET_DIR / 'assets/app-icon.svg')))
        self.resize(1440, 960)
        self.setMinimumSize(760, 600)
        self.settings_module = local_module('settings')
        self.desktop_settings = self.settings_module.DesktopSettings(data_dir)
        _locale.set_language(self.desktop_settings.language)
        self._title_mode = 'welcome' if welcome else 'preview'
        self.setWindowTitle(self._window_title())
        if self.desktop_settings.geometry:
            self.restoreGeometry(QByteArray.fromBase64(self.desktop_settings.geometry.encode('ascii', errors='ignore')))
        self.save_picker = save_picker
        self.downloads = []
        self.profile = QWebEngineProfile('EfantasDesktopPreview', self)
        self.profile.setPersistentStoragePath(str(data_dir / 'storage'))
        self.profile.setCachePath(str(data_dir / 'cache'))
        self.interceptor = LocalAssetsOnly(ASSET_DIR, self)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self.profile.downloadRequested.connect(self.save_download)
        self.view = QWebEngineView(self)
        self.diagnostics = local_module('ui_diagnostics').UiDiagnostics(data_dir)
        self.diagnostics.record('window_created', version=APP_VERSION, qt=qVersion(), platform=QApplication.platformName())
        self.diagnostics.start_monitor(self)
        self.page = PreviewPage(self.profile, ASSET_DIR, self.view, self.diagnostics)
        self.page.renderProcessTerminated.connect(lambda status, code: self.diagnostics.record(
            'renderer_terminated', status=status.name, exit_code=code))
        self.view.setPage(self.page)
        self.view.loadFinished.connect(lambda ok: self.diagnostics.record('page_loaded', ok=ok))
        self.api_client = None
        self.monitor_client = None
        self.control_client = None
        self.feedback_client = None
        self.promotion_client = None
        self.registration_client = None
        self.chain_client = None
        self.prompt_flow = None
        self.channel = QWebChannel(self.page)
        if api_url:
            # Also supports importlib-based UI tests without changing global sys.path.
            from importlib.util import module_from_spec, spec_from_file_location
            spec = spec_from_file_location('efantas_read_api', Path(__file__).with_name('read_api.py'))
            module = module_from_spec(spec)
            spec.loader.exec_module(module)
            self.api_client = module.ReadApiClient(api_url, self, identity=storage_origin)
            self.channel.registerObject('readApi', self.api_client)
            self.monitor_client = local_module('monitor_api').MonitorClient(self.api_client, self)
            self.channel.registerObject('monitorApi', self.monitor_client)
            if not session_file:
                import hashlib
                origin_key = hashlib.sha256(self.api_client.identity.encode()).hexdigest()[:16]
                self.registration_client = local_module('registration_api').RegistrationClient(self.api_client, self,
                    journal_path=data_dir / ('pending-registration-' + origin_key + '.json') if allow_registration else None)
                self.channel.registerObject('registrationApi', self.registration_client)
            if allow_configuration or allow_model_deploy or allow_restore or allow_restart or allow_search or allow_stop:
                import hashlib
                origin_key = hashlib.sha256(self.api_client.identity.encode()).hexdigest()[:16]
                self.chain_client = local_module('chain_control').ChainClient(
                    self.api_client, data_dir / ('pending-chain-' + origin_key + '.json'), self,
                    allow_edit=allow_configuration, allow_deploy=allow_model_deploy, allow_restore=allow_restore, allow_restart=allow_restart, allow_search=allow_search, allow_stop=allow_stop)
                self.channel.registerObject('chainControl', self.chain_client)
            if allow_promotion:
                import hashlib
                origin_key = hashlib.sha256(self.api_client.identity.encode()).hexdigest()[:16]
                self.promotion_client = local_module('promotion_control').PromotionClient(
                    self.api_client, data_dir / ('pending-promotion-' + origin_key + '.json'), self)
                self.channel.registerObject('promotionControl', self.promotion_client)
            if allow_feedback:
                spec = spec_from_file_location('efantas_feedback_api', Path(__file__).with_name('feedback_api.py'))
                feedback_module = module_from_spec(spec)
                spec.loader.exec_module(feedback_module)
                self.feedback_client = feedback_module.FeedbackClient(self.api_client, self)
                self.channel.registerObject('feedbackApi', self.feedback_client)
            if control_module:
                if restore_session:
                    self.control_client = control_module.RestoreControlClient(session_file, self.api_client, data_dir / 'pending-restore.json', self)
                    self.channel.registerObject('restoreControl', self.control_client)
                else:
                    self.control_client = control_module.SampleControlClient(session_file, self.api_client, self)
                    self.channel.registerObject('sampleControl', self.control_client)
            self._title_mode = 'restore' if restore_session else 'sample' if sample_session else 'server'
            self.setWindowTitle(self._window_title())
        self.assistant_client = local_module('assistant_api').AssistantClient(
            local_module('assistant_protocol'), local_module('assistant_mcp').McpReader, self,
            api_origin=self.api_client.origin if self.api_client else None,
            setup_path=data_dir / 'assistant-mcp.json')
        self.channel.registerObject('assistantApi', self.assistant_client)
        self.task_documents = local_module('task_documents').TaskDocuments(self)
        self.channel.registerObject('taskDocuments', self.task_documents)
        self.photo_tasks = local_module('photo_tasks').PhotoTasks(
            self.api_client, data_dir, self, allow_search=allow_search,
            any_write_allowed=any((allow_feedback, allow_promotion, allow_configuration, allow_model_deploy,
                allow_restore, allow_restart, allow_registration, allow_search, allow_stop, allow_server_tools)))
        expected_resume_sid = (connection_consent.get('server_instance_id')
                               if isinstance(connection_consent, dict) else connection_server_instance_id)
        self.connection_server_instance_id = local_module('connection_resume').server_identity(expected_resume_sid)
        if self.connection_server_instance_id:
            # Keep the identity established by the explicit health handshake.
            # The first common-API reply must not bind a replacement process
            # that reused the same local address between the probe and window.
            self.photo_tasks.state['server_instance_id'] = expected_resume_sid
            def resume_identity_changed(_raw):
                if (not self.closed and not self.transport_failed
                        and self.photo_tasks.state.get('connection_reason') == 'server_instance_mismatch'):
                    message = (_ui('resume_identity_changed', 'The connected server identity changed. Automatic use of saved permissions was stopped. Check the server in Device connection and reconnect manually.')
                               if self.connection_consent else
                               _ui('connection_identity_changed', 'The connected server identity changed. Operations in this workspace are paused. Check the server in Device connection and reconnect manually.'))
                    self._transport_changed('failed', message)
            self.photo_tasks.stateChanged.connect(resume_identity_changed)
        self.channel.registerObject('photoTasks', self.photo_tasks)
        self.channel.registerObject('appCapture', self.photo_tasks.app_capture)
        self.task_extensions = local_module('task_extensions').TaskExtensions(
            self.api_client, self.photo_tasks, data_dir, self, allow_write=allow_search)
        self.channel.registerObject('taskExtensions', self.task_extensions)
        self.first_setup = local_module('first_setup').FirstSetup(
            self.api_client, data_dir, self, allow_prepare=allow_model_deploy,
            blocker=lambda: self.connection_blocker(include_first_setup=False))
        self.channel.registerObject('firstSetup', self.first_setup)
        self.task_extensions.mutation_guard = lambda: self.first_setup.busy
        self.photo_tasks.mutation_guard = lambda: _copy('p2.native.shell.launch.check_the_model_preparation_request_result_first_5f0619', 'Check the model preparation request result first.') if self.first_setup.busy else ''
        self.local_llm_client = local_module('local_llm_client').LocalLLMClient(
            self.api_client, data_dir, self, allow_deploy=allow_model_deploy,
            blocker=lambda: self.connection_blocker(include_local_llm=False))
        self.channel.registerObject('localLlm', self.local_llm_client)
        self.model_discovery = local_module('model_discovery').ModelDiscovery(self.api_client, self.assistant_client,
            data_dir / 'local-models.json', local_module('prompt_plan'), self)
        self.channel.registerObject('modelDiscovery', self.model_discovery)
        if setup_route:
            self.view.loadFinished.connect(lambda ok: self.page.runJavaScript("location.hash='photo-tasks';") if ok else None)
        self.settings_client = self.settings_module.SettingsClient(
            self.desktop_settings, self.view.setZoomFactor, self, version=APP_VERSION)
        self.channel.registerObject('settingsApi', self.settings_client)
        self.sllm_client = local_module('sllm_client').SllmClient(self.api_client, self.desktop_settings, data_dir, self,
            allow_policy=allow_configuration, allow_prepare=allow_search or allow_model_deploy)
        self.channel.registerObject('sllmApi', self.sllm_client)
        self.insights = local_module('search_insights').SearchInsights(self.api_client,self,allow_search=allow_search,allow_configuration=allow_configuration)
        self.channel.registerObject('searchInsights',self.insights)
        self.routing_dialog=None
        self.settings_client.stateChanged.connect(lambda _: self.sllm_client.publish())
        described_profile = self.connection_profile or ({'name':_copy('connection.native.profile.current_server', 'Current server'), 'method':'local', 'device':'other',
            'wording':'simple', 'origin':self.api_client.origin} if self.api_client else None)
        self.connection_client = local_module('connection_api').ConnectionClient(
            profiles.public(described_profile) if described_profile else None,
            self.api_client.origin if self.api_client else None,
            local_module('connection_transport').HealthProbe(self), self)
        if welcome:
            self.connection_client.state = 'unconnected'
        self.channel.registerObject('connectionApi', self.connection_client)
        self.setup_client = local_module('setup_flow').SetupFlow(data_dir, self)
        self.channel.registerObject('setupFlow', self.setup_client)
        if self.api_client:
            # A lambda, not the bound method: wired straight, connection(QString) becomes a method the page can call.
            self.api_client.connectionChanged.connect(lambda raw: self.connection_client.connection(raw))
        if self.connection_transport:
            self.connection_transport.changed.connect(self._transport_changed)

        self.source_client = None
        if self.api_client and not session_file:
            origin_key = hashlib.sha256(self.api_client.identity.encode()).hexdigest()[:16]
            self.source_client = local_module('source_picker').SourceClient(self.api_client,
                data_dir / ('video-source-' + origin_key + '.json'), local_module('connection_help'), self.desktop_settings, self)
            self.channel.registerObject('sourcePicker', self.source_client)
            self.channel.registerObject('screenCapture', self.source_client.capture)
            if choose_source:
                def ready_for_source(raw):
                    if json.loads(raw).get('status') == 'ready':
                        self.api_client.connectionChanged.disconnect(ready_for_source)
                        QTimer.singleShot(0, self.source_client.choose)
                self.api_client.connectionChanged.connect(ready_for_source)
        if self.chain_client and allow_search:
            self.prompt_flow = local_module('prompt_flow').PromptFlow(
                self.chain_client, local_module('prompt_plan'), data_dir / ('prompt-flow-' + origin_key + '.json'), self)
            self.channel.registerObject('promptFlow', self.prompt_flow)
            self.prompt_flow.source_client = self.source_client
            self.prompt_flow.discovery = self.model_discovery
        self.compatibility_client = local_module('compatibility').CompatibilityClient(
            self.api_client, data_dir, self, same_host=not self.connection_transport and (self.connection_profile or {}).get('method') != 'ssh')
        self.channel.registerObject('compatibilityApi', self.compatibility_client)
        self.first_setup.deploy_guard = lambda: self.compatibility_client.blocker('deploy')
        self.compatibility_client.stateChanged.connect(lambda _: self.first_setup._emit())
        if self.chain_client:
            self.chain_client.setup_server_sid = lambda: self.first_setup.state.get('server_instance_id')
            self.chain_client.capability_guard = lambda action: (_copy('p2.native.shell.launch.check_the_model_preparation_request_result_first_bf3ab3', 'Check the model preparation request result first.') if self.first_setup.busy else _copy('p2.native.shell.launch.check_the_calibration_and_summary_report_request_results_f_6d8d3b', 'Check the calibration and summary report request results first.') if self.insights.busy or self.insights.unresolved else self.compatibility_client.blocker(action))
            self.chain_client.resource_estimator = self.compatibility_client.deployment_estimate
        if self.prompt_flow:
            self.prompt_flow.model_selections = self.compatibility_client.selections
            self.prompt_flow.graph_planner = local_module('graph_plan')
            self.prompt_flow.preview_enabled = True
            self.prompt_flow.stateChanged.connect(lambda raw: self.sllm_client.watchWorkflow(json.loads(raw).get("phase") == "interpreting"))
        self.lifecycle = local_module('lifecycle').LifecycleClient(self)
        self.channel.registerObject('lifecycleApi', self.lifecycle)
        self.page.setWebChannel(self.channel)
        source = QFile(':/qtwebchannel/qwebchannel.js')
        if not source.open(QIODevice.OpenModeFlag.ReadOnly):
            raise RuntimeError(_copy('p2.native.shell.launch.the_qt_webchannel_initialization_file_was_not_found_07bc23', 'The Qt WebChannel initialization file was not found.'))
        self._channel_source = bytes(source.readAll()).decode('utf-8')
        source.close()
        self._host_values = {'mode': 'api' if self.api_client else 'welcome' if welcome else 'preview', 'origin': self.api_client.origin if self.api_client else None, 'storageOrigin': self.api_client.identity if self.api_client else None}
        self._install_host_script()
        self.settings_client.languageChanged.connect(lambda _language: self._install_host_script())
        self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        self.page.settings().setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, False)
        self.server_tools = local_module('server_tools').ServerTools(self, self.api_client.origin if self.api_client and not session_file else None, allow_server_tools)
        self.channel.registerObject('serverTools', self.server_tools)
        self.inline_module = local_module('inline_dialogs')
        self.inline_host = self.inline_module.InlineDialogHost(self, self.takeCentralWidget())
        self.window_chrome = local_module('window_chrome').WindowChrome(self, local_module('native_theme'))
        self.channel.registerObject('windowChrome', self.window_chrome)
        self.setCentralWidget(self.window_chrome.wrap(self.inline_host))
        self.view.setZoomFactor(self.desktop_settings.zoom / 100)
        menu = self.menuBar().addMenu(_copy('workflow.log.app', 'App'))
        self.connection_action = QAction(_copy('p2.native.shell.launch.change_workspace_100dc7', 'Change workspace…'), self)
        self.connection_action.setShortcut(QKeySequence('Ctrl+Shift+O'))
        self.connection_action.setEnabled(False)  # Enabled by the application controller.
        self.connection_action.triggered.connect(self.connectionRequested.emit)
        self.settings_client.connectionRequested.connect(self.connection_action.trigger)
        self.settings_client.previewRequested.connect(self.previewRequested.emit)
        menu.addAction(self.connection_action)
        self.settings_action = QAction(_copy('p2.native.shell.launch.app_settings_8a0681', 'App settings…'), self)
        self.settings_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        self.settings_action.setShortcut(QKeySequence('Ctrl+,'))
        self.settings_action.triggered.connect(self.open_settings)
        menu.addAction(self.settings_action)
        self.server_info_action = QAction(_copy('menu.server_info', 'Server information…'), self)
        self.server_info_action.setEnabled(self.api_client is not None)
        self.server_info_action.triggered.connect(self.open_server_info)
        self.settings_client.serverInfoRequested.connect(self.open_server_info)
        menu.addAction(self.server_info_action)
        assistant_action = QAction(_copy('p2.native.shell.launch.connect_llm_b61443', 'Connect LLM…'), self)
        assistant_action.triggered.connect(self.assistant_client.openSettings)
        menu.addAction(assistant_action)
        tools_action = QAction(_copy('p2.native.shell.launch.server_tools_0b2f6e', 'Server tools…'), self)
        tools_action.triggered.connect(lambda:(self.server_tools.tabs.setCurrentIndex(0),self.page.runJavaScript("location.hash='tools'")))
        menu.addAction(tools_action)
        about = QAction(_copy('p2.native.shell.launch.about_efantas_3f4ff8', 'About Efantas'), self)
        about.setMenuRole(QAction.MenuRole.AboutRole)
        about.triggered.connect(self.show_about)
        menu.addAction(about)
        menu.addSeparator()
        self.stop_action = QAction(_copy('p2.native.shell.launch.stop_search_bf5095', 'Stop search…'), self)
        self.stop_action.triggered.connect(self.lifecycle.requestStop)
        menu.addAction(self.stop_action)
        self.quit_action = QAction(_copy('lifecycle.exit', 'Exit app…'), self)
        self.quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        self.quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        self.quit_action.triggered.connect(self.lifecycle.requestExit)
        menu.addAction(self.quit_action)
        # Native labels follow a language change at once (the renderer follows through the settings bridge).
        self._menu = menu
        self._native_labels = [(self.connection_action, 'p2.native.shell.launch.change_workspace_100dc7', 'Change workspace…'),
                               (self.settings_action, 'p2.native.shell.launch.app_settings_8a0681', 'App settings…'),
                               (self.server_info_action, 'menu.server_info', 'Server information…'),
                               (assistant_action, 'p2.native.shell.launch.connect_llm_b61443', 'Connect LLM…'),
                               (tools_action, 'p2.native.shell.launch.server_tools_0b2f6e', 'Server tools…'),
                               (about, 'p2.native.shell.launch.about_efantas_3f4ff8', 'About Efantas'),
                               (self.stop_action, 'p2.native.shell.launch.stop_search_bf5095', 'Stop search…'),
                               (self.quit_action, 'lifecycle.exit', 'Exit app…')]
        self.settings_client.languageChanged.connect(lambda _language: self._relabel_native())
        if sys.platform != 'darwin':
            # The in-app command bar owns F10/Alt on Windows and Linux. Keep
            # native actions registered for their existing window shortcuts.
            self.addActions([self.connection_action, self.settings_action, self.quit_action])
            self.menuBar().hide()
        self.shortcut = QShortcut(QKeySequence.StandardKey.Refresh, self)
        self.shortcut.activated.connect(self.view.reload)
        self.view.loadFinished.connect(self.loaded)
        self.view.load(QUrl.fromLocalFile(str(ASSET_DIR / 'index.html')))
        # The methods of each published object before the page sets up the web channel (the bundle self-check compares)
        self.published_methods = {name: value.metaObject().methodCount()
                                  for name, value in self.channel.registeredObjects().items()}

    def _transport_changed(self, state, message):
        if self.closed or state not in ('failed','closed') or self.transport_failed:
            return
        self.transport_failed = True
        # A released ephemeral port must never become another server's transport.
        self.api_client.transport_available = False
        self.server_tools.disconnect()
        for client in (self.prompt_flow, self.control_client, self.feedback_client,
                       self.promotion_client, self.registration_client, self.chain_client, self.monitor_client, self.sllm_client, self.insights, self.photo_tasks, self.task_extensions, self.local_llm_client, self.first_setup):
            if client:
                client.close()
        self.assistant_client.origin = None
        self.assistant_client.mcp.close()
        self.api_client.stop()
        self.api_client._status('offline')
        self.connection_client.lost(message + '\n' + _ui('transport_lost', 'Reconnect to the same server in Device connection. Server operations may continue.'))

    def loaded(self, ok):
        if not ok:
            print('Could not load the preview screen.', file=sys.stderr)

    def open_routing(self):
        if self.routing_dialog:
            self.routing_dialog.raise_();return
        def changed():
            if self.prompt_flow:self.prompt_flow._error(_copy('p2.native.shell.launch.server_model_assignments_changed_prepare_the_request_again_a67871', 'Server model assignments changed. Prepare the request again.'))
            self.insights.refresh()
        self.routing_dialog=local_module('server_llm').RoutingDialog(self.assistant_client,local_module('connection_transport'),changed)
        self.routing_dialog.finished.connect(lambda _:setattr(self,'routing_dialog',None))
        self.inline_module.present_dialog(self.routing_dialog, self)

    def open_settings(self):
        # Native menu and Ctrl+, enter the same in-app settings and keep drafts.
        self.page.runJavaScript("if (window.EfantasWorkbenchShell?.snapshot().ready) "
                                "EfantasWorkbenchShell.open('settings'); "
                                "else location.hash='settings';")

    def _window_title(self):
        return {'welcome': lambda: _ui('welcome_title', 'Efantas | Workspace'),
                'restore': lambda: _ui('restore_title', 'Efantas | Sample restore practice'),
                'sample': lambda: _ui('sample_title', 'Efantas | Sample search practice'),
                'server': lambda: _ui('server_title', 'Efantas | Connected workspace')}.get(
                    self._title_mode, lambda: _ui('preview_title', 'Efantas | Desktop preview'))()

    def _relabel_native(self):
        """The window title, the app menu and the server-tool tabs in the language just chosen (no restart needed)."""
        self.setWindowTitle(self._window_title())
        self._menu.setTitle(_copy('workflow.log.app', 'App'))
        for action, key, fallback in self._native_labels:
            action.setText(_copy(key, fallback))
        self.server_tools.relabel()

    def _install_host_script(self):
        """Give the renderer the host values and the app language before its first paint.

        Installed again when the language changes, so a page that reloads later starts in the new language.
        """
        scripts = self.page.scripts()
        for old in scripts.find('efantas-read-api'):
            scripts.remove(old)
        script = QWebEngineScript()
        script.setName('efantas-read-api')
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setRunsOnSubFrames(False)
        script.setSourceCode(self._channel_source + '\nwindow.EfantasHost = ' + json.dumps({**self._host_values, 'language': self.desktop_settings.language}) + ';')
        scripts.insert(script)

    def open_server_info(self):
        if self.api_client:
            dialog = local_module('server_info').ServerInfoDialog(self.api_client, self)
            try:
                self.inline_module.exec_dialog(dialog, self)
            finally:
                dialog.detach()
                dialog.deleteLater()

    def show_about(self):
        self.inline_module.about(self, _copy('p2.native.shell.launch.about_efantas_3f4ff8', 'About Efantas'), _copy('p2.native.shell.launch.efantas_desktop_value0_model_and_domain_workspace_settings_04b855', 'Efantas Desktop {value0}\nModel and domain workspace\n\nSettings and results are stored in your app data folder.\nServer startup and shutdown are managed separately.', {'value0': APP_VERSION}))

    def closeEvent(self, event):
        if self.interactive_exit and not self.exit_approved and not self.closed:
            event.ignore()
            # The user's close button (the system title bar's or the app's own) asks what to do even when nothing
            # runs: minimize, close, or also stop this PC's server. Other closes (the start-up screen giving up, the
            # desktop session ending) keep the exit review only, which closes at once when nothing runs.
            user_close, self.user_close = self.user_close, False
            app = QApplication.instance()
            saving_session = bool(app and getattr(app, 'isSavingSession', lambda: False)())
            # Qt ignores a close() made during this event: an exit decided now finishes on the next turn (finish_exit).
            self.lifecycle.in_close_event = True
            try:
                if close_asks(event.spontaneous(), user_close, saving_session):
                    self.lifecycle.requestClose()
                else:
                    self.lifecycle.requestExit()
            finally:
                self.lifecycle.in_close_event = False
            return
        self.lifecycle.close()
        self.compatibility_client.close()
        self.sllm_client.close()
        if self.closed:
            super().closeEvent(event)
            return
        self.closed = True
        if self.resume_health_probe is not None:
            self.resume_health_probe.cancel()
            self.resume_health_probe = None
        self.inline_host.shutdown()
        self.diagnostics.stop_monitor()
        self.diagnostics.record('window_closing')
        self.connection_client.close()
        self.setup_client.close()
        if self.source_client:
            self.source_client.close()
        try:
            self.desktop_settings.save(geometry=bytes(self.saveGeometry().toBase64()).decode('ascii'))
        except OSError as error:
            print('Could not save window settings: {value0}'.format(value0=error), file=sys.stderr)
        # The page must be destroyed before its persistent profile on app exit.
        self.server_tools.close()
        self.view.stop()
        self.insights.close()
        self.photo_tasks.close()
        self.task_extensions.close()
        self.first_setup.close()
        self.local_llm_client.close()
        if self.routing_dialog:self.routing_dialog.shutdown()
        self.model_discovery.close()
        self.assistant_client.close()
        if self.prompt_flow:
            self.prompt_flow.close()
        if self.control_client:
            self.control_client.close()
        if self.feedback_client:
            self.feedback_client.close()
        if self.promotion_client:
            self.promotion_client.close()
        if self.registration_client:
            self.registration_client.close()
        if self.chain_client:
            self.chain_client.close()
        if self.monitor_client:
            self.monitor_client.close()
        if self.api_client:
            self.api_client.stop()
        if self.connection_transport:
            self.connection_transport.close()
        self.page.deleteLater()
        QCoreApplication.sendPostedEvents(self.page, QEvent.Type.DeferredDelete)
        super().closeEvent(event)

    def reconnect_available(self):
        return self.transport_failed and not any(not download.isFinished() for download in self.downloads)

    def permission_reconnect_profile(self):
        """This window's own connection, for Device connection's fix for a missing analysis permission (SetupFlow
        reconnectCurrent): only a plain connection to a server on this PC. An SSH tunnel, a forwarded port, a practice or
        restored session and a window without a server give None; connection options change those."""
        api = getattr(self, 'api_client', None)
        if (getattr(self, 'closed', True) or not api or getattr(self, 'connection_transport', None)
                or getattr(self, '_title_mode', None) != 'server'):
            return None
        profile = self.connection_profile or {'name': _copy('connection.native.profile.current_server', 'Current server'),
                                              'method': 'local', 'device': 'other', 'wording': 'simple'}
        if profile.get('method') != 'local':
            return None
        try:
            return local_module('connection_profiles').public(dict(profile, origin=api.origin))
        except (ValueError, TypeError):
            return None

    def connection_blocker(self, *, include_local_llm=True, include_first_setup=True):
        if include_first_setup and getattr(self, 'first_setup', None) and self.first_setup.busy:
            return _copy('p2.native.shell.launch.check_the_model_preparation_result_on_the_analysis_setup_p_85c0af', 'Check the model preparation result on the analysis setup page first.')
        if getattr(self, 'task_extensions', None):
            reason = self.task_extensions.blocker()
            if reason:
                return reason
        if include_local_llm and getattr(self, 'local_llm_client', None):
            reason = self.local_llm_client.blocker()
            if reason:
                return reason
        if getattr(self, 'photo_tasks', None):
            reason = self.photo_tasks.blocker()
            if reason:
                return reason
        if getattr(self,'setup_client',None) and self.setup_client.phase=='installing':
            return _copy('p2.native.shell.launch.preparing_the_analysis_environment_wait_until_it_finishes_7b0967', 'Preparing the analysis environment. Wait until it finishes before changing the connection or closing the app.')
        if getattr(self,'insights',None) and (self.insights.busy or self.insights.unresolved):
            return _copy('p2.native.shell.launch.check_the_calibration_and_summary_report_request_results_f_6d8d3b', 'Check the calibration and summary report request results first.')
        if self.source_client and (self.source_client.transfer.busy or self.source_client.node_busy):
            return _copy('p2.native.shell.launch.check_the_video_transfer_and_camera_connection_results_fir_2f2593', 'Check the video transfer and camera connection results first. The current workspace will stay open.')
        if self.prompt_flow and (self.prompt_flow.active or self.prompt_flow.loading):
            return _copy('p2.native.shell.launch.cancel_automatic_progress_before_changing_workspaces_check_9ace0f', 'Cancel automatic progress before changing workspaces. Check commands already sent in the current window.')
        for client in (self.chain_client, self.promotion_client, self.registration_client, self.control_client):
            if client and any(getattr(client, name, False) for name in ('busy', 'inflight', 'unresolved', 'journal_error')):
                return _copy('p2.native.shell.launch.a_request_is_still_pending_or_its_result_is_unconfirmed_ch_a3e8f6', 'A request is still pending or its result is unconfirmed. Check its status in the current workspace before switching.')
        if self.feedback_client and any(state.get('status') in ('checking', 'sending', 'unknown') for state in self.feedback_client.states.values()):
            return _copy('p2.native.shell.launch.check_whether_report_feedback_was_saved_first_the_current_0800c1', 'Check whether report feedback was saved first. The current workspace will stay open.')
        if any(not download.isFinished() for download in self.downloads):
            return _copy('p2.native.shell.launch.wait_for_the_result_file_to_finish_saving_before_changing_4de36b', 'Wait for the result file to finish saving before changing workspaces.')
        return ''

    def save_download(self, download):
        filename = Path(download.suggestedFileName()).name
        if not filename.startswith(('efantas-sample-', 'efantas-result-', 'efantas-experiment-')) or not filename.endswith('.json'):
            download.cancel()
            return
        if self.save_picker:
            destination = self.save_picker(filename)
        else:
            downloads = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
            destination, _ = self.inline_module.get_save_file_name(self, _ui('save_result', 'Save result'), str(Path(downloads) / filename), 'JSON (*.json)')
        if not destination:
            download.cancel()
            return
        path = Path(destination)
        download.setDownloadDirectory(str(path.parent))
        download.setDownloadFileName(path.name)
        self.downloads.append(download)
        download.accept()


class WorkspaceController(QObject):
    """Replace a single workspace, releasing its clients/profile before opening another."""
    windowChanged = Signal(object)
    inline_selectors = True

    def __init__(self, app, data_dir, *, interactive_exit=False):
        super().__init__(app)
        self.app = app
        self.data_dir = data_dir
        self.window = None
        self.changing = False
        self.interactive_exit = interactive_exit
        self._saved_attempt = None

    def open(self, options, *, show=True):
        try:
            window = PreviewWindow(self.data_dir, **options)
        except (ValueError, OSError, RuntimeError):
            self.release_options(options)
            raise
        window.connection_action.setEnabled(True)
        window.interactive_exit = self.interactive_exit
        window.connectionRequested.connect(self.change)
        window.setup_client.connectRequested.connect(self.guided_connect)
        window.previewRequested.connect(self.preview)
        self.window = window
        binding = options.get('connection_consent')
        binding = dict(binding) if isinstance(binding, dict) else None
        if (window.api_client and window.connection_profile and isinstance(binding, dict)
                and local_module('connection_resume').pending(self.data_dir, window.connection_profile,
                    window.connection_permissions, binding)):
            attempted = False
            def confirm_ready():
                nonlocal attempted
                if (window.closed or self.window is not window or attempted
                        or not window.api_client.transport_available or not window.api_client.running):
                    return
                attempted = True
                probe = local_module('connection_transport').HealthProbe(window)
                window.resume_health_probe = probe
                def probed(ok, _message, health):
                    window.resume_health_probe = None
                    probe.deleteLater()
                    if (window.closed or self.window is not window or not ok
                            or not window.api_client.transport_available or not window.api_client.running):
                        return
                    server_id = local_module('connection_resume').server_identity(health.get('instance_id'))
                    target = local_module('connection_guide').analysis_target(health, window.connection_profile['method'])
                    if server_id != binding.get('server_instance_id') or target != window.connection_profile.get('work_target'):
                        return
                    photos = getattr(window, 'photo_tasks', None)
                    if (photos is not None and photos.state.get('connection') == 'ready'
                            and photos.state.get('server_instance_id') not in (None, server_id)):
                        return
                    try:
                        remember_connection_permissions(self.data_dir, window.connection_profile,
                            window.connection_permissions, binding=binding, server_instance_id=server_id)
                    except (OSError, ValueError, TypeError):
                        pass  # Connection success must not depend on a preference write.
                probe.finished.connect(probed)
                probe.start(window.api_client.origin)
            def remember(raw):
                try:
                    value = json.loads(raw)
                    if isinstance(value, dict) and value.get('status') == 'ready':
                        confirm_ready()
                except (ValueError, TypeError):
                    pass
            window.api_client.connectionChanged.connect(remember)
            photos = getattr(window, 'photo_tasks', None)
            if photos is not None:
                def remember_v1(_raw):
                    state = photos.state
                    # A validated common-API reply proves the connection even
                    # when this server does not implement the legacy endpoints.
                    if (window.api_client.transport_available and window.api_client.running
                            and not window.transport_failed and photos.api_client is window.api_client
                            and photos.origin == window.api_client.origin
                            and photos.identity == window.api_client.identity
                            and state.get('connection') == 'ready' and state.get('supported') is True
                            and isinstance(state.get('server_instance_id'), str) and state['server_instance_id']):
                        confirm_ready()
                photos.stateChanged.connect(remember_v1)
        if show:
            window.show()
        self.windowChanged.emit(window)
        return window

    def cancel_saved_connection(self):
        attempt, self._saved_attempt = self._saved_attempt, None
        if not attempt:
            return
        attempt['probe'].cancel(); attempt['probe'].deleteLater()
        if attempt.get('tunnel'):
            attempt['tunnel'].close(); attempt['tunnel'].deleteLater()
        window = attempt['window']
        if not window.closed and window.setup_client.phase == 'connecting':
            window.setup_client.phase = 'idle'
            window.setup_client.set_message('choose_device', 'Choose a device to use.')
            window.setup_client.refresh()

    def restore_saved_connection(self):
        """One GET-only attempt after startup; failure keeps the usable welcome screen."""
        window = self.window
        if (self.changing or self._saved_attempt or not window or window.closed
                or not window.welcome):
            return False
        if self._pause_saved_connection_for_form(window):
            return False
        options = saved_connection_options(self.data_dir)
        if not options:
            return False
        transport = local_module('connection_transport')
        probe = transport.HealthProbe(self)
        attempt = {'window': window, 'probe': probe, 'tunnel': None}
        self._saved_attempt = attempt
        profile = options['connection_profile']
        window.setup_client.phase = 'connecting'
        window.setup_client.set_message('resuming', 'Checking your last connection…')
        window.setup_client.refresh()
        def failed(key='resume_failed'):
            if self._saved_attempt is not attempt:
                return
            self.cancel_saved_connection()
            if self.window is window and not window.closed:
                window.setup_client.phase = 'error'
                messages = {
                    'resume_failed': _copy('connection.native.setup.resume_failed', 'Could not reconnect to your last server. Check its status in Device connection, or choose another device.'),
                    'resume_server_changed': _copy('connection.native.setup.resume_server_changed', 'The server at this address is different from the one you approved. Automatic connection was stopped. Check the server in Device connection and reconnect manually.'),
                    'resume_identity_unavailable': _copy('connection.native.setup.resume_identity_unavailable', 'The server identity could not be verified, so automatic connection was stopped. Check the server in Device connection and connect manually.'),
                    'resume_choice_changed': _copy('connection.native.setup.resume_choice_changed', 'The saved connection choice changed, so automatic connection was stopped. Check the current choice in Device connection.')}
                window.setup_client.set_message(key, messages[key])
                window.setup_client.refresh()
                window.page.runJavaScript("location.hash='connections';")
        def received(ok, _message, health):
            if self._saved_attempt is not attempt:
                return
            if self.window is not window or window.closed:
                self.cancel_saved_connection(); return
            target = profile.get('work_target')
            actual = local_module('connection_guide').analysis_target(health, profile['method'])
            if not ok or target not in ('local', 'remote') or actual != target:
                failed(); return
            binding = options.get('connection_consent')
            if not local_module('connection_resume').server_identity(health.get('instance_id')):
                failed('resume_identity_unavailable'); return
            if not isinstance(binding, dict) or health.get('instance_id') != binding.get('server_instance_id'):
                failed('resume_server_changed'); return
            if not local_module('connection_resume').current(self.data_dir, profile, options, binding):
                failed('resume_choice_changed'); return
            if self._pause_saved_connection_for_form(window):
                return
            tunnel = attempt['tunnel']
            if tunnel and tunnel.state != 'ready':
                failed(); return
            options['api_url'] = tunnel.origin if tunnel else profile['origin']
            if tunnel:
                options['connection_transport'] = tunnel
                tunnel.ready.disconnect(probe.start)
                tunnel.changed.disconnect(tunnel_changed)
                tunnel.setParent(None)
                attempt['tunnel'] = None
            self.cancel_saved_connection()
            self.guided_connect(options, automatic=True)
        def tunnel_changed(state, _message):
            if state == 'failed':
                failed()
        probe.finished.connect(received)
        if profile['method'] == 'ssh':
            tunnel = transport.SshTunnel(profile, self)
            attempt['tunnel'] = tunnel
            tunnel.ready.connect(probe.start); tunnel.changed.connect(tunnel_changed)
            tunnel.start()
        else:
            probe.start(profile['origin'])
        return True

    def _pause_saved_connection_for_form(self, window):
        """Never replace an inline credential/settings form, or the small window that asks about closing or exiting the
        app (replacing the workspace would take that question away), or retry behind it."""
        if (not getattr(getattr(window, 'inline_host', None), 'entries', None)
                and not local_module('inline_dialogs').own_window_open(window)):
            return False
        self.cancel_saved_connection()
        window.setup_client.phase = 'idle'
        window.setup_client.set_message('resume_paused', 'Automatic reconnection is paused while you edit settings. Finish your settings, then continue in Device connection.')
        window.setup_client.refresh()
        return True

    def guided_connect(self, options, *, automatic=False):
        self.cancel_saved_connection()
        if self.changing or not self.window or self.window.closed:
            self.release_options(options); return
        if automatic and self._pause_saved_connection_for_form(self.window):
            self.release_options(options); return
        if getattr(self.window.setup_client, 'phase', None) == 'installing':
            self.window.inline_module.information(self.window, _copy('p2.native.shell.launch.keep_current_workspace_f9e784', 'Keep current workspace'), self.window.connection_blocker())
            self.release_options(options); return
        if not automatic:
            try:
                local_module('connection_resume').revoke(self.data_dir)
            except OSError as error:
                self.window.setup_client.phase = 'error'
                self.window.setup_client.message = str(error)
                self.window.setup_client.refresh()
                self.release_options(options); return
        reason=self.window.connection_blocker()
        if reason and not (not automatic and getattr(self.window, 'reconnect_available', lambda: False)()
                and getattr(self.window.setup_client, 'phase', None) != 'installing'):
            if self.window.setup_client.phase == 'installing':
                self.window.inline_module.information(self.window, _copy('p2.native.shell.launch.keep_current_workspace_f9e784', 'Keep current workspace'), reason)
            else:
                self.window.setup_client.phase='error';self.window.setup_client.message=reason
                self.window.setup_client.refresh()
            self.release_options(options); return
        self.changing=True
        window = self.window
        QTimer.singleShot(0, lambda: self._apply_guided_connection(options, window, automatic))

    def _apply_guided_connection(self, options, window, automatic):
        # The next event-loop turn can follow a new inline form, a closed
        # workspace, or another pending command. Recheck before transferring it.
        if self.window is not window or window.closed:
            self.release_options(options); self.changing = False; return
        if automatic and self._pause_saved_connection_for_form(window):
            self.release_options(options); self.changing = False; return
        if automatic and not local_module('connection_resume').current(
                self.data_dir, options.get('connection_profile'), options, options.get('connection_consent')):
            self.release_options(options); self.changing = False
            window.setup_client.phase = 'error'
            window.setup_client.set_message('resume_choice_changed', 'The saved connection choice changed, so automatic connection was stopped. Check the current choice in Device connection.')
            window.setup_client.refresh()
            return
        if not self._reuse_guided_connection(options):
            if not automatic and getattr(window, 'reconnect_available', lambda: False)():
                self._replace(options, fresh_connection=True)
            else:
                self._replace(options)

    def _reuse_guided_connection(self, options):
        """An unchanged local connection must not discard the renderer's draft."""
        old = self.window
        api = getattr(old, 'api_client', None)
        permissions = getattr(old, 'connection_permissions', {})
        allowed = set(permissions) | {'api_url', 'connection_profile', 'connection_transport', 'setup_route', 'choose_source'}
        if (not old or old.closed or old.transport_failed or not api
                or not api.running or not api.transport_available
                or old.connection_client.state != 'ready' or old.control_client
                or old.connection_transport or options.get('connection_transport')
                or not old.source_client or set(options) - allowed
                or options.get('api_url') != api.origin
                or any(type(value) is not bool or options.get(key, False) is not value
                       for key, value in permissions.items())):
            return False
        previous, selected = old.connection_profile, options.get('connection_profile')
        if (not isinstance(previous, dict) or not isinstance(selected, dict)
                or previous.get('method') != 'local' or selected.get('method') != 'local'):
            return False
        try:
            identity = local_module('connection_profiles').identity
            if identity(previous) != api.identity or identity(selected) != api.identity:
                return False
        except (ValueError, TypeError):
            return False
        # The queued callback must retain the same pending-operation protection
        # as _replace if another request began after guided_connect returned.
        if old.connection_blocker():
            return False
        old.setup_client.phase = 'ready'
        old.setup_client.set_message('connected', 'Connected. You can start an analysis.')
        old.setup_client.refresh()
        if options.get('setup_route') or options.get('choose_source'):
            # A finished guided setup opens New analysis; an explicit video-source choice keeps the device-search screen.
            old.page.runJavaScript("location.hash='photo-tasks';" if options.get('setup_route') else "location.hash='connections';")
        self.changing = False
        return True

    def preview(self):
        self.cancel_saved_connection()
        if self.changing or not self.window or self.window.closed:
            return
        self.changing = True
        self.window.setEnabled(False)
        fresh_connection = self.window.reconnect_available()
        QTimer.singleShot(0, lambda:self._replace({}, fresh_connection=True) if fresh_connection else self._replace({}))

    def change(self):
        self.cancel_saved_connection()
        if self.changing or not self.window or self.window.closed:
            return
        reason = self.window.connection_blocker()
        if reason and not self.window.reconnect_available():
            self.window.inline_module.information(self.window, _copy('p2.native.shell.launch.keep_current_workspace_f9e784', 'Keep current workspace'), reason)
            return
        self.changing = True
        current = self.window.api_client.origin if self.window.api_client else None
        dialog = local_module('connection_dialog').ConnectionDialog(
            self.data_dir, self.window, switching=True, current_origin=current,
            current_profile=self.window.connection_profile, reconnect=self.window.transport_failed,
            reconnect_consent=getattr(self.window, 'connection_consent', None),
            reconnect_server_instance_id=(getattr(self.window, 'connection_server_instance_id', None) or getattr(getattr(self.window, 'photo_tasks', None), 'state', {}).get('server_instance_id')),
            reconnect_permissions=self.window.connection_permissions)
        dialog.new_connection_blocker = lambda: (self.window.connection_blocker()
            if getattr(self.window.setup_client, 'phase', None) == 'installing' else '')
        try:
            if not self.window.inline_module.exec_dialog(dialog, self.window):
                self.changing = False
                return
            options = dialog.options
            repair_connection = dialog.reconnect
            fresh_connection = not repair_connection or getattr(dialog, 'fresh_connection', False)
        finally:
            dialog.deleteLater()
        self.window.setEnabled(False)
        # Finish the QAction/dialog signal stacks before deleting the old window.
        QTimer.singleShot(0, lambda: self._replace(options, fresh_connection=fresh_connection,
                                                  repair_connection=repair_connection))

    @staticmethod
    def release_options(options):
        transport = options.get('connection_transport')
        if transport:
            transport.close()
            transport.deleteLater()

    def _replace(self, options, *, fresh_connection=False, repair_connection=False):
        old = self.window
        if old is None or old.closed:
            self.release_options(options)
            self.changing = False
            return
        reason = old.connection_blocker()
        resume = local_module('connection_resume')
        profile = options.get('connection_profile')
        previous_sid = resume.server_identity(getattr(old, 'connection_server_instance_id', None)
            or getattr(getattr(old, 'photo_tasks', None), 'state', {}).get('server_instance_id'))
        next_sid = resume.server_identity(options.get('connection_server_instance_id'))
        transport = options.get('connection_transport')
        reconnect = bool(repair_connection is True and old.reconnect_available() and profile and previous_sid and next_sid == previous_sid
            and local_module('connection_profiles').identity(profile) == old.api_client.identity
            and ((profile['method'] == 'ssh' and transport and transport.state == 'ready'
                  and transport.origin == options.get('api_url')
                  and local_module('connection_profiles').identity(transport.profile) == old.api_client.identity)
                 or (profile['method'] in ('local', 'forwarded') and not transport
                     and profile.get('origin') == options.get('api_url') == old.api_client.origin)))
        fresh = (fresh_connection is True and old.reconnect_available()
                 and getattr(old.setup_client, 'phase', None) != 'installing')
        if reconnect and not fresh:
            # An expired auto-start receipt cannot prevent a user-requested
            # same-server repair or revive a preference revoked in another form.
            options = dict(options)
            options.update(old.connection_permissions)
            if not resume.current(self.data_dir, profile, options, options.get('connection_consent')):
                options.pop('connection_consent', None)
        elif fresh and options.get('connection_consent'):
            # A fresh choice can create a new pending receipt, but a queued
            # handoff must not inherit one revoked by another settings form.
            if not (resume.current(self.data_dir, profile, options, options['connection_consent'])
                    or resume.pending(self.data_dir, profile, options, options['connection_consent'])):
                options = dict(options)
                options.pop('connection_consent', None)
        if old.transport_failed and not (reconnect or fresh) and not reason:
            reason = _copy('p2.native.shell.launch.reconnect_to_the_same_server_and_check_the_previous_reques_0dd0ca', 'Reconnect to the same server and check the previous request first.')
        if reason and not (reconnect or fresh):
            self.release_options(options)
            old.setEnabled(True)
            if old.setup_client.phase == 'connecting':
                old.setup_client.phase = 'error'
                old.setup_client.message = reason
                old.setup_client.refresh()
            self.changing = False
            old.inline_module.information(old, _copy('p2.native.shell.launch.keep_current_workspace_f9e784', 'Keep current workspace'), reason)
            return
        quit_on_close = self.app.quitOnLastWindowClosed()
        self.app.setQuitOnLastWindowClosed(False)
        saved_assistant = old.assistant_client.session_settings()
        try:
            old.exit_approved = True  # Workspace replacement is not user exit.
            old.close()
            old.deleteLater()
            QCoreApplication.sendPostedEvents(old, QEvent.Type.DeferredDelete)
            self.window = None
            try:
                self.open(options)
            except (ValueError, OSError) as error:
                self.release_options(options)
                self.open({'welcome':True})
                self.window.inline_module.warning(self.window, _copy('setup.action.connections', 'Review connection settings'), _copy('p2.native.shell.launch.the_workspace_could_not_be_opened_the_disconnected_home_pa_241b00', 'The workspace could not be opened. The disconnected home page is open instead.\n{value0}', {'value0': error}))
            self.window.assistant_client.restore_session(saved_assistant)
        finally:
            saved_assistant.clear()
            self.app.setQuitOnLastWindowClosed(quit_on_close)
            self.changing = False


def main():
    parser = argparse.ArgumentParser(description='Efantas desktop UI: sample preview or server inspection')
    parser.add_argument('--data-dir', type=Path, help='Preview settings and cache directory (defaults to the OS app data directory)')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--preview', action='store_true', help='Open offline sample screens instead of the disconnected home page')
    modes.add_argument('--api-url', help='Local server URL to inspect (e.g. http://127.0.0.1:8792). Read-only by default; enable changes with individual options')
    modes.add_argument('--sample-session', type=Path, help='Session file from a separate sample server with --controls, for practicing sample start and stop')
    modes.add_argument('--restore-session', type=Path, help='Session file from a separate sample server with --restore-controls, for temporary configuration restore practice')
    parser.add_argument('--allow-server-tools', action='store_true', help='Enable search, device, analysis, log chat and review changes in the existing server tools')
    parser.add_argument('--allow-registration', action='store_true', help='Allow registration of new model cards and recovery of their request results')
    parser.add_argument('--allow-feedback', action='store_true', help='Allow report feedback on a server connection (does not control execution or deployment)')
    parser.add_argument('--allow-stop', action='store_true', help='Allow stopping the current search after confirmation')
    parser.add_argument('--allow-search', action='store_true', help='Allow starting a search with a new request/domain and tracking its command result')
    parser.add_argument('--allow-restart', action='store_true', help='Allow preparing the current query again and restarting its execution')
    parser.add_argument('--allow-restore', action='store_true', help='Allow saving a restored server/device stage configuration (execution restart is separate)')
    parser.add_argument('--allow-model-deploy', action='store_true', help='Allow adding/replacing registered models on devices (may stop the runner)')
    parser.add_argument('--allow-configuration', action='store_true', help='Allow saving execution chain settings and removing auxiliary stages on a server connection')
    parser.add_argument('--allow-promotion', action='store_true', help='Allow saving model card promotion approval on a server connection')
    parser.add_argument('--check-bundle', type=Path, help='Check app loading and modules, write JSON results and exit. With --api-url, also check the read-only view (deployment check)')
    args = parser.parse_args()
    if args.check_bundle and (args.allow_server_tools or args.sample_session or args.restore_session or args.allow_feedback or args.allow_promotion or args.allow_configuration or args.allow_model_deploy or args.allow_restore or args.allow_restart or args.allow_registration or args.allow_search or args.allow_stop):
        parser.error('--check-bundle is read-only and cannot be combined with sessions or change permissions.')
    if args.allow_server_tools and not args.api_url:
        parser.error('Specify --allow-server-tools with --api-url.')
    if args.allow_registration and not args.api_url:
        parser.error('Specify --allow-registration with --api-url.')
    if args.allow_feedback and not args.api_url:
        parser.error('Specify --allow-feedback with --api-url.')
    if args.allow_promotion and not args.api_url:
        parser.error('Specify --allow-promotion with --api-url.')
    if args.allow_configuration and not args.api_url:
        parser.error('Specify --allow-configuration with --api-url.')
    if args.allow_model_deploy and not args.api_url:
        parser.error('Specify --allow-model-deploy with --api-url.')
    if args.allow_stop and not args.api_url:
        parser.error('Specify --allow-stop with --api-url.')
    if args.allow_search and not args.api_url:
        parser.error('Specify --allow-search with --api-url.')
    if args.allow_restart and not args.api_url:
        parser.error('Specify --allow-restart with --api-url.')
    if args.allow_restore and not args.api_url:
        parser.error('Specify --allow-restore with --api-url.')
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('com.efantas.desktop')
    # Keep the existing settings directory while identifying the launcher to the shell.
    QCoreApplication.setOrganizationName('Efantas')
    QCoreApplication.setApplicationName('DesktopPreview')
    app = QApplication(sys.argv[:1])
    local_module('native_file_icons').install(app)
    app.setApplicationDisplayName('Efantas Desktop')
    app.setDesktopFileName('efantas-desktop')
    app.setWindowIcon(QIcon(str(ASSET_DIR / 'assets/app-icon.svg')))
    app.setApplicationVersion(APP_VERSION)
    if not args.check_bundle:
        source_launcher(app)
    data_dir = args.data_dir or Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    if args.check_bundle and not args.data_dir:
        import tempfile
        data_dir = Path(tempfile.mkdtemp(prefix='efantas-bundle-check-'))
    data_dir.mkdir(parents=True, exist_ok=True)
    # The splash and the early error boxes come before the window: give them the saved language now
    # (on first run, the installer's choice or the system language — settings.installer_language).
    _locale.set_language(startup_language(data_dir))
    if not (ASSET_DIR / 'index.html').is_file():
        if args.check_bundle:
            print(_copy('p2.native.shell.launch.app_screen_files_were_not_found_07b059', 'App screen files were not found.'), file=sys.stderr)
        else:
            QMessageBox.critical(None, 'Efantas', _copy('p2.native.shell.launch.app_screen_files_were_not_found_07b059', 'App screen files were not found.'))
        return 1
    options = dict(allow_server_tools=args.allow_server_tools, api_url=args.api_url, sample_session=args.sample_session, restore_session=args.restore_session, allow_feedback=args.allow_feedback, allow_promotion=args.allow_promotion, allow_configuration=args.allow_configuration, allow_model_deploy=args.allow_model_deploy, allow_restore=args.allow_restore, allow_restart=args.allow_restart, allow_registration=args.allow_registration, allow_search=args.allow_search, allow_stop=args.allow_stop)
    controller = WorkspaceController(app, data_dir, interactive_exit=not bool(args.check_bundle))
    startup = local_module('startup').StartupFlow(app, controller, ASSET_DIR / 'assets/mark.svg', APP_VERSION)
    error_box = None
    def failed(message):
        nonlocal error_box
        if args.check_bundle:
            print(message, file=sys.stderr)
            app.exit(1)
            return
        error_box = QMessageBox(QMessageBox.Icon.Critical, _copy('p2.native.shell.launch.efantas_startup_error_4b2491', 'Efantas startup error'), message)
        error_box.finished.connect(lambda _: app.exit(1))
        error_box.open()
    startup.failed.connect(failed)
    def ready(window):
        if args.check_bundle:
            window.connection_action.setEnabled(False)
            check_bundle(app, window, args.check_bundle)
        elif not (args.preview or args.api_url or args.sample_session or args.restore_session):
            QTimer.singleShot(0, controller.restore_saved_connection)
    startup.ready.connect(ready)
    options['welcome'] = not (args.preview or args.api_url or args.sample_session or args.restore_session or args.check_bundle)
    startup.start(options)
    return app.exec()


def source_launcher(app):
    """A source run on a Linux desktop keeps its own menu entry, which gives the window its dock icon (source_launcher.py).

    Before the first window, with the identity the app has just set; not for the frozen bundle (its installer writes the
    entry) and never a reason for the start to fail.
    """
    if getattr(sys, 'frozen', False):
        return 'skipped'
    try:
        script = Path(__file__).resolve()
        return local_module('source_launcher').ensure(
            platform=app.platformName(), window_class=app.applicationName(), desktop_id=app.desktopFileName(),
            name=app.applicationDisplayName(), script=script, checkout=script.parents[2], icon=ASSET_DIR / 'assets/app-icon.png')
    except Exception:  # noqa: BLE001 — a menu entry must never stop the app from starting
        return 'failed'


def startup_language(data_dir):
    """The language of the splash and the early error boxes: the saved one, or the first-run choice.

    A profile it cannot read (for example a deeply nested desktop.json, which raises RecursionError) gives the installer's
    choice or the system language here; opening the workspace then reports that profile as before.
    """
    settings = None
    try:
        settings = local_module('settings')
        return settings.DesktopSettings(data_dir).language
    except Exception:  # noqa: BLE001 — any failure is reported later by the startup flow, not here
        try:
            return settings.installer_language(data_dir) if settings else _locale.system_language()
        except Exception:  # noqa: BLE001
            return _locale.system_language()


def page_unsafe_methods(objects):
    """The published methods the page cannot call safely, as 'object.signature'. The page passes JSON values, which Qt
    turns into strings, numbers, booleans and enum values; a page call to a method that takes anything else, such as an
    object or a pointer, can crash the app. QWebChannel offers the page every public method that is not a signal."""
    from PySide6.QtCore import QMetaMethod, QMetaType

    def page_values(method):
        return all(bytes(method.parameterTypeName(k)).decode() in ('QString', 'int', 'bool', 'double')
                   or method.parameterMetaType(k).flags() & QMetaType.TypeFlag.IsEnumeration
                   for k in range(method.parameterCount()))
    odd = []
    for name, value in objects.items():
        meta = value.metaObject()
        for index in range(meta.methodCount()):
            method = meta.method(index)
            if (method.methodType() != QMetaMethod.MethodType.Signal and method.access() == QMetaMethod.Access.Public
                    and not page_values(method)):
                odd.append(name + '.' + bytes(method.methodSignature()).decode())
    return sorted(odd)


def check_bundle(app, window, destination):
    """Check the real entry and optional read-only API pages, then exit."""
    import time
    checks = []
    completed = False
    api_mode = window.api_client is not None
    destination = destination.resolve()
    timer = QTimer(window)
    timer.setInterval(250)
    # A published object that gains a method after the page has set up the web channel (a signal wired straight to a
    # plain method) stops sending its signals to the page: every registered object keeps the methods it had when the
    # window was built.
    published = dict(window.channel.registeredObjects())
    methods = window.published_methods

    def finish(ready):
        nonlocal completed
        if completed:
            return
        completed = True
        timer.stop()
        checks.append({'name': 'desktop content rendered', 'ok': bool(ready)})
        grown = sorted(name for name, value in published.items() if value.metaObject().methodCount() != methods.get(name))
        checks.append({'name': 'published objects keep their methods', 'ok': not grown, 'changed': grown})
        odd = page_unsafe_methods(published)
        checks.append({'name': 'published methods take only values the page can pass', 'ok': not odd, 'methods': odd})
        checks.append({'name': 'application icon and desktop identity',
                       'ok': not app.windowIcon().isNull() and not window.windowIcon().isNull()
                       and app.desktopFileName() == 'efantas-desktop'})
        checks.append({'name': 'renderer has no errors', 'ok': not window.page.console_errors})
        checks.append({'name': 'no blocked external requests', 'ok': not window.interceptor.blocked})
        checks.append({'name': 'assistant starts disconnected without a process',
                       'ok': not window.assistant_client.key and window.assistant_client.mcp.process is None})
        checks.append({'name': 'read-only capability scope' if api_mode else 'offline capability scope',
                       'ok': all(getattr(window, name, None) is None for name in
                                 ('control_client', 'feedback_client', 'promotion_client', 'chain_client'))})
        try:
            connection = local_module('connection_dialog').ConnectionDialog(window.desktop_settings.path.parent)
            connection.mode.setCurrentIndex(connection.mode.findData('preview'))
            connection.accept()
            for name in ('native_theme', 'window_chrome', 'selection_list', 'app_locale', 'confirmation', 'assistant_local', 'inline_dialogs', 'llm_connection', 'app_capture', 'first_setup', 'screen_region', 'local_llm_client', 'photo_tasks', 'task_extensions', 'task_documents', 'server_llm', 'assistant_setup', 'server_tools', 'ui_diagnostics', 'preview_errors', 'prompt_flow', 'prompt_plan', 'read_api', 'monitor_api', 'startup', 'assistant_protocol', 'assistant_mcp', 'assistant_api', 'assistant_credentials', 'llm_compatibility', 'sample_control', 'feedback_api', 'promotion_control', 'registration_api', 'chain_control', 'model_deploy', 'config_restore', 'search_restart', 'search_request', 'search_stop', 'settings', 'server_info', 'command_result'):
                local_module(name)
            if not local_module('llm_compatibility').load_registry():
                raise ValueError(_copy('p2.native.shell.launch.llm_compatibility_measurement_data_is_missing_00d063', 'LLM compatibility measurement data is missing.'))
            checks.append({'name': 'native connection and command modules present', 'ok': connection.options == {}})
        except Exception as error:
            checks.append({'name': 'native modules present', 'ok': False, 'error': str(error)})
        report = {'passed': all(c['ok'] for c in checks), 'version': APP_VERSION,
                  'frozen': bool(getattr(sys, 'frozen', False)),
                  'mode': 'api-read-only' if api_mode else 'offline', 'checks': checks}
        code = 0 if report['passed'] else 1
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            window.grab().save(str(destination.with_suffix('.png')))
            destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        except OSError as error:
            print('Could not save deployment check results: {value0}'.format(value0=error), file=sys.stderr)
            code = 1
        window.close()
        app.exit(code)

    common_home = ("document.querySelector('.wb-input-grid') && "
                   "document.querySelectorAll('.wb-input-card[href=\"#photo-tasks\"]').length===4 && "
                   "window.EfantasWorkbench?.catalog().length===22 && document.querySelector('#main a[href=\"#features\"]') && "
                   "!document.querySelector('#flow-request')")
    home_content = common_home if api_mode else "document.querySelector('.workspace-start')"
    shell = "window.EfantasDesktop?.ready && document.querySelector('#main h1') && (" + home_content + ")"
    # The workbench keeps the lower area (activity) closed until a run needs it; closed, its toggle reads collapsed.
    steps = [('home', '', shell), ('assistant and bottom workflow', '',
             "EfantasPlatform.assistantApi && document.querySelector('#assistant-connect') && document.querySelector('#assistant-send').disabled && (window.EfantasWorkbenchShell?.snapshot().ready ? (EfantasWorkbenchShell.snapshot().panels.includes('activity') ? document.querySelector('#workflow-progress').closest('#workbench-dock') : document.querySelector('#workflow-progress') && document.querySelector('#workflow-toggle')?.getAttribute('aria-expanded')==='false') : document.querySelector('#workflow-progress').parentElement.classList.contains('app-body'))")]
    # Closed at first, the lower area is opened: the workflow it holds must be drawn inside the dock, not only exist. The page
    # always asks for the dock, so a dock that did not load fails here (after 12 s) instead of passing over the old layout;
    # the area is opened inside the condition, once the dock is ready (opening an open area does nothing).
    steps.append(('bottom workflow opens in the dock', '',
                  "window.EfantasWorkbenchShell?.snapshot().ready && (EfantasWorkbenchShell.reveal('activity'), true) && "
                  "document.querySelector('#workflow-progress')?.closest('#workbench-dock') && document.querySelector('#workflow-progress').getBoundingClientRect().height>0"))
    if api_mode:
        steps.append(('server home', '', "EfantasDesktop.provider.snapshot().connected && EfantasDesktop.configuration.snapshot().status==='ready' && document.querySelector('.wb-status-grid') && (" + common_home + ")"))
        for mode in ('beginner', 'general', 'researcher', 'developer'):
            steps.append((mode + ' workspace',
                          "document.querySelector('#workspace-mode input[value=" + mode + "]').click()",
                          "EfantasDesktop.workspace.snapshot().mode===" + json.dumps(mode) + " && document.querySelector('#workspace-switch-overlay').hidden && !document.querySelector('#main').hasAttribute('aria-busy') && (" + common_home + ")"))
        for route, view in (('photo-tasks', 'compose'), ('activity', 'activity'), ('analysis-results', 'results'),
                            ('task-models', 'models'), ('identity', 'identity'), ('references', 'references')):
            steps.append((route + ' common analysis view', "location.hash=" + json.dumps(route),
                          "location.hash===" + json.dumps('#' + route) + " && document.querySelector('.photo-tasks[data-analysis-view=" + view + "]') && document.querySelector('#workspace-sidebar [data-route=" + route + "][aria-current=page]') && document.querySelector('#workflow-progress [data-photo-summary]')"))
        steps.extend([
            ('model library', "location.hash='models'", "EfantasDesktop.models.snapshot().status==='ready' && document.querySelector('.workflow-trail')"),
            ('execution chain', "location.hash='chain'", "location.hash==='#chain' && EfantasDesktop.models.snapshot().status==='ready' && document.querySelector('#workflow-progress .execution-summary') && !document.querySelector('#workflow-progress a')"),
            ('layer graph', '', "EfantasDesktop.layerGraph && document.querySelector('.layer-graph') && document.querySelector('[data-layer-source=stored]')"),
            ('configuration comparison', "location.hash='configuration'", "EfantasDesktop.configuration.snapshot().status==='ready' && document.querySelectorAll('.config-stages>section').length===3"),
            ('tasks', "location.hash='tasks'", "EfantasDesktop.tasks.snapshot().status==='ready'"),
            ('domains', "location.hash='domains'", "EfantasDesktop.domains.snapshot().status==='ready'"),
            ('live monitor', "location.hash='monitor'", "EfantasDesktop.monitor.snapshot().status==='ready' && document.querySelector('#monitor-camera') && document.querySelector('#workflow-progress [data-context-summary=monitor]') && !document.querySelector('#workflow-progress [aria-current=step], #workflow-progress [data-role-step]')"),
            ('results', "location.hash='results'", "location.hash==='#results' && EfantasDesktop.provider.snapshot().connected && document.querySelector('#workflow-progress .execution-summary') && !document.querySelector('#workflow-progress [data-context-summary=monitor], #workflow-progress [aria-current=step], #workflow-progress [data-role-step]')"),
        ])
    steps.extend([
        ('feature library', "location.hash='features'",
         "location.hash==='#features' && window.EfantasFeatureHub && document.querySelector('#feature-hub-query') && document.querySelectorAll('[data-feature-card]').length===22 && document.querySelectorAll('[data-feature-category]').length===7 && document.querySelector('#workspace-sidebar [data-route=features][aria-current=page]')"),
        ('resizable panels', '', "EfantasPanels && document.querySelectorAll('.panel-resizer[role=separator]').length===3 && EfantasPanels.snapshot().actual.main>0"),
        ('server tools catalog', "location.hash='tools'", "EfantasPlatform.serverTools && document.querySelectorAll('[data-server-tool]').length===7 && !document.querySelector('[data-route=tools]').hidden"),
        ('progress overview', "location.hash='progress'", "document.querySelector('#prompt-now-title') && document.querySelector('#prompt-form') && !document.querySelector('[data-route=progress]').hidden"),
        ('app settings', "location.hash='settings'", "EfantasPlatform.settingsApi && EfantasAppSettings.snapshot().ready && document.querySelector('#term-help-enabled') && document.querySelector('.term-help-demo .term-help-word')"),
        ('local LLM settings and native bridge', '', "EfantasPlatform.localLlm && EfantasDesktop.localLlm && document.querySelector('#local-llm-heading')"),
        ('term help off', "document.querySelector('#term-help-enabled').click()", "!EfantasAppSettings.snapshot().pending && !EfantasAppSettings.snapshot().term_help && document.body.dataset.termHelp==='off'"),
        ('term help restored', "document.querySelector('#term-help-enabled').click()", "!EfantasAppSettings.snapshot().pending && EfantasAppSettings.snapshot().term_help && document.body.dataset.termHelp==='on'"),
    ])
    active = None
    entered = False
    waiting = False
    deadline = 0

    def inspect(value):
        nonlocal waiting, active
        waiting = False
        if completed:
            return
        if value:
            if api_mode:
                checks.append({'name': active[0], 'ok': True})
                try:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    window.grab().save(str(destination.with_name(destination.stem + '-' + active[0].replace(' ', '-') + '.png')))
                except OSError as error:
                    checks.append({'name': 'capture output', 'ok': False, 'error': str(error)})
                    finish(False)
                    return
            active = None

    def tick():
        nonlocal active, entered, waiting, deadline
        if completed:
            return
        if active is None:
            if not steps:
                finish(True)
                return
            active = steps.pop(0)
            entered = False
            deadline = time.monotonic() + 12
        if time.monotonic() > deadline:
            checks.append({'name': active[0], 'ok': False, 'error': 'screen or server data did not become ready within 12 seconds'})
            finish(False)
            return
        if waiting:
            return
        if not entered:
            entered = True
            if active[1]:
                window.page.runJavaScript(active[1])
                return
        waiting = True
        window.page.runJavaScript('Boolean(' + active[2] + ')', inspect)

    def out_of_time():
        # The whole check ran out of time: name the step it was on, so a late start still says where it stopped
        # (a step started late can outlive its own 12 seconds).
        if not completed and active is not None:
            checks.append({'name': active[0], 'ok': False, 'error': 'the whole check ran out of time on this step'})
        finish(False)

    timer.timeout.connect(tick)
    timer.start()
    QTimer.singleShot(90000 if api_mode else 15000, out_of_time)


if __name__ == '__main__':
    raise SystemExit(main())
