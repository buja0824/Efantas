"""Decision boundaries: host != target, stale observations, defaults and estimates."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'
def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + '.py'))
    result = importlib.util.module_from_spec(spec); spec.loader.exec_module(result); return result

c, p, chain = [module(n) for n in ('compatibility', 'prompt_plan', 'chain_control')]


class CompatibilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.runtime = {'runtime': {'host': 'jetson', 'kind': 'jetson', 'status': 'online', 'os': 'Linux',
                        'tensorrt': '10.3', 'supports': dict(search=True, deploy=True, offline=True, collect=True)}}
        self.host = {'gpu_status': 'unavailable', 'gpus': []}

    def test_cpu_desktop_can_control_gpu_edge(self):
        r = c.target_check(self.runtime, {'device':{'gpu_pct':0}}, self.host)
        self.assertEqual(r['state'], 'available'); self.assertTrue(r['permissions']['start_search'])

    def test_cpu_local_inference_blocked(self):
        r = c.target_check(self.runtime, {'device':{'gpu_pct':0}}, self.host, same_pc=True)
        self.assertEqual(r['state'], 'unsupported'); self.assertFalse(r['permissions']['deploy'])

    def test_no_server_is_unknown_not_unsupported(self):
        self.assertEqual(c.target_check({}, {}, self.host)['state'], 'unknown')

    def test_offline_target_blocked_despite_host_gpu(self):
        self.runtime['runtime']['status'] = 'offline'
        self.assertFalse(c.target_check(self.runtime, {'device':{'gpu_pct':0}}, {'gpus': [{'name':'GPU','driver':'580'}]})['permissions']['start_search'])

    def test_trt_import_alone_is_not_gpu_evidence(self):
        self.assertFalse(c.target_check(self.runtime, {}, self.host)['permissions']['start_search'])

    def test_host_gpu_does_not_substitute_for_missing_target_gpu_observation(self):
        host={'gpu_status':'available','gpus':[{'name':'GPU','driver':'595.84'}]}
        self.assertFalse(c.target_check(self.runtime, {}, host, same_pc=True)['permissions']['start_search'])

    def test_missing_trt_not_guessed_from_gpu(self):
        del self.runtime['runtime']['tensorrt']
        self.assertFalse(c.target_check(self.runtime, {'device':{'gpu_pct':0}}, self.host)['permissions']['start_search'])

    def test_probe_error_not_available(self):
        self.runtime['runtime']['probe'] = {'error': 'timeout'}
        self.assertFalse(c.target_check(self.runtime, {'device':{'gpu_pct':0}}, self.host)['permissions']['start_search'])

    def test_driver_rule_applies_to_pinned_local_runtime_only(self):
        self.runtime['runtime']['tensorrt']='10.12.0.36'
        host={'gpu_status':'available','gpus':[{'name':'GPU','driver':'525.60'}]}
        self.assertEqual(c.target_check(self.runtime, {'device':{'gpu_pct':0}}, host, same_pc=True)['state'],'unsupported')
        self.assertEqual(c.target_check(self.runtime, {'device':{'gpu_pct':0}}, host, same_pc=False)['state'],'available')

    def test_expired_hardware_probe_not_green(self):
        self.runtime['observed_at']='2026-09-22 20:30:00'
        self.runtime['runtime']['probe']={'at':'2026-09-22 20:00:00'}
        self.assertEqual(c.target_check(self.runtime, {'device':{'gpu_pct':0}}, self.host)['state'],'unknown')

    def test_reconnect_discards_inflight_old_preflight(self):
        with tempfile.TemporaryDirectory() as directory:
            requests=[]
            api=SimpleNamespace(identity='fixture',origin='http://localhost:9',running=True,transport_available=True,
                                connectionChanged=Mock(),_get=lambda path,callback:requests.append((path,callback)))
            client=c.CompatibilityClient(api,directory)
            client.refresh();old=requests[-1][1]
            client._connection('{"status":"offline"}')
            old(True,json.dumps(self.runtime).encode(),200)
            self.assertFalse(client.busy);self.assertFalse(client.last_received)
            client._connection('{"status":"ready"}')
            self.assertTrue(client.busy);self.assertEqual(len(requests),2)
            client.close()

    def test_explicit_backend_restriction(self):
        self.runtime['runtime']['supports']['deploy'] = False
        self.assertFalse(c.target_check(self.runtime, {'device':{'gpu_pct':0}}, self.host)['permissions']['deploy'])

    def test_sample_not_real_hardware_evidence(self):
        self.runtime['runtime'].update(kind='sample', status='sample')
        r = c.target_check(self.runtime, {'device':{'gpu_pct':0}}, self.host)
        self.assertEqual(r['state'], 'sample'); self.assertTrue(r['permissions']['start_search'])

    def test_default_preserves_custom_device_models(self):
        device = {'chain': {'layers': {'detector': {'card_id':'custom-cv'}, 'edge_llm': {'hf_id':'private/report'}}}}
        r = p.resolve_models(device)
        self.assertEqual(r['detector'], 'custom-cv'); self.assertEqual(r['edge_llm'], 'hf:private/report')

    def test_pc_and_jetson_defaults_differ_only_when_empty(self):
        self.assertNotEqual(p.resolve_models({})['edge_llm'], p.resolve_models({'chain':{'device':'pc-local'}})['edge_llm'])

    def test_explicit_choice_wins_without_changing_manifest(self):
        device = {'chain':{'layers':{'detector':{'card_id':'old'}}}}; before=copy.deepcopy(device)
        self.assertEqual(p.resolve_models(device, {'detector':'new'})['detector'],'new'); self.assertEqual(device,before)

    def test_memory_is_range_and_unknown_not_zero(self):
        r = c.capacity({'chain':{'layers':{'detector':{'engine':'a'}}}}, {}, {}, fresh=True)
        self.assertEqual(r['unknown'],['detector']); self.assertEqual(r['risk'],'unknown')

    def test_shared_engine_in_two_contexts_counted_twice_disabled_ignored(self):
        d = {'chain':{'layers':{'a':{'engine':'x'},'b':{'engine':'x'},'c':{'engine':'x','enabled':False}}},
             'remote':{'engines':[{'name':'x','mb':100}]}, 'device':{'ram_total_mb':8000,'ram_used_mb':6000}}
        r=c.capacity(d,{}, {},fresh=True)
        self.assertEqual(len(r['layers']),2); self.assertEqual(r['high_mb'],2848); self.assertEqual(r['risk'],'high')

    def test_stale_metrics_and_forecast_percent_not_reported(self):
        d={'device':{'ram_total_mb':8000,'ram_used_mb':3000,'cpu_pct':20,'gpu_pct':40}}
        r=c.capacity(d,{}, {},fresh=False)
        self.assertIsNone(r['free_mb']); self.assertIsNone(r['gpu_pct'])

    def test_benchmark_only_for_target_device(self):
        d={'chain':{'device':'jetson','layers':{'detector':{'card_id':'x','engine':'x'}}}}
        r=c.capacity(d,{'x':{'verified':{'pc':{'latency_ms':1}}}}, {})
        self.assertIsNone(r['layers'][0]['latency_ms'])

    def test_gguf_uses_declared_size_when_remote_symlink_size_zero(self):
        d={'chain':{'layers':{'edge_llm':{'type':'llm','card_id':'x','engine':'x.gguf'}}},'remote':{'engines':[{'name':'x.gguf','mb':0}]}}
        r=c.capacity(d,{'x':{'io_contract':{'file':'x.gguf','files':[{'name':'x.gguf','size_mb':1000}]}}},{})
        self.assertEqual(r['layers'][0]['low_mb'],1550); self.assertFalse(r['unknown'])

    def test_native_guard_blocks_before_any_post_and_stop_is_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            client=chain.ChainClient(SimpleNamespace(origin='http://localhost:9',running=True,refresh=Mock()),Path(directory)/'journal',allow_search=True,allow_stop=True)
            client.capability_guard=lambda action:'no GPU' if action=='start_search' else ''
            client._request=Mock()
            client.prepare(json.dumps({'action':'start_search'}))
            self.assertEqual(client.state['message'],'no GPU'); client._request.assert_not_called()
            client.close()

    def test_native_guard_rechecks_before_send(self):
        with tempfile.TemporaryDirectory() as directory:
            client=chain.ChainClient(SimpleNamespace(origin='http://localhost:9',running=True,refresh=Mock()),Path(directory)/'journal',allow_deploy=True)
            client.capability_guard=lambda action:'connection lost'; client._request=Mock()
            client._send({'action':'deploy'})
            client._request.assert_not_called(); self.assertFalse((Path(directory)/'journal').exists()); client.close()

    def test_gguf_deploy_does_not_require_cv_adapter(self):
        card={'card_id':'new','family':'gguf','tier':'production','adapter':None}
        d={'job':{'running':False},'layers_available':{'edge_llm':'llm'},'cards':[card],'chain':{'layers':{},'chain_names':[]}}
        source=chain.source(d); config={'requested':{'revision':chain.revision(source)}}
        deployment=module('model_deploy')
        plan=deployment.plan({'source':source,'layer':'edge_llm','card':'new','card_source':card},d,config,chain.source,chain.revision)
        self.assertEqual(plan['command']['layer'],'edge_llm')

    def test_gguf_file_receipt_reconciles(self):
        deployment=module('model_deploy'); command={'command_id':'x','layer':'edge_llm'}
        value={'command_id':'x','kind':'deploy','state':'done','saved':True,'ok':True,'saved_revision':'rev',
               'result':{'layer':'edge_llm','dry_run':False,'file':'x.gguf','engine':''}}
        self.assertEqual(deployment.interpret(200,value,True,command)['outcome'],'saved')


if __name__=='__main__': unittest.main()
