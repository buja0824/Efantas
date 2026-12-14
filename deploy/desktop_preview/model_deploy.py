"""Desktop adapter for the existing registered-card deployment API."""
import copy
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

_locale_spec = spec_from_file_location(__name__ + '_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

# This maps existing deployment routes to manifest slots, not model implementations.
# New server slots stay unavailable until their request/manifest contract is known.
SLOTS = {
    'edge_llm': {'name': 'edge_llm', 'families': ['gguf'], 'label': 'Edge reporting sLLM'},
    'detector': {'name': 'detector', 'families': ['rtdetr', 'owlvit'], 'label': 'Primary detection stage',
                 'requires_role': {'owlvit': 'detect'}},
    'detector2': {'name': 'detector2', 'families': ['rtdetr', 'owlvit'], 'label': 'Additional detection stage',
                  'requires_role': {'owlvit': 'detect'}},
    'matcher': {'name': 'attribute_matcher', 'families': ['clip'], 'label': 'Primary attribute matching stage'},
    'verifier': {'name': 'verifier', 'families': ['clip'], 'label': 'Conditional attribute verification stage'},
    'owl_verifier': {'name': 'owl_verifier', 'families': ['owlvit'], 'label': 'Conditional open-vocabulary verification stage'},
}

SLOT_LABEL_KEYS = {'edge_llm': 'compatibility.slot.edge_llm', 'detector': 'native.p2.analysis.model_deploy.2153dab431', 'detector2': 'native.p2.analysis.model_deploy.3f70327329', 'matcher': 'native.p2.analysis.model_deploy.c6106eedf4', 'verifier': 'native.p2.analysis.model_deploy.48650f29b8', 'owl_verifier': 'native.p2.analysis.model_deploy.4f80b64173'}

def slot_label(layer, *, locale=None):
    """Resolve a display label at use time; language never identifies a slot."""
    return _locale.text(SLOT_LABEL_KEYS[layer], fallback=SLOTS[layer]['label'], locale=locale)


def plan(data, device, config, source, revision):
    man = source(device)
    if data.get('source') != man or (config.get('requested') or {}).get('revision') != revision(man):
        raise ValueError(_locale.text('native.p2.analysis.model_deploy.6a386f61fd', fallback='The reviewed configuration changed. Fetch the current configuration again.'))
    if (device.get('job') or {}).get('running') is not False:
        raise ValueError(_locale.text('native.p2.analysis.model_deploy.c225681a39', fallback='Another device job is running, or its status could not be verified.'))
    layer, card_id = data.get('layer'), data.get('card')
    if not isinstance(layer, str) or layer not in SLOTS or layer not in (device.get('layers_available') or {}):
        raise ValueError(_locale.text('native.p2.analysis.model_deploy.88c0a46015', fallback='Choose a deployment stage supported by both the server and app.'))
    if not isinstance(card_id, str) or not card_id or len(card_id) > 512:
        raise ValueError(_locale.text('native.p2.analysis.model_deploy.ac18ded8e8', fallback='Select a registered model card.'))
    card = next((c for c in device.get('cards', []) if c.get('card_id') == card_id), None)
    if not card or card != data.get('card_source'):
        raise ValueError(_locale.text('native.p2.analysis.model_deploy.9835bc3b8b', fallback='The selected model card changed. Fetch its registration details again.'))
    slot = SLOTS[layer]
    if card.get('family') not in slot['families'] or (layer != 'edge_llm' and not card.get('adapter')):
        raise ValueError(_locale.text('native.p2.analysis.model_deploy.fac3a8bc22', fallback="This card's model family cannot be connected to the selected deployment stage."))
    required_role = slot.get('requires_role', {}).get(card.get('family'))
    if required_role:
        adapter = (device.get('adapters') or {}).get('supported', {}).get(card['family']) or {}
        roles = adapter.get('roles', [adapter.get('role')])
        if not isinstance(roles, list) or any(not isinstance(r, str) for r in roles) or required_role not in roles:
            raise ValueError(_locale.text('native.p2.analysis.model_deploy.4c90649896', fallback="The server's support for primary detection with this model family could not be verified. Refresh the server connection information."))
    if layer in ('detector', 'detector2') and card.get('family') == 'owlvit':
        for name, existing in man['layers'].items():
            if name != slot['name'] and (existing.get('type') == 'detect' or name in ('detector', 'detector2', 'person_detector')) and (existing.get('adapter') == 'owlvit' or existing.get('family') == 'owlvit' or existing.get('open_vocab') is True):
                raise ValueError(_locale.text('model_controls.deploy.c010', fallback='The current query supports only one OWLv2 detector. Replace the existing open-vocabulary detection stage.'))
    if card.get('tier') != 'production':
        raise ValueError(_locale.text('model_controls.deploy.c007', fallback="The card's import policy does not allow device deployment."))
    if card.get('compat_ok') is False:
        raise ValueError(_locale.text('native.p2.analysis.model_deploy.27bc7e89dc', fallback='The card records a failed compatibility check. Review the model information.'))
    current = man['layers'].get(slot['name'])
    same_model = bool(current and (current.get('card_id') == card_id or
                    (card.get('source') == 'hf' and 'hf:' + str(current.get('hf_id')) == card_id)))
    if same_model and not data.get('_setup_repair_verified'):
        raise ValueError(_locale.text('native.p2.analysis.model_deploy.8e5349a91d', fallback='The same model is already configured. This panel adds or replaces models.'))
    return {'action': 'deploy', 'source': man, 'card_source': copy.deepcopy(card),
            'command': {'name': slot['name'], 'layer': layer, 'card': card_id, 'expected_revision': revision(man)},
            'mode': 'repair' if data.get('_setup_repair_verified') and same_model else 'replace' if current else 'add', 'current': copy.deepcopy(current),
            'slot_label': slot_label(layer), 'device': device.get('edge') or device.get('chain', {}).get('device')}


def interpret(status, value, ok, command, lookup=False):
    unknown = {'outcome': 'unknown', 'unresolved': True,
               'message': _locale.text('native.command.deploy_unknown', fallback='The deployment result is unconfirmed. Checking the command record without resending. The runner may have stopped; check the applied configuration as well.')}
    if not isinstance(value, dict):
        return unknown
    matches = value.get('command_id') == command['command_id'] and value.get('kind') == 'deploy'
    state = value.get('state')
    if (value.get('command_id') == command['command_id'] and value.get('reason') == 'server_instance_mismatch'
            and state == 'rejected' and value.get('saved') is False and value.get('retryable') is False
            and ((lookup and ok and status == 200 and matches) or (not lookup and status == 409))):
        return {'outcome': 'rejected', 'unresolved': False, 'retryable': False, 'recheck': True,
                'reason': 'server_instance_mismatch',
                'message': _locale.text('native.command.deploy_server_changed', fallback='Deployment was rejected because the server changed. Check the connection and analysis setup before making a new request.')}
    if matches:
        if lookup and ok and status == 200 and state == 'cancelled' and value.get('saved') is False:
            partial = value.get('partial') or {}
            restored = partial.get('restored_previous')
            failed_restore = restored is not None and restored is not True
            return {'outcome': 'cancelled', 'unresolved': False, 'partial': partial,
                    'cancelled_at_stage': value.get('cancelled_at_stage'), 'restoration_failed': failed_restore,
                    'message': (_locale.text('native.command.deploy_restore_check', fallback='Deployment was cancelled, but restoration of the previous sLLM needs checking: ') + str(restored)) if failed_restore else
                               _locale.text('native.command.deploy_cancelled', fallback='Deployment cancellation was confirmed. Downloaded or built files may remain. The search will not restart automatically.')}
        if ok and status in (200, 202) and state == 'in_progress' and value.get('saved') is False:
            return {'outcome': 'in_progress', 'unresolved': True,
                    'message': _locale.text('native.command.deploy_progress', fallback='The server is preparing and deploying the model. Checking for completion. Start analysis separately after deployment.')}
        result = value.get('result')
        if (ok and status == 200 and state == 'done' and value.get('saved') is True and value.get('ok') is True
                and isinstance(result, dict) and result.get('layer') == command['layer'] and result.get('dry_run') is False
                and isinstance(result.get('file') if command['layer'] == 'edge_llm' else result.get('engine'), str)
                and (result.get('file') if command['layer'] == 'edge_llm' else result.get('engine'))
                and isinstance(value.get('saved_revision'), str) and value['saved_revision']):
            return {'outcome': 'saved', 'unresolved': False, 'saved_revision': value['saved_revision'],
                    'engine': result.get('file') if command['layer'] == 'edge_llm' else result['engine'], 'message': _locale.text('native.command.deploy_saved', fallback='The model was deployed and its configuration was saved. The search will not restart automatically. Check the saved configuration and start record in the applied configuration view.')}
        if state == 'rejected' and value.get('saved') is False and ((lookup and ok and status == 200) or status in (400, 409, 422, 503)):
            return {'outcome': 'rejected', 'unresolved': False, 'retryable': value.get('retryable'), 'recheck': value.get('recheck') is True,
                    'message': str(value.get('error') or _locale.text('native.command.deploy_rejected', fallback='Saving the configuration was rejected.'))[:500]
                    + '\n' + _locale.text('native.command.deploy_recheck', fallback='The runner may already have stopped or file preparation may have begun. Check the configuration and job status before making a new request.')}
        if state == 'failed' and value.get('saved') == 'unknown':
            return {**unknown, 'outcome': 'failed', 'message': _locale.text('native.command.deploy_failed', fallback='Deployment failed and the configuration save result is unknown. Check the runner status and command record.') + '\n' + str(value.get('error') or '')[:500]}
    if (not lookup and 'state' not in value and 'saved' not in value and ('command_id' not in value or matches)
            and status in (400, 401, 403, 409, 422, 501, 503) and value.get('error')):
        return {'outcome': 'rejected', 'unresolved': False, 'message': str(value['error'])[:600]}
    return unknown
