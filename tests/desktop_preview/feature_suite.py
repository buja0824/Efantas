"""Run desktop regression suites in isolated subprocesses, with bounded runtime.

No real credentials or device commands: UI suites use their temporary fixtures.
The separate live_assistant_smoke.py is deliberately opt-in.
"""
import argparse
import ast
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--kind',choices=['unit','ui'],required=True)
    parser.add_argument('--only',nargs='*')
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    files=sorted([*HERE.glob('*_test.py'),HERE/'test_assistant.py']) if args.kind=='unit' else sorted(HERE.glob('*_ui_smoke.py'))+[HERE/'launch_entry_smoke.py',HERE/'ui_smoke.py']
    if args.only:files=[p for p in files if p.stem in args.only]
    if not files:raise SystemExit('No matching suites')
    results=[]
    environment=os.environ.copy()
    import_roots=[str(ROOT),str(HERE),str(ROOT/'deploy/desktop_preview')]
    if environment.get('PYTHONPATH'):import_roots.append(environment['PYTHONPATH'])
    environment['PYTHONPATH']=os.pathsep.join(import_roots)
    for path in files:
        command=[sys.executable,'-B',str(path)]
        flags=set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=='add_argument':
                flags.update(a.value for a in node.args if isinstance(a,ast.Constant) and isinstance(a.value,str))
        if '--out' in flags:command+=['--out',str(args.out/path.stem)]
        if '--backend-root' in flags:command+=['--backend-root',str(ROOT)]
        log=args.out/(path.stem+'.log')
        started=time.monotonic()
        with log.open('w') as output:
            process=subprocess.Popen(command,cwd=ROOT,env=environment,stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
            try:code=process.wait(timeout=180)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGTERM)
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait()
                code=124
        result={'suite':path.stem,'exit_code':code,'passed':code==0,'seconds':round(time.monotonic()-started,2),'log':str(log)}
        # UI suites emit a credential-free JSON summary on the final line.
        for line in reversed(log.read_text(errors='replace').splitlines()):
            if line.startswith('{'):
                try:
                    value=json.loads(line)
                    if 'passed' in value:result['summary']=value;result['passed']=result['passed'] and bool(value['passed']);break
                except ValueError:pass
        results.append(result)
        (args.out/'summary.json').write_text(json.dumps({'kind':args.kind,'passed':all(x['passed'] for x in results),'results':results},ensure_ascii=False,indent=2))
        print(json.dumps(result,ensure_ascii=False),flush=True)
    return 0 if all(x['passed'] for x in results) else 1

if __name__=='__main__':raise SystemExit(main())
