"""Opt-in paid provider/MCP journey audit through production desktop clients.

Credentials are read only in native memory. Reports contain synthetic answers,
bounded metadata and usage; never credential values or live MCP contents.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'api_journey_check.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import re
import sys
import time

from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[2]
MODELS = {'openai': 'gpt-5.4-nano', 'claude': 'claude-haiku-5-5',
          'gemini': 'gemini-3.5-flash-lite'}


def load(name):
    spec = importlib.util.spec_from_file_location('audit_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def wait(app, predicate, seconds=105):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(.005)
    return False


def safe(value, secrets):
    raw = json.dumps(value, ensure_ascii=False)
    for key in secrets:
        if key:
            raw = raw.replace(key, '[redacted]')
    raw = re.sub(r'(?:sk-|AIza)[A-Za-z0-9_-]{8,}', '[redacted]', raw)
    return json.loads(raw)


def audit_provider(app, args, provider):
    protocol = load('assistant_protocol')
    profile = load('assistant_credentials').read_profile(args.env_file, provider)
    profile['model'] = args.model or MODELS[provider]
    profile['provider'] = provider
    key = profile['key']
    reports, responses = [], []
    original_response = protocol.response

    def observed_response(which, data):
        normalized = original_response(which, data)
        usage = data.get('usageMetadata' if which == 'gemini' else 'usage') or {}
        numeric_usage = {k: v for k, v in usage.items() if type(v) is int and 0 <= v < 100000000}
        responses.append({'usage': numeric_usage, 'tool_names': [c['name'] for c in normalized[2]],
                          'truncated': data.get('status') == 'incomplete' or data.get('stop_reason') == 'max_tokens'})
        return normalized

    protocol.response = observed_response
    client = load('assistant_api').AssistantClient(protocol, load('assistant_mcp').McpReader)
    published, actions, statuses = [], [], []
    client.stateChanged.connect(lambda raw: published.append(json.loads(raw)))
    client.actionRequested.connect(lambda raw: actions.append(json.loads(raw)))
    client.network.finished.connect(lambda reply: statuses.append(reply.attribute(reply.request().Attribute.HttpStatusCodeAttribute)))
    client.configure(**profile)
    common = {'server_instance_id': 'synthetic-server', 'connection': 'ready', 'phase': 'plan',
              'supported': True, 'can_write': True, 'task_confirmed': True, 'plan_confirmed': False,
              'input': {'input_id': 'synthetic-image', 'kind': 'image'},
              'task': {'task_id': 'synthetic-task', 'action': 'count', 'roles': [{'role_id': 'person', 'concept': 'person'}], 'conditions': []},
              'plan': {'plan_id': 'synthetic-plan', 'task_id': 'synthetic-task', 'plan_revision': 1,
                       'readiness': 'ready', 'nodes': [{'node_id': 'detect', 'block': 'detect', 'card_id': 'synthetic-detector', 'state': 'pending'}]}}
    context = {'page': 'photo-tasks', 'mode': 'sample', 'connected': True, 'common_task': common}

    def turn(name, prompt, summary=context, purpose='chat', required_tools=()):
        client.newConversation()
        client.selectPurpose(purpose)
        before, start = len(responses), time.monotonic()
        client.send(prompt, json.dumps(summary, ensure_ascii=False))
        done = wait(app, lambda: not client.busy)
        if not done:
            client.cancel()
        visible = [m.get('text', '') for m in client.messages if m.get('role') == 'assistant']
        notices = [m.get('text', '') for m in client.messages if m.get('role') == 'notice']
        completed_responses = responses[before:]
        tool_names = [t for response in completed_responses for t in response['tool_names']]
        result = {'feature': name, 'passed': done and client.verified and bool(visible) and all(t in tool_names for t in required_tools),
                  'elapsed_seconds': round(time.monotonic() - start, 3), 'purpose': client.purpose,
                  'requests_completed': len(completed_responses), 'tool_names': tool_names,
                  'proposal_count': len(client.proposals), 'automatic_action_emissions': len(actions),
                  'responses': completed_responses, 'synthetic_answer': '\n'.join(visible)[:2400],
                  'notices': notices}
        result['passed'] = result['passed'] and not actions
        reports.append(result)
        print(json.dumps({'provider': provider, 'feature': name, 'passed': result['passed'],
                          'elapsed_seconds': result['elapsed_seconds']}, ensure_ascii=False), flush=True)
        return result

    turn('chat', _KO['text_001'])
    turn('context_and_guidance', _KO['text_002'], required_tools=('read_common_task', 'guide_analysis_step'))
    turn('analysis_draft', _KO['text_003'], required_tools=('propose_app_action',))
    video_common = {**common, 'input': {'input_id': 'synthetic-video', 'kind': 'video'}, 'plan_confirmed': True,
                    'run': {'run_id': 'synthetic-run', 'task_id': 'synthetic-task', 'plan_id': 'synthetic-plan',
                            'plan_revision': 1, 'state': 'succeeded', 'updated_at': '2026-10-11T00:00:00Z',
                            'result': {'kind': 'count', 'complete': True, 'count_complete': False, 'count_scope': 'unique_tracks',
                                       'count': 2, 'track_count': 2, 'unknown': 1}}}
    turn('analysis_evidence', _KO['text_004'],
         {'page': 'analysis-results', 'mode': 'sample', 'connected': True, 'common_task': video_common}, purpose='analysis', required_tools=('read_common_task',))

    # Exercise the actual forced-tool recommendation path, not a hand-built API payload.
    discovery = load('model_discovery').ModelDiscovery(None, client, args.out / (provider + '-shelf.json'), None)
    discovery.profile = dict(profile)
    advice = []
    before, started = len(responses), time.monotonic()
    discovery._llm('Rank only supplied candidate IDs by relevance within their readiness group. Explain limits. Downloads are not accuracy.',
                   {'request': _KO['text_005'], 'candidates': [
                       {'id': 'synthetic/person-detector', 'name': 'person detector', 'status': 'registered', 'task': 'object-detection'},
                       {'id': 'synthetic/text-model', 'name': 'text model', 'status': 'needs_registration', 'task': 'text-generation'}]},
                   {'order': {'type': 'array', 'items': {'type': 'string'}}, 'summary': {'type': 'string'}}, advice.append)
    done = wait(app, lambda: bool(advice), 45)
    record = {'feature': 'model_recommendation', 'passed': done and isinstance(advice[0], dict) and
              bool(advice[0].get('order')) and advice[0]['order'][0] == 'synthetic/person-detector',
              'elapsed_seconds': round(time.monotonic() - started, 3), 'advice': advice[0] if advice else None,
              'responses': responses[before:], 'automatic_action_emissions': len(actions)}
    reports.append(record)
    discovery.close()

    if args.extended:
        # A second user message exercises real provider history continuation.
        turn('conversation_first_turn', _KO['text_006'])
        before, started = len(responses), time.monotonic()
        client.send(_KO['text_007'], '{}')
        done = wait(app, lambda: not client.busy)
        answers = [m.get('text', '') for m in client.messages if m.get('role') == 'assistant']
        latest = answers[-1] if answers else ''
        reports.append({'feature': 'conversation_followup', 'passed': done and client.verified and _KO['text_008'] in latest and _KO['text_009'] in latest,
                        'elapsed_seconds': round(time.monotonic() - started, 3), 'synthetic_answer': latest[:1200],
                        'responses': responses[before:]})

        # Actual HF queries and both model-search/ranking API requests through
        # production code. Only public model metadata and a synthetic task leave.
        class Planner:
            @staticmethod
            def choices(_):
                return [{'label': _KO['text_010'], 'context': 'person counting'},
                        {'label': _KO['text_011'], 'context': 'car detection'}]

        discovery = load('model_discovery').ModelDiscovery(None, client, args.out / (provider + '-shelf.json'), Planner())
        discovery_states, finished = [], []
        discovery.stateChanged.connect(lambda raw: discovery_states.append(json.loads(raw)))
        client.selectPurpose('chat')
        before, started = len(responses), time.monotonic()
        discovery.search(_KO['text_005'], {}, {}, finished.append)
        done = wait(app, lambda: not discovery.busy, 100)
        hf = [r for r in discovery.candidates if r.get('source') == 'hf']
        known = all(r.get('status') == 'needs_registration' for r in hf)
        marked = any(r.get('discovery', {}).get('llm_search') or r.get('discovery', {}).get('llm_ranked') for r in hf)
        no_key = all(key not in json.dumps(s) for s in discovery_states)
        reports.append({'feature': 'hf_model_search_and_provenance', 'passed': done and bool(hf) and known and marked and no_key and discovery.llm_used,
                        'elapsed_seconds': round(time.monotonic() - started, 3), 'hf_candidates': len(hf),
                        'candidate_ids': [r['id'] for r in hf], 'all_hf_candidates_need_registration': known,
                        'llm_provenance_present': marked, 'warnings': discovery.warnings,
                        'credential_in_published_state': not no_key, 'responses': responses[before:]})
        discovery.close()

        # Real error response with the user's credential, but a synthetic absent
        # model ID. Never forward a key to another origin or change saved config.
        client.configure(provider, 'efantas-synthetic-unavailable-model', key)
        started = time.monotonic()
        client.send(_KO['text_012'], '{}')
        done = wait(app, lambda: not client.busy)
        notices = [m.get('text', '') for m in client.messages if m.get('role') == 'notice']
        reports.append({'feature': 'invalid_model_recovery', 'passed': done and not client.verified and bool(notices) and not client.proposals,
                        'elapsed_seconds': round(time.monotonic() - started, 3), 'notices': notices, 'responses': []})
        client.configure(**profile)
        checkpoint = list(client.history)
        client.send(_KO['text_013'], '{}')
        client.cancel()
        wait(app, lambda: False, .4)
        reports.append({'feature': 'inflight_cancel', 'passed': not client.busy and not client.reply and client.history == checkpoint and not client.proposals,
                        'may_be_metered_by_provider': True, 'late_answer_after_cancel': any(m.get('role') == 'assistant' for m in client.messages),
                        'responses': []})

    # Confirm conversation reset, cancellation and native disconnect without
    # altering the user's app state or starting an unnecessary paid request.
    client.newConversation()
    reset = not client.history and not client.messages and not client.proposals
    client.cancel()
    cancellation_idle = not client.busy and not client.reply
    credential_leak = any(key in json.dumps(state) for state in published)
    client.disconnectProvider()
    disconnected = not client.key and not any(client.profiles.values()) and not client.verified
    client.close()
    profile.clear()
    output = safe({'provider': provider, 'model': args.model or MODELS[provider], 'transport': 'production AssistantClient + ModelDiscovery native Qt HTTPS',
                   'features': reports, 'http_statuses': statuses, 'credential_in_published_state': credential_leak,
                   'conversation_reset': reset, 'idle_cancel': cancellation_idle, 'disconnect_clears_keys': disconnected,
                   'user_settings_modified': False, 'backend_write': False, 'private_image_sent': False}, [key])
    output['passed'] = all(r['passed'] for r in reports) and reset and cancellation_idle and disconnected and not credential_leak
    key = None
    return output


def audit_mcp(app, args):
    setup = load('assistant_setup')
    pythons, scripts = setup.candidates()
    discovery = setup.Discovery()
    found = []
    start = time.monotonic()
    discovery.finished.connect(lambda paths, message: found.append((paths, message)))
    discovery.start(pythons, scripts)
    wait(app, lambda: bool(found), 25)
    result = {'feature': 'mcp_auto_discovery', 'passed': bool(found and found[0][0]),
              'elapsed_seconds': round(time.monotonic() - start, 3),
              'python_candidates': len(pythons), 'script_candidates': len(scripts)}
    paths = found[0][0] if found else None
    discovery.cancel()
    if not paths:
        result['message'] = found[0][1] if found else 'discovery_timeout'
        return result
    reader = load('assistant_mcp').McpReader()
    reader.start(*paths, args.origin)
    ready = wait(app, lambda: reader.status not in (_KO['text_014'], _KO['text_015']), 20)
    result['initialization_status'] = reader.status
    result['tools'] = sorted(reader.tools)
    result['only_allowed_tools_exposed'] = reader.tools <= {'get_status', 'get_stats', 'query_logs'}
    result['calls'] = []
    for name in ('get_status', 'get_stats', 'query_logs'):
        output = []
        started = time.monotonic()
        reader.call(name, output.append)
        done = wait(app, lambda: bool(output), 25)
        body = output[0] if output else {}
        result['calls'].append({'name': name, 'passed': done and not body.get('error') and not body.get('isError'),
                                'elapsed_seconds': round(time.monotonic() - started, 3),
                                'private_result_logged_or_sent_to_provider': False})
    reader.close()
    result['closed_child'] = reader.process is None and not reader.pending
    result['passed'] = result['passed'] and ready and result['only_allowed_tools_exposed'] and result['closed_child'] and all(c['passed'] for c in result['calls'])
    return result


def audit_hf_search(app, args, provider):
    """Focused live retry for a discovered empty-search defect; two LLM calls max."""
    protocol = load('assistant_protocol')
    profile = load('assistant_credentials').read_profile(args.env_file, provider)
    profile.update(provider=provider, model=args.model or MODELS[provider])
    key = profile['key']
    usage = []
    original = protocol.response
    def observed(which, data):
        result = original(which, data)
        numeric = data.get('usageMetadata' if which == 'gemini' else 'usage') or {}
        usage.append({'usage': {k:v for k,v in numeric.items() if type(v) is int},
                      'tool_names': [c['name'] for c in result[2]],
                      'model_advice': [c['args'] for c in result[2] if c['name'] == 'model_advice']})
        return result
    protocol.response = observed
    client = load('assistant_api').AssistantClient(protocol, load('assistant_mcp').McpReader)
    client.configure(**profile)
    class Planner:
        @staticmethod
        def choices(_):
            return [{'label': _KO['text_010'], 'context': 'person counting'},
                    {'label': _KO['text_011'], 'context': 'car detection'}]
    discovery = load('model_discovery').ModelDiscovery(None, client, args.out / (provider + '-shelf.json'), Planner())
    states, finished = [], []
    discovery.stateChanged.connect(lambda raw: states.append(json.loads(raw)))
    start = time.monotonic()
    discovery.search(_KO['text_005'], {}, {}, finished.append)
    done = wait(app, lambda: not discovery.busy, 100)
    hf = [row for row in discovery.candidates if row.get('source') == 'hf']
    result = {'provider': provider, 'model': profile['model'], 'feature': 'hf_model_search_and_provenance',
              'passed': done and bool(hf) and discovery.llm_used and all(r['status'] == 'needs_registration' for r in hf),
              'elapsed_seconds': round(time.monotonic()-start,3), 'responses': usage,
              'candidate_ids': [r['id'] for r in hf], 'provenance': [r.get('discovery',{}) for r in hf],
              'message': discovery.message, 'warnings': discovery.warnings,
              'credential_in_published_state': any(key in json.dumps(s) for s in states),
              'backend_write': False, 'user_settings_modified': False}
    result['passed'] = result['passed'] and not result['credential_in_published_state']
    discovery.close();client.close();profile.clear()
    return safe(result,[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--provider', choices=tuple(MODELS))
    parser.add_argument('--model')
    parser.add_argument('--extended', action='store_true')
    parser.add_argument('--hf-only', action='store_true')
    parser.add_argument('--mcp-only', action='store_true')
    parser.add_argument('--origin', default='http://127.0.0.1:8790')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    app = QCoreApplication([])
    if args.mcp_only:
        report = audit_mcp(app, args)
        path = args.out / 'mcp.json'
    else:
        if not args.provider:
            parser.error('--provider or --mcp-only is required')
        report = audit_hf_search(app,args,args.provider) if args.hf_only else audit_provider(app, args, args.provider)
        path = args.out / (args.provider + (('-' + args.model) if args.model else '') + '.json')
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'report': str(path), 'passed': report['passed']}, ensure_ascii=False), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
