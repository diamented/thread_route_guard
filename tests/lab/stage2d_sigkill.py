#!/usr/bin/env python3
"""Stage 2D journal crash tests. Disposable netns; never run against host routes."""
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

NS = 'trg-stage2d-kill'
DEV = 'trgkill0'
P = 'fd71:2026:1202:1::/64'
A = ('fe80::a', DEV)
B = ('fe80::b', DEV)
OLD = {'metric':104, 'hops':(A,)}
NEW = {'metric':104, 'hops':(B,)}
SOURCE = Path(__file__).resolve().parents[2] / 'thread_route_guard/rootfs/usr/bin/thread_route_guard.py'

def cmd(*args, check=True):
    result = subprocess.run(args, capture_output=True, text=True)
    if check and result.returncode:
        raise RuntimeError(f"{' '.join(args)}: {result.stderr.strip()}")
    return result

def module():
    spec = importlib.util.spec_from_file_location('trg', SOURCE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def worker(action, moment, journal_path):
    if os.readlink('/proc/self/ns/net') == os.readlink('/proc/1/ns/net'):
        raise RuntimeError('REFUSING HOST NETWORK NAMESPACE')
    m = module()
    opts = dict(m.DEFAULTS, prefixes=[P], dry_run=False)
    g = m.Guard(opts, journal_path=journal_path)
    try:
        if action == 'setup':
            g.add(P, OLD, 'setup')
            return
        if action == 'recover':
            g.recover()
            return
        if action == 'missing':
            g.recover()
            raise RuntimeError('EXPECTED refusal of missing committed kernel route')
        real_ip = m.ip
        def injected(*args):
            if args[:3] == ('-6', 'route', action):
                if moment == 'before':
                    os.kill(os.getpid(), signal.SIGKILL)
                result = real_ip(*args)
                os.kill(os.getpid(), signal.SIGKILL)
                return result
            return real_ip(*args)
        m.ip = injected
        if action == 'add':
            g.add(P, OLD, 'kill test')
        elif action == 'replace':
            g.replace(P, OLD, NEW)
        elif action == 'del':
            g.delete(P, OLD, 'kill test')
        else:
            raise RuntimeError('Unknown action')
        raise RuntimeError('Injection did not SIGKILL worker')
    finally:
        g.pool.shutdown(wait=False)

def parent():
    if os.geteuid() != 0:
        raise RuntimeError('Run with sudo')
    if not SOURCE.is_file():
        raise RuntimeError('Missing adjacent thread_route_guard.py')
    if NS in [line.split()[0] for line in cmd('ip','netns','list').stdout.splitlines()]:
        raise RuntimeError('REFUSING existing namespace ' + NS)
    made = False
    try:
        cmd('ip','netns','add',NS)
        made = True
        cmd('ip','-n',NS,'link','set','lo','up')
        cmd('ip','-n',NS,'link','add',DEV,'type','dummy')
        cmd('ip','-n',NS,'link','set',DEV,'up')
        cmd('ip','-n',NS,'-6','addr','add','fe80::1/64','dev',DEV)
        with tempfile.TemporaryDirectory(prefix='trg-stage2d-') as tmp:
            script = str(Path(__file__).resolve())
            def run(*args, check=True):
                return cmd('ip','netns','exec',NS,sys.executable,script,'--worker',*args,check=check)
            def route():
                return cmd('ip','-n',NS,'-j','-6','route','show','table','main','exact',P).stdout
            def assert_route(hop):
                import json
                rows=json.loads(route())
                if hop is None:
                    assert rows == [], rows
                else:
                    assert len(rows)==1 and rows[0].get('gateway')==hop[0] and str(rows[0].get('protocol'))=='197' and rows[0].get('metric')==104,rows
            for action in ('add','replace','del'):
                for moment in ('before','after'):
                    journal=str(Path(tmp)/(action+'-'+moment+'.json'))
                    assert_route(None)
                    if action != 'add':
                        run('setup','none',journal)
                        assert_route(A)
                    result=run(action,moment,journal,check=False)
                    if result.returncode != -signal.SIGKILL:
                        raise RuntimeError(f'Expected SIGKILL for {action}/{moment}; rc={result.returncode}; {result.stderr}')
                    expected = (None if action=='add' else A) if moment=='before' else (A if action=='add' else NEW['hops'][0] if action=='replace' else None)
                    assert_route(expected)
                    run('recover','none',journal)
                    assert_route(expected)
                    print(f'PASS SIGKILL {action} {moment}: recovered exact kernel state',flush=True)
                    if expected is not None:
                        cmd('ip','-n',NS,'-6','route','del',P,'proto','197','metric','104','via',expected[0],'dev',DEV)
                    assert_route(None)
            # Committed journal says route exists but kernel entry has disappeared.
            journal=str(Path(tmp)/'missing.json')
            run('setup','none',journal)
            assert_route(A)
            cmd('ip','-n',NS,'-6','route','del',P,'proto','197','metric','104','via',A[0],'dev',DEV)
            r=run('recover','none',journal,check=False)
            if r.returncode != 0:
                raise RuntimeError('Missing committed route recovery failed: '+r.stderr)
            assert_route(None)
            print('PASS committed journal with missing kernel route clears stale ownership',flush=True)
            print('RESULT: 7/7 PASS',flush=True)
    finally:
        if made:
            result=cmd('ip','netns','del',NS,check=False)
            if result.returncode:
                print('WARNING namespace cleanup failed: '+result.stderr.strip(),flush=True)
            else:
                print('PASS namespace removed',flush=True)

if __name__ == '__main__':
    try:
        if len(sys.argv)==5 and sys.argv[1]=='--worker':
            worker(*sys.argv[2:])
        elif len(sys.argv)==1:
            parent()
        else:
            raise RuntimeError('Unexpected arguments')
    except Exception as exc:
        print(f'FAIL {type(exc).__name__}: {exc}',file=sys.stderr,flush=True)
        sys.exit(1)
