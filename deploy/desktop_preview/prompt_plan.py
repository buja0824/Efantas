"""Plan a desktop run from advertised domains/cards, without importing a model backend."""
import copy
import re

from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_from
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_from(__name__ + "_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)



SLOTS = {'detector': 'Object detector CV', 'matcher': 'Attribute matcher CV', 'edge_llm': 'Edge reporting sLLM'}
NAMES = {'detector': 'detector', 'matcher': 'attribute_matcher', 'edge_llm': 'edge_llm'}
FALLBACK = {
    'detector': 'hf:google/owlv2-base-patch16-ensemble',
    'matcher': 'hf:flavour/CLIP-ViT-B-16-DataComp.XL-s13B-b90K',
    'edge_llm': 'hf:unsloth/gemma-4-E2B-it-GGUF',
}


def model_id(layer):
    return layer.get('card_id') or ('hf:' + layer['hf_id'] if layer.get('hf_id') else '')


def resolve_models(device, selections=None):
    """An explicit selection wins; default preserves the device's custom deployment."""
    layers = (device.get('chain') or {}).get('layers') or {}
    defaults = dict(FALLBACK)
    if (device.get('chain') or {}).get('device') == 'pc-local':
        defaults.update(detector='hf:PekingU/rtdetr_r18vd_coco_o365', edge_llm='hf:Qwen/Qwen2.5-1.5B-Instruct-GGUF')
    return {slot: (selections or {}).get(slot) or model_id(layers.get(NAMES[slot]) or {}) or defaults[slot] for slot in SLOTS}


def label(value, fallback, locale=None):
    """A scenario name in the app language: Korean keeps its old order (ko, then the id); English takes en, then ko."""
    names = value.get('display_name') or {}
    language = _locale.language(locale)
    if language == 'ko':
        return names.get('ko') or fallback
    return names.get(language) or names.get('en') or names.get('ko') or fallback


def choices(catalog, *, locale=None):
    result = []
    for domain in catalog.get('domains', []):
        targets = domain.get('targets') or {}
        for ident, target in targets.items():
            result.append({'domain': domain['domain'], 'version': domain['version'], 'targets': [ident],
                           'label': label(target, ident, locale), 'context': label(domain, domain['domain'], locale)})
        if len(targets) > 1:
            result.append({'domain': domain['domain'], 'version': domain['version'], 'targets': list(targets),
                           'label': ' · '.join(label(v, k, locale) for k, v in targets.items()) + _locale.text('native.p2.analysis.prompt_plan.ee6de8c3ec', fallback=' together', locale=locale),
                           'context': label(domain, domain['domain'], locale)})
    return result


def contains(request, term):
    if not isinstance(term, str) or not term.strip():
        return False
    term = term.strip().lower()
    # IDs and English words need boundaries: "car" must not match "card".
    return bool(re.search(r'(?<![a-z0-9_])' + re.escape(term) + r'(?![a-z0-9_])', request.lower())) if term.isascii() else term in request


def select(request, catalog, selected, *, locale=None):
    options = choices(catalog, locale=locale)
    if selected:
        found = next((o for o in options if all(o[k] == selected.get(k) for k in ('domain', 'version', 'targets'))), None)
        if not found:
            raise ValueError(_locale.text('native.p2.analysis.prompt_plan.9ec5b980ef', fallback='The selected target definition changed. Select it again.', locale=locale))
        return found, options
    matches = []
    for domain in catalog.get('domains', []):
        targets = []
        for ident, target in (domain.get('targets') or {}).items():
            words = [ident, *(target.get('display_name') or {}).values(), *target.get('detector_classes', []), *target.get('aliases', [])]
            if any(contains(request, word) for word in words):
                targets.append(ident)
        if targets:
            option = next((o for o in options if o['domain'] == domain['domain'] and o['targets'] == targets), None)
            if option:
                matches.append(option)
    # Unknown phrasing and competing domains produce one plain-language choice.
    return (matches[0] if len(matches) == 1 else None), options


def detector_covers(model, target_defs):
    if model.get('family') == 'owlvit' or model.get('open_vocab') is True:
        return all(t.get('prompts') for t in target_defs.values())
    advertised = model.get('targets') or {}
    classes = set(model.get('classes') or [])
    for ident, target in target_defs.items():
        expected = set(target.get('detector_classes') or [])
        declared = advertised.get(ident) if isinstance(advertised, dict) else None
        if not expected or not expected <= (set(declared or []) | classes):
            return False
    return True


def build(request, catalog, device, config, state, selected=None, source=None, model_selections=None, *, locale=None):
    if not isinstance(request, str) or not request.strip() or len(request) > 6000:
        raise ValueError(_locale.text('native.p2.analysis.prompt_plan.e6903c71c4', fallback='Describe the target in one sentence of up to 6,000 characters.', locale=locale))
    request = request.strip()
    selected, options = select(request, catalog, selected, locale=locale)
    if selected is None:
        if not options:
            raise ValueError(_locale.text('native.p2.analysis.prompt_plan.f00a34f68f', fallback='No task domains are registered. Register a domain definition first.', locale=locale))
        return {'question': _locale.text('native.p2.analysis.prompt_plan.3102303ca7', fallback='What would you like to find?', locale=locale), 'options': options, 'request': request}
    domain = next(d for d in catalog['domains'] if d['domain'] == selected['domain'])
    targets = {k: domain['targets'][k] for k in selected['targets']}
    source = (source.strip() if isinstance(source, str) else '') or state.get('source')
    if not source:
        return {'question': _locale.text('native.p2.analysis.prompt_plan.cf72ba8141', fallback='Which video would you like to search?', locale=locale), 'source_required': True, 'selection': selected, 'request': request}
    if len(source) > 4096:
        raise ValueError(_locale.text('native.p2.analysis.prompt_plan.ddcf135a42', fallback='Enter a video source of up to 4,096 characters.', locale=locale))
    if (device.get('job') or {}).get('running') is not False:
        raise ValueError(_locale.text('native.p2.analysis.prompt_plan.ea355d8c49', fallback='The server is processing another device job. Prepare again after it finishes.', locale=locale))
    chain = device.get('chain') or {}
    layers, names = chain.get('layers'), chain.get('chain_names')
    if not isinstance(layers, dict) or not isinstance(names, list):
        raise ValueError(_locale.text('native.p2.analysis.prompt_plan.74216452ef', fallback='The current execution configuration could not be retrieved.', locale=locale))
    revision = (config.get('requested') or {}).get('revision')
    if not revision or type(state.get('search_generation')) is not int:
        raise ValueError(_locale.text('native.p2.analysis.prompt_plan.b33b879310', fallback='Automatic progress requires configuration and search IDs from the server.', locale=locale))
    search = state.get('search') or {}
    if search.get('status') not in (None, 'running', 'stopped', 'error', 'ended'):
        raise ValueError(_locale.text('native.p2.analysis.prompt_plan.1a74b36bd4', fallback='An existing search is being prepared. Wait for it to finish before preparing again.', locale=locale))
    supported = (device.get('adapters') or {}).get('supported') or {}
    slots = device.get('layers_available') or {}
    cards = [c for c in device.get('cards', []) if c.get('tier') == 'production' and c.get('adapter') and c.get('compat_ok') is not False]
    steps, models = [], []
    resolved = resolve_models(device, model_selections)
    explicit = model_selections or {}
    detector_names = [n for n in names if layers[n].get('type') == 'detect' or n in ('detector', 'detector2', 'person_detector')]
    needs_matcher = any(t.get('groups') for t in targets.values())
    roles = [('detector', _locale.text('device_models.task_detection', fallback='Object detection', locale=locale), detector_names)]
    if needs_matcher:
        roles.append(('matcher', _locale.text('native.p2.analysis.prompt_plan.3dcfbc123c', fallback='Color and attribute evaluation', locale=locale), [n for n in names if layers[n].get('type') == 'attribute' and layers[n].get('when', 'always') == 'always']))
    for slot, title, existing_names in roles:
        def covers(model):
            return detector_covers(model, targets) if slot == 'detector' else model.get('family', model.get('adapter')) == 'clip'
        def existing_covers(name):
            model = layers[name]
            if explicit.get(slot) and model_id(model) != explicit[slot]:
                return False
            adapter = ((device.get('adapters') or {}).get('layers') or {}).get(name) or {}
            # Older deployed manifests omit family; the server resolves it via
            # its adapter registry. Use that advertised identity without changing
            # the original manifest used for revision checks.
            family = model.get('family') or model.get('adapter') or adapter.get('family')
            return covers({**model, 'family': family})
        current = next((n for n in existing_names if layers[n].get('engine') and existing_covers(n)
                        and layers[n].get('enabled', True) and (not layers[n].get('target_types') or set(targets) <= set(layers[n]['target_types']))
                        and not ((device.get('adapters') or {}).get('layers', {}).get(n) or {}).get('unsupported')), None)
        if current:
            models.append({'role': title, 'card': layers[current].get('card_id') or layers[current].get('hf_id') or current,
                           'mode': 'keep', 'reason': _locale.text('native.p2.analysis.prompt_plan.c3556e9d38', fallback="Reuse the current model's target and execution settings.", locale=locale)})
            continue
        adjustable = next((n for n in existing_names if layers[n].get('engine') and existing_covers(n)
                           and not ((device.get('adapters') or {}).get('layers', {}).get(n) or {}).get('unsupported')), None)
        if adjustable:
            old = layers[adjustable]
            types = old.get('target_types') or []
            steps.append({'action': 'set_layer', 'name': adjustable, 'enabled': True, 'base': bool(old.get('base')),
                          'target_types': sorted(set(types) | set(targets)) if types else [], 'title': title + _locale.text('native.p2.analysis.prompt_plan.1dba86f663', fallback=' target settings', locale=locale)})
            models.append({'role': title, 'card': old.get('card_id') or old.get('hf_id') or adjustable, 'mode': 'configure',
                           'reason': _locale.text('native.p2.analysis.prompt_plan.a3cb951d98', fallback='Reuse the current model and adjust its enabled state and target scope.', locale=locale)})
            continue
        candidates = []
        for card in cards:
            family = card.get('family')
            adapter = supported.get(family) or {}
            role = 'detect' if slot == 'detector' else 'attribute'
            if explicit.get(slot) and card.get('card_id') != explicit[slot]:
                continue
            if role not in adapter.get('roles', [adapter.get('role')]) or not covers(card):
                continue
            if slot == 'detector' and family not in ('rtdetr', 'owlvit'):
                continue
            candidates.append(card)
        if slot not in slots or not candidates:
            raise ValueError(title + _locale.text('native.p2.analysis.prompt_plan.efdf8b1762', fallback=' has no registered model available. Register a supported model in the model library.', locale=locale))
        candidates.sort(key=lambda c: (c['card_id'] != resolved[slot], c.get('compat_ok') is not True, c['card_id']))
        card = candidates[0]
        name = 'detector' if slot == 'detector' else 'attribute_matcher'
        old = layers.get(name) or {}
        if card.get('family') == 'owlvit' and any(n != name and (layers[n].get('family') == 'owlvit' or layers[n].get('open_vocab')) for n in detector_names):
            raise ValueError(_locale.text('native.p2.analysis.prompt_plan.3436c98849', fallback='Another open-vocabulary detection stage already exists. Review which detection stage to use in the execution chain.', locale=locale))
        same = old.get('card_id') == card['card_id']
        if same:
            raise ValueError(_locale.text('native.p2.analysis.prompt_plan.746d075364', fallback="The current model's executable or support information does not match. Check the execution-chain configuration.", locale=locale))
        if not same:
            steps.append({'action': 'deploy', 'layer': slot, 'name': name, 'card': card['card_id'], 'card_source': copy.deepcopy(card), 'title': title + _locale.text('native.p2.analysis.prompt_plan.54185f363b', fallback=' model deployment', locale=locale)})
        types = old.get('target_types') or []
        if old.get('enabled', True) is False or (types and not set(targets) <= set(types)):
            steps.append({'action': 'set_layer', 'name': name, 'enabled': True, 'base': bool(old.get('base')),
                          'target_types': sorted(set(types) | set(targets)) if types else [], 'title': title + _locale.text('native.p2.analysis.prompt_plan.1dba86f663', fallback=' target settings', locale=locale)})
        models.append({'role': title, 'card': card['card_id'], 'mode': 'configure' if same else 'deploy',
                       'reason': _locale.text('native.p2.analysis.prompt_plan.1de5523132', fallback='Selected from deployable registered models using target support and compatibility information, not an accuracy ranking.', locale=locale),
                       'limits': card.get('known_limits') or []})
    if model_selections is not None and 'edge_llm' in slots:
        old = layers.get('edge_llm') or {}
        wanted = resolved['edge_llm']
        if not old or (explicit.get('edge_llm') and model_id(old) != wanted):
            card = next((c for c in device.get('cards', []) if c.get('card_id') == wanted and c.get('family') == 'gguf'
                         and c.get('tier') == 'production' and c.get('compat_ok') is not False), None)
            if not card:
                raise ValueError(_locale.text('native.p2.analysis.prompt_plan.a8ae6b3f2c', fallback='The default or selected sLLM card could not be found. Register or select a GGUF model in the model library.', locale=locale))
            steps.append({'action': 'deploy', 'layer': 'edge_llm', 'name': 'edge_llm', 'card': wanted,
                          'card_source': copy.deepcopy(card), 'title': _locale.text('native.p2.analysis.prompt_plan.d218de04ee', fallback='Deploy edge-reporting sLLM', locale=locale)})
            models.append({'role': _locale.text('compatibility.slot.edge_llm', fallback='Edge reporting sLLM', locale=locale), 'card': wanted, 'mode': 'deploy', 'reason': _locale.text('native.p2.analysis.prompt_plan.f7f9bf2003', fallback='Apply the default or saved user selection.', locale=locale)})
        else:
            models.append({'role': _locale.text('compatibility.slot.edge_llm', fallback='Edge reporting sLLM', locale=locale), 'card': model_id(old), 'mode': 'keep', 'reason': _locale.text('native.p2.analysis.prompt_plan.0df5f5ad8e', fallback='Keep the current user configuration.', locale=locale)})
    steps.append({'action': 'start_search', 'title': _locale.text('native.p2.analysis.prompt_plan.baa5845178', fallback='Interpret request, send query and start search', locale=locale)})
    return {'request': request, 'selection': selected, 'source': source, 'models': models, 'steps': steps,
            'domain_source': copy.deepcopy(domain), 'revision': revision, 'generation': state['search_generation'],
            'options': {k: state.get(k) for k in ('max_persons', 'conf_a', 'min_person_h', 'max_fps', 'idle_fps')},
            'replace_running': search.get('status') == 'running'}
