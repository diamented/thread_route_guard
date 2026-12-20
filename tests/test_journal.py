import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('rg', Path(__file__).resolve().parents[1] / 'thread_route_guard/rootfs/usr/bin/thread_route_guard.py')
rg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rg)
P='fd71:2026:1202:1::/64'
A=('fe80::a','test0')
B=('fe80::b','test0')
OLD={'metric':104,'hops':(A,)}
NEW={'metric':104,'hops':(B,)}

class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=str(Path(self.temp.name)/'journal.json')
        self.g=rg.Guard(dict(rg.DEFAULTS,prefixes=[P],dry_run=False), journal_path=self.path)
        self.routes={}
        def read(_):
            return {}, {k:[v] for k,v in self.routes.items()}, {}
        self.read_patch=patch.object(rg,'read_routes',side_effect=read)
        self.read_patch.start()
        def cmd(*args):
            action=args[2]
            if action in ('add','replace'):
                self.routes[P]=OLD if 'fe80::a' in args else NEW
            elif action=='del':
                self.routes.pop(P,None)
            else:
                raise AssertionError(args)
        self.ip_patch=patch.object(rg,'ip',side_effect=cmd)
        self.ip_patch.start()
    def tearDown(self):
        self.ip_patch.stop();self.read_patch.stop()
        self.g.pool.shutdown(wait=False)
        self.temp.cleanup()
    def restart(self):
        g=rg.Guard(dict(rg.DEFAULTS,prefixes=[P],dry_run=False),journal_path=self.path)
        try:g.recover()
        finally:g.pool.shutdown(wait=False)
        return rg.OwnershipJournal(self.path,g.filters)
    def test_add_replace_delete(self):
        self.g.add(P,OLD,'test')
        self.assertEqual(self.g.journal.owned(P),OLD)
        self.g.replace(P,OLD,NEW)
        self.assertEqual(self.g.journal.owned(P),NEW)
        self.g.delete(P,NEW,'test')
        self.assertEqual(self.g.journal.entries,{})
    def test_pending_add_before_kernel(self):
        self.g.journal.set(P,'pending',None,OLD)
        self.assertEqual(self.restart().entries,{})
    def test_pending_add_after_kernel(self):
        self.g.journal.set(P,'pending',None,OLD)
        self.routes[P]=OLD
        self.assertEqual(self.restart().owned(P),OLD)
    def test_pending_replace_before_kernel(self):
        self.g.journal.set(P,'installed',None,OLD)
        self.routes[P]=OLD
        self.g.journal.set(P,'pending',OLD,NEW)
        self.assertEqual(self.restart().owned(P),OLD)
    def test_pending_replace_after_kernel(self):
        self.g.journal.set(P,'pending',OLD,NEW)
        self.routes[P]=NEW
        self.assertEqual(self.restart().owned(P),NEW)
    def test_pending_delete_after_kernel(self):
        self.g.journal.set(P,'pending',OLD,None)
        self.assertEqual(self.restart().entries,{})
    def test_pending_delete_before_kernel(self):
        self.g.journal.set(P,'pending',OLD,None)
        self.routes[P]=OLD
        self.assertEqual(self.restart().owned(P),OLD)
    def test_committed_route_missing_after_reboot(self):
        self.g.journal.set(P,'installed',None,OLD)
        self.assertEqual(self.restart().entries,{})

    def test_pending_replace_missing_after_reboot(self):
        self.g.journal.set(P,'pending',OLD,NEW)
        self.assertEqual(self.restart().entries,{})

    def test_committed_conflict_still_fails_closed(self):
        self.g.journal.set(P,'installed',None,OLD)
        self.routes[P]=NEW
        with self.assertRaises(RuntimeError): self.g.recover()

    def test_corrupt_journal_fails_closed(self):
        Path(self.path).write_text('{bad')
        with self.assertRaises(json.JSONDecodeError):
            rg.OwnershipJournal(self.path,self.g.filters)
    def test_unowned_route_not_deleted(self):
        self.routes[P]=OLD
        with self.assertRaises(RuntimeError):self.g.delete(P,OLD,'test')
        self.assertEqual(self.routes[P],OLD)
    def test_missing_ra_preserves_owned_route(self):
        self.g.journal.set(P,'installed',None,OLD)
        self.routes[P]=OLD
        self.g.reconcile({}, {P:[OLD]})
        self.assertEqual(self.routes[P],OLD)
    def test_conflicting_kernel_fails_closed(self):
        self.g.journal.set(P,'pending',OLD,NEW)
        self.routes[P]={'metric':103,'hops':(A,)}
        with self.assertRaises(RuntimeError):self.g.recover()
    def test_journal_written_before_kernel(self):
        def crash(*args):
            self.assertEqual(self.g.journal.entries[P]['state'],'pending')
            raise RuntimeError('injected kernel failure')
        with patch.object(rg,'ip',side_effect=crash):
            with self.assertRaises(RuntimeError):self.g.add(P,OLD,'test')
        self.assertEqual(self.g.journal.entries[P]['state'],'pending')
        self.assertEqual(self.restart().entries,{})

if __name__=='__main__':unittest.main(verbosity=2)
