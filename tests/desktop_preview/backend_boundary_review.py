"""Reproduce handoff boundary gaps using temporary data; never execute a job/device."""
import argparse
import ast
import asyncio
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

from sample_server import SampleServer


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--hold-ref',help='Compare do_review from an immutable commit, leaving other API code at the app baseline')
    args=parser.parse_args()
    baseline = subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    hold_source=(subprocess.check_output(['git','show',args.hold_ref+':deploy/pc_tools/train_job.py'],text=True) if args.hold_ref else None)
    out = Path(tempfile.mkdtemp(prefix='efantas-backend-boundary-review-'))
    fixture = SampleServer(out/'data')
    fixture.seed_configuration()
    ops = fixture.ops
    if hold_source:
        tree=ast.parse(hold_source)
        function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='do_review')
        exec(compile(ast.Module(body=[function],type_ignores=[]),args.hold_ref+':do_review','exec'),vars(ops.train_job))
    old = copy.deepcopy(fixture.config_manifest)
    new = copy.deepcopy(old)
    new['layers']['leaf_detector']['engine'] = 'concurrent.engine'
    with patch.object(ops.R, 'load_manifest', side_effect=[old, new]):
        config = asyncio.run(ops.api_device_config())
    candidate = next(r for r in config['revertible'] if r['layer']=='leaf_detector')
    mixed = (config['requested']['layers']['leaf_detector']['engine'] != candidate['current']['engine']
             and config['requested']['revision'] == candidate['expected_revision'] == ops._config_rev(new))

    plan = out/'plan.json'
    plan.write_text('{}')
    plan_sha = hashlib.sha256(plan.read_bytes()).hexdigest()[:16]
    job = {'job_id':'isolated-hold', 'state':'review_pending', 'history':[],
           'spec':{'targets':{'labels':1,'pairs':1}, 'split_plan':str(plan)},
           'artifacts':{'session_id':'isolated', 'truth_hash':'old', 'split_plan_sha':plan_sha}}
    job['artifacts']['hold'] = ops.train_job.hold_from(
        {'reason_codes':['baseline_fp_short'], 'reasons':['Other evaluation data required']}, job)
    with patch.object(ops.train_job, 'review_progress', return_value={'confirmed':1, 'pairs_near_pedestrian':1}), \
         patch.object(ops.train_job, 'truth_hash', return_value='label-only-change'):
        updated = ops.train_job.do_review(job, SimpleNamespace(yes=False, no_edge=True))
    released = updated['state']=='generating' and bool(updated['artifacts'].get('hold_released'))
    report = {'api_baseline':baseline, 'hold_function_ref':args.hold_ref or baseline, 'findings':[
        {'id':'snapshot-mixed-engine', 'reproduced':mixed, 'requested_engine':config['requested']['layers']['leaf_detector']['engine'],
         'candidate_current_engine':candidate['current']['engine'], 'revision':config['requested']['revision']},
        {'id':'label-only-release', 'reproduced':released, 'state':updated['state'],
         'required_other_data':updated['artifacts'].get('hold_released',{}).get('was',{}).get('needs_other_data'),
         'changed':updated['artifacts'].get('hold_released',{}).get('changed')}],
        'blocked_external_calls':fixture.blocked, 'real_job_advanced':False, 'device_calls':False}
    (out/'review.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'output':str(out), **report},ensure_ascii=False))


if __name__=='__main__': main()
