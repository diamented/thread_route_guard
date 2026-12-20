#!/usr/bin/env python3
"""Experimental Stage 2C. Disposable named netns only; real iproute2; no HAOS."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile

NS='trg-stage2c'
DEV='trgtest0'
P='fd71:2026:1202:1::/64'
Q='fd71:2026:1202:2::/64'
A=('fe80::a',DEV)
B=('fe80::b',DEV)
SOURCE=Path(__file__).resolve().parents[2] / 'thread_route_guard/rootfs/usr/bin/thread_route_guard.py'

def cmd(*args):
    r=subprocess.run(args,capture_output=True,text=True)
    if r.returncode: raise RuntimeError(f"{' '.join(args)}: {r.stderr.strip()}")
    return r.stdout

def module():
    spec=importlib.util.spec_from_file_location('trg',SOURCE)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def child():
    if os.readlink('/proc/self/ns/net') == os.readlink('/proc/1/ns/net'):
        raise RuntimeError('REFUSING host namespace')
    mod=module()
    cmd('ip','link','add',DEV,'type','dummy')
    cmd('ip','link','set',DEV,'up')
    cmd('ip','-6','addr','add','fe80::1/64','dev',DEV)
    temp=tempfile.TemporaryDirectory()
    g=mod.Guard(dict(mod.DEFAULTS,prefixes=[P],dry_run=False), journal_path=str(Path(temp.name)/"journal.json"))
    old={'metric':104,'hops':(A,)}
    new={'metric':104,'hops':(B,)}
    foreign={'metric':104,'hops':(B,)}
    ra={'metric':105,'hops':(A,B)}
    def observed(dst):
        return mod.read_routes([])[1].get(dst,[])
    try:
        g.add(P,old,'test')
        assert observed(P)==[old],observed(P)
        print('PASS actual add and kernel readback',flush=True)
        g.replace(P,old,new)
        assert observed(P)==[new],observed(P)
        print('PASS actual replace and kernel readback',flush=True)
        g.delete(P,new,'test')
        assert not observed(P),observed(P)
        print('PASS exact delete and kernel readback',flush=True)
        # A protocol-197 route on an unrelated prefix must never be touched.
        cmd('ip','-6','route','add',*mod.route_args(Q,foreign))
        assert Q not in mod.read_routes(g.filters)[1]
        print('PASS out-of-scope route excluded',flush=True)
        g.watched={}
        g.reconcile({}, {P:[old]}) # synthetic orphan; no mutation permitted
        assert observed(Q)==[foreign]
        print('PASS no-RA reconciliation preserves unrelated route',flush=True)
        # Refuse ambiguous ownership even with a matching RA.
        g.watched={P:ra}
        with_ambiguous={'metric':103,'hops':(A,)}
        g.reconcile({}, {P:[with_ambiguous]})
        assert not observed(P)
        print('PASS ambiguous route not created or deleted',flush=True)
        cmd('ip','-6','route','del',*mod.route_args(Q,foreign))
        assert not observed(Q)
        print('PASS fixture removed',flush=True)
        print('RESULT: 7/7 PASS',flush=True)
    finally:
        g.pool.shutdown(wait=False)
        temp.cleanup()

def parent():
    if os.geteuid()!=0:raise RuntimeError('Run with sudo')
    if not SOURCE.is_file():raise RuntimeError('Missing adjacent thread_route_guard.py')
    if any(s.split()[0]==NS for s in cmd('ip','netns','list').splitlines()):
        raise RuntimeError('REFUSING existing namespace '+NS)
    created=False
    try:
        cmd('ip','netns','add',NS)
        created=True
        cmd('ip','-n',NS,'link','set','lo','up')
        print(cmd('ip','netns','exec',NS,sys.executable,str(Path(__file__).resolve()),'--child'),end='',flush=True)
    finally:
        if created:
            r=subprocess.run(['ip','netns','del',NS],capture_output=True,text=True)
            if r.returncode: print('WARNING namespace removal failed:',r.stderr.strip(),flush=True)
            elif any(s.split()[0]==NS for s in cmd('ip','netns','list').splitlines()):
                print('WARNING namespace still listed',flush=True)
            else:print('PASS namespace removed',flush=True)

if __name__=='__main__':
    try:
        if sys.argv[1:]==['--child']:child()
        elif len(sys.argv)==1:parent()
        else:raise RuntimeError('Unexpected arguments')
    except Exception as e:
        print('FAIL',type(e).__name__,str(e),file=sys.stderr,flush=True)
        sys.exit(1)
