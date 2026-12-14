"""Compile a visual draft into existing, revision-checked slot operations.

Coordinates are UI preferences. Wires describe supported roles, not an arbitrary
DAG execution API. Unknown existing layers are retained and cannot be rewritten.
"""
import copy
import importlib.util
from pathlib import Path

from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_from
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_from(__name__ + "_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)



def load(name):
    spec = importlib.util.spec_from_file_location('graph_' + name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


deploy, planner = load('model_deploy'), load('prompt_plan')
SLOTS = deploy.SLOTS


def model(layer):
    return layer.get('card_id') or ('hf:' + layer['hf_id'] if layer.get('hf_id') else '')


def attach(plan, device, composition=None, capabilities=None, *, locale=None):
    if plan.get('question'): return plan
    original = copy.deepcopy(device['chain']['layers'])
    names = list(device['chain']['chain_names'])
    for n in original:
        if n not in names: names.append(n)
    available = device.get('layers_available') or {}
    supported = SLOTS
    if capabilities is not None:
        if capabilities.get('revision') != plan['revision'] or not isinstance(capabilities.get('slots'), dict):
            raise ValueError(_locale.text('native.p2.analysis.graph_plan.a5eca7a7af', fallback="The server's configuration capabilities differ from the current configuration. Prepare again.", locale=locale))
        supported = {k: {**v, 'families': [f for f in v['families'] if f in capabilities['slots'][k].get('families', [])]}
                     for k, v in SLOTS.items() if k in capabilities['slots'] and capabilities['slots'][k].get('manifest_key') == v['name']}
    slots = {v['name']: k for k, v in supported.items() if k in available}
    cards = {c['card_id']: c for c in device.get('cards', []) if isinstance(c, dict) and isinstance(c.get('card_id'), str)}
    palette = []
    for slot, spec in supported.items():
        if slot not in available: continue
        options = []
        for cid, c in cards.items():
            if c.get('family') not in spec['families'] or c.get('tier') != 'production' or c.get('compat_ok') is False: continue
            if slot != 'edge_llm' and not c.get('adapter'): continue
            if slot != 'edge_llm':
                adapter = ((device.get('adapters') or {}).get('supported') or {}).get(c.get('family')) or {}
                role = spec.get('requires_role', {}).get(c.get('family'))
                if role and role not in adapter.get('roles', [adapter.get('role')]): continue
            options.append(cid)
        palette.append({'slot': slot, 'name': spec['name'], 'label': deploy.slot_label(slot, locale=locale), 'cards': options})
    allowed = {r['name']: set(r['cards']) for r in palette}
    kind = lambda name, layer: layer.get('type') or ('detect' if name.startswith('detector') or name == 'person_detector' else 'attribute')
    base = next((n for n in names if original[n].get('base')), None) or next((n for n in names if kind(n, original[n]) == 'detect'), 'detector')
    matcher = next((n for n in names if kind(n, original[n]) == 'attribute'), 'attribute_matcher')
    required = {base, matcher, 'edge_llm'}
    if capabilities is not None:
        required = {v['manifest_key'] for v in capabilities['slots'].values() if v.get('required') or v.get('removable') is False}
        required.add(base)  # Changing the current base role needs a separate reviewed operation.
    desired = {n: {'name': n, 'card': model(layer), 'enabled': layer.get('enabled', True)} for n, layer in original.items()}
    for step in plan['steps']:
        if step['action'] == 'deploy':
            n = step['name']; desired[n] = {'name': n, 'card': step['card'], 'enabled': original.get(n, {}).get('enabled', True)}
            if n not in names: names.append(n)
        elif step['action'] == 'set_layer':
            desired[step['name']]['enabled'] = step['enabled']
    proposed = copy.deepcopy(desired)
    if composition is not None:
        if not isinstance(composition, list) or len(composition) > 64: raise ValueError(_locale.text('native.p2.analysis.graph_plan.82a92d1880', fallback='Review the layer composition.', locale=locale))
        desired = {}
        for row in composition:
            if (not isinstance(row, dict) or set(row) != {'name', 'card', 'enabled'} or not isinstance(row['name'], str)
                    or not isinstance(row['card'], str) or type(row['enabled']) is not bool or row['name'] in desired):
                raise ValueError(_locale.text('native.p2.analysis.graph_plan.83abf2dcc3', fallback='The layer name, model or enabled state is invalid.', locale=locale))
            n = row['name']
            if n == 'edge_llm' and row['enabled'] is False:
                raise ValueError(_locale.text('native.p2.analysis.graph_plan.e171c697d9', fallback="Stop the search to stop an sLLM. Removing its configuration may restore the server's default sLLM.", locale=locale))
            if n not in slots and row != proposed.get(n): raise ValueError(_locale.text('native.p2.analysis.graph_plan.81bd01f05b', fallback='This stage cannot be edited on the current server: ', locale=locale) + n)
            if row['card'] != model(original.get(n, {})) and row['card'] not in allowed.get(n, set()):
                raise ValueError(_locale.text('native.p2.analysis.graph_plan.72f6632397', fallback='This model cannot be deployed to this role: ', locale=locale) + n)
            desired[n] = copy.deepcopy(row)
            if n not in names: names.append(n)
        for n in proposed:
            if n not in desired and (n not in slots or n in required):
                raise ValueError(_locale.text('native.p2.analysis.graph_plan.d3bb5ad1c7', fallback='Required stages cannot be removed. Replace their models instead: ', locale=locale) + n)
        for n in required & desired.keys():
            if not desired[n]['enabled']: raise ValueError(_locale.text('native.p2.analysis.graph_plan.64a34f11d0', fallback='Required stages cannot be disabled: ', locale=locale) + n)
    targets = {k: v for k, v in plan['domain_source']['targets'].items() if k in plan['selection']['targets']}
    specs = {}
    for n, row in desired.items():
        old = original.get(n, {})
        c = cards.get(row['card']) or {}
        # A replacement cannot inherit the previous model's supported classes,
        # input shape, open-vocabulary flag or adapter identity.
        declaration = c if row['card'] != model(old) else old
        specs[n] = {**{k: old[k] for k in ('when', 'base', 'target_types') if k in old}, **declaration, 'type':
                    'llm' if n == 'edge_llm' else 'detect' if slots.get(n) in ('detector', 'detector2') else old.get('type', 'attribute')}
    adjusted = {s['name']: s for s in plan['steps'] if s['action'] == 'set_layer'}
    detectors = [n for n in desired if desired[n]['enabled'] and kind(n, specs[n]) == 'detect']
    if sum(specs[n].get('family') == 'owlvit' or specs[n].get('adapter') == 'owlvit' or specs[n].get('open_vocab') is True for n in desired if kind(n, specs[n]) == 'detect') > 1:
        raise ValueError(_locale.text('native.p2.analysis.graph_plan.53d1505420', fallback='The current runner supports only one open-vocabulary detector.', locale=locale))
    for t, definition in targets.items():
        applicable = [n for n in detectors if not (adjusted.get(n) or specs[n]).get('target_types') or t in (adjusted.get(n) or specs[n])['target_types']]
        if not any(planner.detector_covers({**specs[n], **(cards.get(desired[n]['card']) or {})}, {t: definition}) for n in applicable):
            # Current manifests may rely on server adapter metadata to identify family.
            adapters = ((device.get('adapters') or {}).get('layers') or {})
            if not any(planner.detector_covers({**specs[n], 'family': specs[n].get('family') or (adapters.get(n) or {}).get('family')}, {t: definition}) for n in applicable):
                raise ValueError(_locale.text('native.p2.analysis.graph_plan.3a3098bd1e', fallback='The selected detector cannot handle the requested target: ', locale=locale) + t)
    if any(v.get('groups') for v in targets.values()) and not any(
            r['enabled'] and kind(n, specs[n]) == 'attribute' and (specs[n].get('when') or 'always') == 'always' for n, r in desired.items()):
        raise ValueError(_locale.text('native.p2.analysis.graph_plan.5e59dfb070', fallback='An attribute evaluation model is required.', locale=locale))
    steps, models = [], []
    for n in names:
        old, row = original.get(n), desired.get(n)
        if row is None:
            if old: steps.append({'action': 'remove_layer', 'name': n, 'title': _locale.text('native.p2.analysis.graph_plan.c89c3d58a4', fallback='Remove custom sLLM configuration and restore the server default', locale=locale) if n == 'edge_llm' else n + _locale.text('native.p2.analysis.graph_plan.8271f1bd6f', fallback=' stage removal', locale=locale)})
            continue
        changed_card = not old or model(old) != row['card']
        if changed_card:
            if n not in slots or row['card'] not in allowed.get(n, set()): raise ValueError(_locale.text('native.p2.analysis.graph_plan.01701af0b2', fallback='This model replacement is not supported: ', locale=locale) + n)
            steps.append({'action': 'deploy', 'layer': slots[n], 'name': n, 'card': row['card'],
                          'card_source': copy.deepcopy(cards[row['card']]), 'title': deploy.slot_label(slots[n], locale=locale) + _locale.text('native.p2.analysis.graph_plan.1826864358', fallback=' model preparation and deployment', locale=locale)})
        desired_targets = (adjusted.get(n) or {}).get('target_types', (old or {}).get('target_types') or [])
        if n != 'edge_llm' and (n in adjusted or (old and row['enabled'] != old.get('enabled', True)) or (changed_card and not row['enabled'])):
            steps.append({'action': 'set_layer', 'name': n, 'enabled': row['enabled'], 'base': bool((old or {}).get('base')),
                          'target_types': desired_targets, 'title': n + _locale.text('native.p2.analysis.graph_plan.ce013f46e9', fallback=' enabled/target settings', locale=locale)})
        models.append({'role': deploy.slot_label(slots[n], locale=locale) if n in slots else n, 'card': row['card'],
                       'mode': 'deploy' if changed_card else 'configure' if n in adjusted or old.get('enabled', True) != row['enabled'] else 'keep',
                       'reason': _locale.text('native.p2.analysis.graph_plan.9fe0cf2a28', fallback='This is the block composition for your review. Disabled stages are excluded from execution.', locale=locale) if not row['enabled'] else _locale.text('native.p2.analysis.graph_plan.e0f7793b24', fallback='Registered roles and models were checked against the current device configuration.', locale=locale)})
    # Remove optional slots first, so moving a single allowed OWL detector from
    # an auxiliary slot to the main slot never temporarily creates two.
    steps.sort(key=lambda s: s['action'] != 'remove_layer')
    steps.append({'action': 'start_search', 'title': _locale.text('native.p2.analysis.graph_plan.9cba2c3666', fallback='Start search with the approved request', locale=locale)})
    nodes = []
    for n in names:
        if n not in desired: continue
        row = desired[n]
        nodes.append({**row, 'slot': slots.get(n), 'label': deploy.slot_label(slots[n], locale=locale) if n in slots else n,
                      'kind': kind(n, specs[n]), 'editable': n in slots, 'required': n in required,
                      'toggleable': n != 'edge_llm',
                      'when': specs[n].get('when') or ('matched' if slots.get(n) in ('verifier', 'owl_verifier') else 'always'),
                      'parameters': {k: specs[n][k] for k in ('input_hw', 'image_size', 'conf_thresh', 'combine', 'target_types', 'preprocess', 'port', 'n_gpu_layers', 'ctx_size', 'n_parallel', 'n_threads') if k in specs[n]}})
    return {**plan, 'steps': steps, 'models': models, 'composition': [desired[n] for n in names if n in desired],
            'graph': {'current': [{'name': n, 'card': model(l), 'enabled': l.get('enabled', True)} for n, l in original.items()], 'nodes': nodes, 'palette': palette, 'revision': plan['revision'],
                      'rules': capabilities.get('rules', []) if capabilities else [],
                      'note': _locale.text('native.p2.analysis.graph_plan.75f425dc7c', fallback='Arrange blocks freely. Connections follow the roles supported by the current server; arbitrary execution order and branching are not yet supported.', locale=locale)}}


def validation_body(plan, capabilities):
    """Explicit removals prevent the server from retaining omitted optional slots."""
    rows = {r['name']: r for r in plan['composition']}
    current = {r['name'] for r in plan['graph']['current']}
    layers = {}
    for slot, spec in capabilities['slots'].items():
        name = spec['manifest_key']
        if name in rows:
            row = rows[name]
            layers[slot] = {'card': row['card'], 'enabled': row['enabled']}
        elif name in current:
            layers[slot] = {'remove': True}
    return {'layers': layers}
