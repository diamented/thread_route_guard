"""N-next-hop route selection and write-ahead replacement regression tests."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'thread_route_guard/rootfs/usr/bin/thread_route_guard.py'
spec = importlib.util.spec_from_file_location('rg_multi', SOURCE)
rg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rg)
P = 'fd71:2026:1202:1::/64'
H = tuple((f'fe80::{x}', 'test0') for x in ('a','b','c','d'))

class MultiHopTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / 'journal.json')
        self.g = rg.Guard(dict(rg.DEFAULTS, prefixes=[P], dry_run=False), journal_path=self.path)
        self.kernel = None
        self.ra = {'metric':105, 'hops':H[:3]}
        def read(_):
            return {P:self.ra}, ({P:[self.kernel]} if self.kernel else {}), {P:{105}}
        self.read_patch = patch.object(rg, 'read_routes', side_effect=read)
        self.read_patch.start()
        def ip(*args):
            action = args[2]
            if action == 'del':
                self.kernel = None
            elif action in ('add', 'replace'):
                parts = list(args[3:])
                metric = int(parts[parts.index('metric')+1])
                if 'nexthop' in parts:
                    hops = []
                    for i, token in enumerate(parts):
                        if token == 'nexthop':
                            hops.append((parts[i+2],parts[i+4]))
                else:
                    hops = [(parts[parts.index('via')+1], parts[parts.index('dev')+1])]
                self.kernel = {'metric':metric,'hops':tuple(sorted(hops))}
            else:
                raise AssertionError(args)
        self.ip_patch = patch.object(rg, 'ip', side_effect=ip)
        self.ip_patch.start()
        self.g.watched = {P:self.ra}
        for hop in H:
            s=rg.Hop(); s.healthy=True; self.g.hops[hop]=s
    def tearDown(self):
        self.ip_patch.stop(); self.read_patch.stop()
        self.g.pool.shutdown(wait=False)
        self.temp.cleanup()
    def drive(self, healthy):
        for h in self.ra['hops']:
            self.g.hops[h].healthy = h in healthy
        desired = self.g.desired({P:self.ra},{P:{105}})
        own = {P:[self.kernel]} if self.kernel else {}
        self.g.reconcile(desired, own)
        self.assertEqual(self.g.journal.owned(P),self.kernel)
        return self.kernel
    def test_three_hop_failure_and_recovery_sequence(self):
        self.assertIsNone(self.drive(H[:3]))
        self.assertEqual(self.drive(H[1:3])['hops'],H[1:3])
        self.assertEqual(self.drive(H[2:3])['hops'],H[2:3])
        self.assertEqual(self.drive(H[1:3])['hops'],H[1:3])
        self.assertIsNone(self.drive(H[:3]))
        self.assertEqual(self.g.journal.entries,{})
    def test_all_dead_removes_owned_override(self):
        self.drive(H[1:3])
        self.assertIsNone(self.drive(()))
    def test_four_hops_three_fail_then_recover(self):
        self.ra={'metric':105,'hops':H}
        self.assertEqual(self.drive(H[3:])['hops'],H[3:])
        self.assertEqual(self.drive(H[1:])['hops'],H[1:])
        self.assertIsNone(self.drive(H))
    def test_recover_pending_multipath_replace_before_and_after(self):
        old={'metric':104,'hops':H[1:3]}
        new={'metric':104,'hops':H[2:3]}
        for actual,expected in ((old,old),(new,new)):
            self.kernel=actual
            self.g.journal.set(P,'pending',old,new)
            self.g.recover()
            self.assertEqual(self.g.journal.owned(P),expected)
    def test_unknown_hop_preserves_existing_owned_override(self):
        self.drive(H[1:3])
        before = self.kernel
        self.g.hops[H[0]].healthy = None
        desired = self.g.desired({P:self.ra},{P:{105}})
        self.assertEqual(desired,{})
        self.g.reconcile(desired,{P:[self.kernel]})
        self.assertEqual(self.kernel,before)
        self.assertEqual(self.g.journal.owned(P),before)
        # Once all next hops have known health, normal cleanup resumes.
        self.assertIsNone(self.drive(H[:3]))

    def test_unknown_hop_does_not_create_new_override(self):
        self.g.hops[H[0]].healthy = None
        self.g.hops[H[1]].healthy = False
        desired = self.g.desired({P:self.ra},{P:{105}})
        self.g.reconcile(desired,{})
        self.assertIsNone(self.kernel)
        self.assertEqual(self.g.journal.entries,{})

    def test_unknown_hop_blocks_new_decision(self):
        self.g.hops[H[0]].healthy=None
        self.g.hops[H[1]].healthy=False
        self.assertEqual(self.g.desired({P:self.ra},{P:{105}}),{})

if __name__=='__main__': unittest.main()
