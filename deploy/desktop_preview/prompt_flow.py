"""One reviewed desktop plan, executed through the existing command journal.

The server owns export/deploy/search. Closing the app stops scheduling new steps;
the command journal continues to identify any already submitted server operation.
"""
import json
import os
from pathlib import Path
import re
import time
import importlib.util



def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

_spec = importlib.util.spec_from_file_location("prompt_sllm", Path(__file__).with_name("sllm_client.py"))
_sllm = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_sllm)

_options_spec = importlib.util.spec_from_file_location("prompt_options", Path(__file__).with_name("search_request.py"))
_options = importlib.util.module_from_spec(_options_spec); _options_spec.loader.exec_module(_options)

_locale_spec = importlib.util.spec_from_file_location("prompt_locale", Path(__file__).with_name("app_locale.py"))
_locale = importlib.util.module_from_spec(_locale_spec); _locale_spec.loader.exec_module(_locale)

_preview_spec = importlib.util.spec_from_file_location("prompt_preview_errors", Path(__file__).with_name("preview_errors.py"))
_preview = importlib.util.module_from_spec(_preview_spec); _preview_spec.loader.exec_module(_preview)


from PySide6.QtCore import QObject, QTimer, Signal, Slot


class PromptFlow(QObject):
    stateChanged = Signal(str)

    def __init__(self, chain, planner, path, parent=None):
        super().__init__(parent)
        self.chain, self.planner, self.path = chain, planner, Path(path)
        self.closed = self.active = self.loading = False
        self.epoch = 0
        self.plan = None
        self.plan_language = None
        self.source_client = None
        self.discovery = None
        self.model_selections = None
        self.graph_planner = None
        self.preview_enabled = False
        self.values = None
        self.index = 0
        self.expected_revision = None
        self.waiting = False
        self.last_command = None
        self.state = {'phase': 'idle', 'title': _copy('p2.controls.prompt_flow.c201', 'Target to find'), 'message': _copy('p2.controls.prompt_flow.c213', 'Enter the target you want to find. Review the execution plan prepared by the app, then start the search.'), 'history': []}
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh)
        try:
            saved = json.loads(self.path.read_text())
            if saved.get('version') == 1 and saved.get('origin') == getattr(chain.read_client, 'identity', chain.read_client.origin) and isinstance(saved.get('state'), dict):
                previous = saved['state']
                self.state = {'history': [h for h in previous.get('history', []) if isinstance(h, dict)
                                         and isinstance(h.get('title'), str) and type(h.get('at')) in (int, float)][-30:],
                              'request': previous.get('request') if isinstance(previous.get('request'), str) else ''}
                self.state.update(phase='interrupted', title=_copy('p2.native.assistant.prompt_flow.previous_progress', 'Previous progress'), message=_copy('p2.native.assistant.prompt_flow.the_app_was_reopened_only_outcomes_of_submitted', 'The app was reopened. Only outcomes of submitted commands are queried. Remaining steps do not run automatically.'))
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self.chain.stateChanged.connect(self._changed)

    def _release(self):
        if self.chain.workflow_owner is self:
            self.chain.workflow_owner = None
            if not self.chain.busy and not self.chain.unresolved:
                self.chain.review = None
            # Release may run inside stateChanged. Publish after that outer signal
            # finishes, so WebChannel cannot receive an older busy=True last.
            QTimer.singleShot(0, self.chain._emit)

    def _set(self, phase, title, message='', **extra):
        previous = self.state.get('title')
        history = list(self.state.get('history') or [])
        if title != previous:
            history.append({'at': time.time(), 'title': title})
        self.state.update(phase=phase, title=title, message=message, history=history[-30:], updated_at=time.time(), **extra)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'version': 1, 'origin': getattr(self.chain.read_client, 'identity', self.chain.read_client.origin), 'state': self.state}, ensure_ascii=False))
            os.replace(temporary, self.path)
        except OSError:
            self.active = False
            self._clear_preview_error()
            self.state.update(phase='error', title=_copy('p2.native.assistant.prompt_flow.could_not_save_progress', 'Could not save progress'), message=_copy('p2.native.assistant.prompt_flow.later_steps_will_not_run_check_submitted_commands', 'Later steps will not run. Check submitted commands in task status.'))
            self._release()
            self.publish()
            return False
        self.publish()
        return True

    def publish(self):
        if not self.closed:
            self.stateChanged.emit(json.dumps({**self.state, 'active': self.active, 'loading': self.loading,
                'command_pending': self.chain.busy or self.chain.unresolved or self.chain.journal_error}, ensure_ascii=False))

    def _clear_preview_error(self):
        for key in ('llm_connection_error', 'preview_error', 'preview_message_key'):
            self.state.pop(key, None)

    def _error(self, message, *, preserve_preview_error=False):
        if not preserve_preview_error:
            self._clear_preview_error()
        self.active = self.loading = self.waiting = False
        self._set('error', _copy('p2.native.assistant.prompt_flow.progress_stopped', 'Progress stopped'), str(message))
        self._release()

    def _snapshot(self, ready):
        epoch = self.epoch
        values = {}
        paths = ['/api/state', '/api/device', '/api/device/config', '/api/domains', '/api/state']
        if self.preview_enabled:
            paths.insert(-1, '/api/llm/capabilities')
        if self.graph_planner:
            paths.insert(-1, '/api/chain/capabilities')
        first = None
        self.loading = True
        def next_read():
            nonlocal first
            if self.closed or epoch != self.epoch:
                return
            if not paths:
                self.loading = False
                if self.chain.searching.state_key(first) != self.chain.searching.state_key(values['/api/state']):
                    self._error(_copy('p2.native.assistant.prompt_flow.another_search_or_condition_change_occurred_during_preparation', 'Another search or condition change occurred during preparation. Prepare the request again.'))
                    return
                ready(values)
                return
            path = paths.pop(0)
            def receive(status, value, ok):
                nonlocal first
                if self.closed or epoch != self.epoch:
                    return
                if not ok or status != 200 or not isinstance(value, dict):
                    if path == '/api/chain/capabilities' and status in (404, 501):
                        values[path] = None; next_read(); return
                    self._error(_copy('p2.native.assistant.prompt_flow.could_not_retrieve_the_latest_server_configuration_domain', 'Could not retrieve the latest server configuration, domain, and execution state. Connect and prepare again.'))
                    return
                if first is None:
                    first = value
                values[path] = value
                next_read()
            self.chain._request('GET', path, None, receive)
        next_read()

    def _build(self, data, values):
        plan = self.planner.build(data['request'], values['/api/domains'], values['/api/device'], values['/api/device/config'],
                                  values['/api/state'], data.get('selection'), data.get('source'),
                                  model_selections=self.model_selections() if self.model_selections else None,
                                  locale=self.plan_language)
        if plan.get('question'):
            return plan
        if self.graph_planner:
            plan = self.graph_planner.attach(plan, values['/api/device'], data.get('composition'), values.get('/api/chain/capabilities'), locale=self.plan_language)
        if data.get('source_id'): plan['source_id'] = data['source_id']
        if data.get('preview'):
            plan.update({k: data[k] for k in ('preview', 'preview_expires', 'llm', 'llm_revision', 'llm_profiles')})
        plan['search_options'] = _options.search_options(data.get('search_options', {}), defaults=True)
        self._permissions(plan)
        return plan

    def _validate_graph(self, plan, values, ready, failed=None):
        caps = values.get('/api/chain/capabilities')
        if not self.graph_planner or not caps:
            self.state['graph_validation'] = {'supported': False, 'message': _copy('p2.native.assistant.prompt_flow.the_server_does_not_support_model_combination_validation', 'The server does not support model-combination validation. The app checked only the basic roles.')}
            ready(); return
        epoch = self.epoch
        self.loading = True
        self.state['graph_validation'] = {'supported': True, 'pending': True, 'message': _copy('p2.native.assistant.prompt_flow.the_server_is_checking_the_model_combination', 'The server is checking the model combination.')}
        self.publish()
        def received(status, value, ok):
            if self.closed or epoch != self.epoch: return
            self.loading = False
            valid = ok and status == 200 and isinstance(value, dict) and value.get('ok') is True and value.get('revision') == plan['revision']
            self.state['graph_validation'] = {'supported': True, 'pending': False, 'ok': valid, 'result': value if isinstance(value, dict) else {}}
            if not valid:
                problems = value.get('problems') or [] if isinstance(value, dict) else []
                message = '; '.join(str(p.get('slot') or '') + ': ' + str(p.get('why') or '') for p in problems if isinstance(p, dict)) or _copy('p2.native.assistant.prompt_flow.server_validation_failed_or_the_configuration_changed_prepare', 'Server validation failed or the configuration changed. Prepare again.')
                (failed or self._error)(message); return
            ready()
        self.chain._request('POST', '/api/chain/validate', self.graph_planner.validation_body(plan, caps), received)

    def _permissions(self, plan):
        if any(s['action'] == 'deploy' for s in plan['steps']) and not self.chain.allow_deploy:
            raise ValueError(_copy('p2.native.assistant.prompt_flow.model_preparation_is_required_enable_model_preparation_and', 'Model preparation is required. Enable model preparation and deployment in the device connection.'))
        if any(s['action'] in ('set_layer', 'remove_layer') for s in plan['steps']) and not self.chain.allow_edit:
            raise ValueError(_copy('p2.native.assistant.prompt_flow.configuration_changes_are_required_enable_execution_configuration_editing', 'Configuration changes are required. Enable execution configuration editing in the device connection.'))

    def _preview(self, data, values, ready):
        self._clear_preview_error()
        selected, _ = self.planner.select(data['request'], values['/api/domains'], data.get('selection'))
        if not selected:
            ready(values); return  # Ask which domain before compiling a request.
        caps = values['/api/llm/capabilities']
        choices = data.get('llm') or {}
        if not isinstance(choices, dict) or any(k not in ('query_compile', 'report', 'server_chat') for k in choices):
            raise ValueError(_copy('p2.native.assistant.prompt_flow.check_the_llm_profiles_for_each_purpose', 'Check the LLM profiles for each purpose.'))
        llm = {k: choices.get(k) or (caps.get('defaults') or {}).get(k) for k in ('query_compile', 'report', 'server_chat')}
        sample = all(v == 'sample' for v in llm.values())
        if sample:
            llm = {}  # Server's no-edge demonstration; no external LLM profile.
        if not caps.get('revision') or any(not isinstance(v, str) or v not in (caps.get('profiles') or {}) for v in llm.values()):
            raise ValueError(_copy('p2.native.assistant.prompt_flow.the_server_must_provide_llm_profiles_for_request', 'The server must provide LLM profiles for request interpretation and reports.'))
        epoch = self.epoch
        self.loading = True
        if not self._set('interpreting', _copy('p2.native.assistant.prompt_flow.interpreting_the_sample_request', 'Interpreting the sample request') if sample else _copy('p2.native.assistant.prompt_flow.the_llm_is_interpreting_the_request', 'The LLM is interpreting the request'), _copy('p2.native.assistant.prompt_flow.the_search_conditions_reviewed_here_are_preserved_for', 'The search conditions reviewed here are preserved for execution.')):
            return
        def received(status, value, ok):
            if self.closed or epoch != self.epoch: return
            self.loading = False
            preview_failure = False
            try:
                if (not ok or type(status) is not int or status != 200 or not isinstance(value, dict) or value.get('ok') is not True
                        or 'code' in value):
                    if status == 503 and isinstance(value, dict) and isinstance(value.get('sllm'), dict):
                        self.state['sllm_error'] = _sllm.advice(value['sllm'])
                        self.state['sllm_retry'] = value.get('retry') is True
                        self._error(_copy('p2.native.assistant.prompt_flow.could_not_prepare_the_request_interpretation_sllm', 'Could not prepare the request-interpretation sLLM. ') + self.state['sllm_error']['action'])
                        return
                    advice = _preview.classify(status, value)
                    self.state['preview_error'] = advice['preview_error']
                    preview_failure = True
                    if advice['llm_connection_error']:
                        self.state['llm_connection_error'] = True
                    key, message = advice['message_key'], advice['message']
                    if key:
                        self.state['preview_message_key'] = key
                        message = _locale.text(key, fallback=message)
                    raise ValueError(message)
                interpretation = value.get('interpretation') or {}
                targets = [t.get('type') for t in interpretation.get('targets', [])]
                domain = value.get('domain') or {}
                choice = next((o for o in self.planner.choices(values['/api/domains']) if o['domain'] == domain.get('name')
                               and o['version'] == domain.get('version') and set(o['targets']) == set(targets)), None)
                if not choice or not value.get('preview_token') or not interpretation.get('query_id') or type(value.get('preview_ttl_s')) not in (float, int) or value['preview_ttl_s'] <= 0:
                    raise ValueError(_copy('p2.native.assistant.prompt_flow.the_interpreted_target_does_not_match_the_current', 'The interpreted target does not match the current domain. Clarify the request or select another domain.'))
                data.update(selection=choice, preview=value, preview_expires=time.time() + value['preview_ttl_s'],
                            llm=llm, llm_revision=caps['revision'], llm_profiles=caps['profiles'])
                if value.get('llm_revision') and value['llm_revision'] != caps['revision']:
                    raise ValueError(_copy('p2.native.assistant.prompt_flow.llm_settings_changed_during_interpretation_prepare_again', 'LLM settings changed during interpretation. Prepare again.'))
                if value.get('config_revision') and value['config_revision'] != values['/api/device/config']['requested']['revision']:
                    raise ValueError(_copy('p2.native.assistant.prompt_flow.model_configuration_changed_during_interpretation_prepare_again', 'Model configuration changed during interpretation. Prepare again.'))
                ready(values)
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                self._error(error, preserve_preview_error=preview_failure)
        self.chain._request('POST', '/api/search/preview', {'request': data['request'], 'domain': selected['domain'],
                            'domain_version': selected['version'], 'llm': llm}, received)

    def _validate_preview(self, values):
        if not self.plan.get('preview'): return
        if time.time() >= self.plan['preview_expires']:
            raise ValueError(_copy('p2.native.assistant.prompt_flow.the_reviewed_interpretation_expired_applied_models_are_kept', 'The reviewed interpretation expired. Applied models are kept and later steps are stopped. Prepare the request again.'))
        caps = values['/api/llm/capabilities']
        if caps.get('revision') != self.plan['llm_revision'] or caps.get('profiles') != self.plan['llm_profiles']:
            raise ValueError(_copy('p2.native.assistant.prompt_flow.the_llm_profile_changed_prepare_the_request_again', 'The LLM profile changed. Prepare the request again.'))

    @Slot(str)
    def compose(self, raw):
        if self.closed or self.active or self.loading or self.state.get('phase') != 'review' or not self.plan or not self.values:
            return
        try:
            if len(raw) > 65536: raise ValueError(_copy('p2.native.assistant.prompt_flow.the_block_draft_is_too_large', 'The block draft is too large.'))
            rows = json.loads(raw)
            plan = self._build({**self.plan, 'composition': rows}, self.values)
            def accept():
                self.plan = plan
                self._set('review', _copy('p2.native.assistant.prompt_flow.review_the_block_configuration', 'Review the block configuration'), _copy('p2.native.assistant.prompt_flow.the_server_supports_this_model_combination_confirm_below', 'The server supports this model combination. Confirm below to prepare and run it.'), plan=plan, graph_error='')
            self._validate_graph(plan, self.values, accept, lambda message: self._set('review', _copy('p2.native.assistant.prompt_flow.review_the_block_configuration', 'Review the block configuration'), message, graph_error=message))
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            self._set('review', _copy('p2.native.assistant.prompt_flow.review_the_block_configuration', 'Review the block configuration'), str(error), graph_error=str(error))

    @Slot(str)
    def prepare(self, raw):
        if self.closed or self.active or self.loading:
            return
        blocked = getattr(self.chain, 'capability_guard', lambda action: '')('start_search')
        if blocked:
            self._error(blocked)
            return
        if not self.chain.allow_search:
            self._error(_copy('p2.native.assistant.prompt_flow.enable_new_searches_in_the_workspace_connection', 'Enable new searches in the workspace connection.'))
            return
        if self.chain.busy or self.chain.unresolved or self.chain.journal_error:
            self._error(_copy('p2.native.assistant.prompt_flow.check_the_previous_command_outcome_first_the_same', 'Check the previous command outcome first. The same command is not sent again.'))
            return
        if self.chain.workflow_owner not in (None, self):
            self._error(_copy('p2.native.assistant.prompt_flow.another_app_operation_is_running_check_its_outcome', 'Another app operation is running. Check its outcome before preparing again.'))
            return
        try:
            if len(raw) > 16000:
                raise ValueError(_copy('p2.native.assistant.prompt_flow.the_request_is_too_large', 'The request is too large.'))
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get('request'), str):
                raise ValueError(_copy('p2.shell.desktop.417bc870bc', 'Enter the target you want to find.'))
            selected = self.source_client.selection if self.source_client else None
            if selected:
                if not selected.get('usable'):
                    raise ValueError(selected.get('reason') or _copy('p2.native.assistant.prompt_flow.the_selected_video_cannot_be_connected_to_analysis', 'The selected video cannot be connected to analysis yet.'))
                data['source'] = selected['source']
                if selected.get('source_id'): data['source_id'] = selected['source_id']
        except (ValueError, TypeError) as error:
            self._error(error)
            return
        self.epoch += 1
        self.plan = None
        # Pin presentation for exact review checks; app-language changes must
        # not alter the approved plan or weaken comparison of execution inputs.
        self.plan_language = _locale.language()
        self.state = {'history': [], 'request': data['request']}
        self.chain.workflow_owner = self
        self.chain._emit()
        if not self._set('planning', _copy('p2.native.assistant.prompt_flow.selecting_models', 'Selecting models'), _copy('p2.native.assistant.prompt_flow.checking_models_for_the_requested_target_and_the', 'Checking models for the requested target and the current device settings.')):
            return
        def planned(values):
            try:
                plan = self._build(data, values)
                if plan.get('question'):
                    self._set('question', plan['question'], _copy('p2.native.assistant.prompt_flow.choose_below_to_continue_preparation', 'Choose below to continue preparation.'), question=plan)
                    self._release()
                    return
                self.values = values
                def accept():
                    self.plan = plan
                    self._set('review', _copy('p2.html.confirm_title', 'Start with these settings?'), _copy('p2.native.assistant.prompt_flow.review_the_details_below_starting_prepares_and_runs', 'Review the details below. Starting prepares and runs the steps in order.'), plan=plan, question=None, graph_error='')
                self._validate_graph(plan, values, accept)
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                self._error(error)
        def snapshot_ready(values):
            epoch = self.epoch
            def continue_plan(suggestion=None):
                if self.closed or epoch != self.epoch: return
                self.loading = False
                if suggestion and not data.get('selection'):
                    data['selection'] = suggestion
                try:
                    if self.preview_enabled: self._preview(data, values, planned)
                    else: planned(values)
                except (ValueError, TypeError, KeyError, AttributeError) as error: self._error(error)
            try:
                if self.discovery and data.get('discover') is True and not data.get('selection'):
                    self.loading = True
                    if not self._set('discovering', _copy('p2.native.assistant.prompt_flow.finding_models_for_the_request', 'Finding models for the request'), _copy('p2.native.assistant.prompt_flow.when_an_llm_is_connected_it_interprets_the', 'When an LLM is connected, it interprets the request first. Registered models, the PC library, and HF candidates are checked together.')):
                        self.loading = False
                        return
                    self.discovery.search(data['request'], values['/api/domains'], values['/api/device'], continue_plan)
                else: continue_plan()
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                self._error(error)
        self._snapshot(snapshot_ready)

    @Slot()
    def start(self):
        if self.closed or self.active or self.loading or not self.plan or self.state['phase'] != 'review' or self.state.get('graph_error'):
            return
        selected = self.source_client.selection if self.source_client else None
        if selected and (not selected.get('usable') or selected.get('source') != self.plan['source'] or selected.get('source_id') != self.plan.get('source_id')):
            self._error(_copy('p2.native.assistant.prompt_flow.the_video_selection_changed_prepare_the_execution_plan', 'The video selection changed. Prepare the execution plan again.'))
            return
        self.active = True
        self.chain.workflow_owner = self
        self.index = 0
        self.last_command = None
        self.expected_revision = self.plan['revision']
        if not self._set('checking', _copy('p2.native.assistant.prompt_flow.checking_execution_conditions', 'Checking execution conditions'), _copy('p2.native.assistant.prompt_flow.checking_that_the_selected_models_target_and_video', 'Checking that the selected models, target, and video have not changed.')):
            return
        def confirmed(values):
            try:
                self._validate_preview(values)
                rebuilt = self._build(self.plan, values)
                if rebuilt != self.plan:
                    raise ValueError(_copy('p2.native.assistant.prompt_flow.models_domain_or_execution_conditions_changed_after_review', 'Models, domain, or execution conditions changed after review. Prepare again.'))
                self._validate_graph(rebuilt, values, lambda: self._advance(values))
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                self._error(error)
        self._snapshot(confirmed)

    def _advance(self, values=None):
        if not self.active or self.closed:
            return
        if values is None:
            self._snapshot(self._advance)
            return
        try:
            state, config, device = (values[k] for k in ('/api/state', '/api/device/config', '/api/device'))
            domain = next((d for d in values['/api/domains'].get('domains', []) if d.get('domain') == self.plan['selection']['domain']), None)
            if domain != self.plan['domain_source'] or state.get('search_generation') != self.plan['generation']:
                raise ValueError(_copy('p2.native.assistant.prompt_flow.another_request_or_domain_change_stopped_the_remaining', 'Another request or domain change stopped the remaining automatic steps.'))
            if (config.get('requested') or {}).get('revision') != self.expected_revision:
                raise ValueError(_copy('p2.native.assistant.prompt_flow.an_unexpected_configuration_change_stopped_the_remaining_automatic', 'An unexpected configuration change stopped the remaining automatic steps.'))
            if {k: state.get(k) for k in self.plan['options']} != self.plan['options']:
                raise ValueError(_copy('p2.native.assistant.prompt_flow.execution_options_changed_review_the_changes_again', 'Execution options changed. Review the changes again.'))
            step = self.plan['steps'][self.index]
            action = step['action']
            data = {k: v for k, v in step.items() if k != 'title'}
            if action == 'start_search':
                self._validate_preview(values)
                data.update(expected_revision=self.expected_revision, request=self.plan['request'], source=self.plan['source'],
                            domain=self.plan['selection']['domain'], domain_version=self.plan['selection']['version'],
                            search_options=self.plan.get('search_options', {}))
                if self.plan.get('source_id'): data['source_id'] = self.plan['source_id']
                if self.plan.get('preview'):
                    data.update(preview_token=self.plan['preview']['preview_token'], preview_query_id=self.plan['preview']['interpretation']['query_id'],
                                llm=self.plan['llm'], llm_revision=self.plan['llm_revision'])
                    if self.plan['preview'].get('llm_revision'):
                        data['expected_llm_revision'] = self.plan['preview']['llm_revision']
            else:
                data['source'] = self.chain_source(device)
            self.waiting = True
            if not self._set('working', step['title'], _copy('p2.native.assistant.prompt_flow.checking_server_conditions_for_this_step', 'Checking server conditions for this step.'), step=self.index, command_id=None, command_status=None):
                return
            self.chain.prepare(json.dumps(data), owner=self)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self._error(error)

    @staticmethod
    def chain_source(device):
        return {'layers': device['chain']['layers'], 'chain': device['chain']['chain_names']}

    def _changed(self, raw):
        if self.closed:
            return
        value = json.loads(raw)
        if not self.active or not self.waiting:
            self.publish()
            return
        step = self.plan['steps'][self.index]
        if value.get('action') != step['action']:
            return
        outcome = value.get('outcome')
        if outcome == 'review':
            # Review tokens are native and scoped to this already approved plan.
            self.chain.submit(value['review']['token'], owner=self)
            return
        if outcome in ('rejected', 'execution_error', 'cancelled'):
            self._error(value.get('message') or _copy('p2.native.assistant.prompt_flow.the_server_could_not_complete_the_request', 'The server could not complete the request.'))
            return
        if outcome in ('saved', 'started') and not value.get('unresolved'):
            command_id = value.get('command_id')
            if not command_id or command_id == self.last_command:
                return
            self.last_command = command_id
            self.waiting = False
            if outcome == 'started':
                self.active = False
                self._set('observing', _copy('p2.native.assistant.prompt_flow.checking_execution_start', 'Checking execution start'), _copy('p2.native.assistant.prompt_flow.the_server_started_the_search_continuing_to_query', 'The server started the search. Continuing to query its current status.'),
                          query_id=value.get('query_id'), generation=value.get('generation'), command_id=command_id)
                self._release()
                self.timer.start()
                self.refresh()
            else:
                self.expected_revision = value.get('saved_revision')
                self.index += 1
                if self._set('working', _copy('p2.native.assistant.prompt_flow.preparing_the_next_execution_step', 'Preparing the next execution step'), _copy('p2.native.assistant.prompt_flow.confirmed_the_previous_step_s_saved_result', "Confirmed the previous step's saved result."), step=self.index, command_id=command_id):
                    QTimer.singleShot(0, self._advance)
            return
        title = _copy('analysis.pending.heading', 'Checking request result') if outcome in ('unknown', 'failed') else step['title']
        self._set('working', title, value.get('message') or '', command_id=value.get('command_id'), command_status=outcome,
                  logs=value.get('progress') or [])

    @Slot()
    def refresh(self):
        self.publish()
        if self.closed or self.loading:
            return
        if self.chain.unresolved:
            self.chain.refresh()
        if self.state.get('phase') not in ('observing', 'running', 'disconnected') or not self.state.get('query_id'):
            return
        epoch = self.epoch
        self.loading = True
        def received(status, value, ok):
            if self.closed or epoch != self.epoch:
                return
            self.loading = False
            if not ok or status != 200 or not isinstance(value, dict):
                self._set('disconnected', _copy('p2.native.assistant.prompt_flow.current_status_unavailable', 'Current status unavailable'), _copy('p2.native.assistant.prompt_flow.checking_the_connection_again_the_search_may_still', 'Checking the connection again. The search may still be running on the server.'))
                return
            search = value.get('search') or {}
            if search.get('query_id') != self.state['query_id'] or value.get('search_generation') != self.state.get('generation'):
                self.timer.stop()
                self._set('ended', _copy('p2.native.assistant.prompt_flow.the_current_search_changed', 'The current search changed'), _copy('p2.native.assistant.prompt_flow.another_search_or_stop_request_was_applied_progress', 'Another search or stop request was applied. Progress tracking for this request has ended.'))
            elif search.get('status') == 'running':
                self._set('running', _copy('p2.controls.prompt_flow.c243', 'Searching'), search.get('message') or _copy('p2.native.assistant.prompt_flow.a_search_is_running_on_the_server_view', 'A search is running on the server. View the video in live monitoring.'))
            else:
                self.timer.stop()
                self._set('ended', _copy('p2.native.assistant.prompt_flow.search_status', 'Search status: ') + str(search.get('status') or _copy('compatibility.detail.noInformation', 'No information')), search.get('message') or '')
        self.chain._request('GET', '/api/state', None, received)

    @Slot()
    def cancel(self):
        if self.closed:
            return
        self.epoch += 1
        if self.discovery: self.discovery.cancel()
        self.active = self.loading = self.waiting = False
        self.timer.stop()
        self.plan = None
        self._set('cancelled', _copy('p2.native.assistant.prompt_flow.next_steps_cancelled', 'Next steps cancelled'), _copy('p2.native.assistant.prompt_flow.work_already_sent_to_the_server_may_continue', 'Work already sent to the server may continue. Select Stop search to stop the running search.'))
        self._release()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.epoch += 1
        if self.discovery: self.discovery.cancel()
        self.timer.stop()
        self.active = False
        self.chain.stateChanged.disconnect(self._changed)
        self._release()
