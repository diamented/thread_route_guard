#!/usr/bin/env python3
"""Root-only N-hop kernel + SIGKILL qualification in disposable netns. NEVER host namespace."""
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

NS='trg-stage4-multi'
DEV='trgmulti0'
P='fd71:2026:1202:3::/64'
H=tuple((f'fe80::{x}',DEV) for x in ('a','b','c'))
SOURCE=Path(__file__).resolve().parents[2]/'thread_route_guard/rootfs/usr/bin/thread_route_guard.py'

def cmd(*args,check=True):
    p=subprocess.run(args,text=True,capture_output=True)
    if check and p.returncode:
        raise RuntimeError(f"{' '.join(args)}: {p.stderr.strip()}")
    return p

def module():
    spec=importlib.util.spec_from_file_location('rg_stage4',SOURCE)
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def observed():
    rows=json.loads(cmd('ip','-j','-6','route','show','table','main').stdout)
    rows=[r for r in rows if r.get('dst')==P and str(r.get('protocol'))=='197']
    if not rows:return None
    if len(rows)!=1:raise RuntimeError(f'Ambiguous routes: {rows}')
    r=rows[0]
    nh=r.get('nexthops') or [r]
    return {'metric':r.get('metric',0),'hops':tuple(sorted((h['gateway'],h['dev']) for h in nh))}

def worker(action,journal):
    if os.readlink('/proc/self/ns/net')==os.readlink('/proc/1/ns/net'):
        raise RuntimeError('REFUSING HOST NETWORK NAMESPACE')
    m=module()
    g=m.Guard(dict(m.DEFAULTS,prefixes=[P],dry_run=False),journal_path=journal)
    two={'metric':104,'hops':H[1:]}
    one={'metric':104,'hops':H[2:]}
    try:
        if action=='setup':g.add(P,two,'setup')
        elif action=='replace':g.replace(P,two,one)
        elif action=='restore':g.replace(P,one,two)
        elif action=='delete':g.delete(P,two,'cleanup')
        elif action=='recover':g.recover()
        elif action.startswith('kill-'):
            when=action.split('-')[1]
            real=m.ip
            def injected(*args):
                if args[:3]==('-6','route','replace'):
                    if when=='before':os.kill(os.getpid(),signal.SIGKILL)
                    value=real(*args)
                    os.kill(os.getpid(),signal.SIGKILL)
                    return value
                return real(*args)
            m.ip=injected
            g.replace(P,two,one)
            raise RuntimeError('SIGKILL injection did not occur')
        else:raise RuntimeError('Unknown action')
    finally:g.pool.shutdown(wait=False)

def parent():
    if os.geteuid()!=0:raise RuntimeError('Run with sudo on disposable Linux lab VM')
    if not SOURCE.is_file():raise RuntimeError('Missing source file')
    if NS in [s.split()[0] for s in cmd('ip','netns','list').stdout.splitlines()]:
        raise RuntimeError('REFUSING preexisting namespace')
    made=False
    try:
        cmd('ip','netns','add',NS);made=True
        cmd('ip','-n',NS,'link','set','lo','up')
        cmd('ip','-n',NS,'link','add',DEV,'type','dummy')
        cmd('ip','-n',NS,'link','set',DEV,'up')
        cmd('ip','-n',NS,'-6','addr','add','fe80::1/64','dev',DEV)
        with tempfile.TemporaryDirectory(prefix='trg-multi-') as tmp:
            script=str(Path(__file__).resolve())
            def run(action,journal,check=True):
                return cmd('ip','netns','exec',NS,sys.executable,script,'--worker',action,journal,check=check)
            def route():
                result=cmd('ip','netns','exec',NS,sys.executable,script,'--observed')
                return json.loads(result.stdout)
            two={'metric':104,'hops':[list(h) for h in H[1:]]}
            one={'metric':104,'hops':[list(h) for h in H[2:]]}
            journal=str(Path(tmp)/'normal.json')
            run('setup',journal);assert route()==two,route()
            run('replace',journal);assert route()==one,route()
            run('restore',journal);assert route()==two,route()
            run('delete',journal);assert route() is None
            print('PASS real kernel multipath add/replace/restore/delete',flush=True)
            for when in ('before','after'):
                journal=str(Path(tmp)/f'{when}.json')
                run('setup',journal);assert route()==two
                result=run('kill-'+when,journal,check=False)
                if result.returncode!=-signal.SIGKILL:
                    raise RuntimeError(f'Expected SIGKILL for {when}: {result.returncode} {result.stderr}')
                assert route()==(two if when=='before' else one),route()
                run('recover',journal)
                assert route()==(two if when=='before' else one),route()
                print(f'PASS multipath replace SIGKILL {when}, journal recovery',flush=True)
                if when=='before':run('delete',journal)
                else:run('restore',journal);run('delete',journal)
                assert route() is None
            print('RESULT 3/3 PASS',flush=True)
    finally:
        if made:
            result=cmd('ip','netns','del',NS,check=False)
            if result.returncode:print('WARNING namespace cleanup failed:',result.stderr,flush=True)
            else:print('PASS namespace removed',flush=True)

if __name__=='__main__':
    try:
        if len(sys.argv)==2 and sys.argv[1]=='--observed':
            if os.readlink('/proc/self/ns/net')==os.readlink('/proc/1/ns/net'):raise RuntimeError('REFUSING HOST NAMESPACE')
            print(json.dumps(observed()))
        elif len(sys.argv)==4 and sys.argv[1]=='--worker':worker(sys.argv[2],sys.argv[3])
        elif len(sys.argv)==1:parent()
        else:raise RuntimeError('Invalid arguments')
    except Exception as exc:
        print(f'FAIL {type(exc).__name__}: {exc}',file=sys.stderr,flush=True)
        sys.exit(1)
