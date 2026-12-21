"""Regression tests for actual ndisc6 exit codes and existing hysteresis."""
import importlib.util
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('rg_probe', Path(__file__).resolve().parents[1] / 'thread_route_guard/rootfs/usr/bin/thread_route_guard.py')
rg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rg)
HOP = ('fe80::1234', 'test0')

class ProbeTests(unittest.TestCase):
    def probe_code(self, code):
        with patch.object(rg.subprocess, 'run', return_value=SimpleNamespace(returncode=code, stderr='test error')) as run:
            result = rg.probe(HOP)
            self.assertEqual(run.call_args.args[0][0], 'ndisc6')
            return result

    def test_zero_is_healthy(self):
        self.assertIs(self.probe_code(0)[0], True)

    def test_two_is_failed(self):
        self.assertIs(self.probe_code(2)[0], False)

    def test_one_is_indeterminate(self):
        self.assertIsNone(self.probe_code(1)[0])

    def test_unexpected_code_is_indeterminate(self):
        self.assertIsNone(self.probe_code(3)[0])

    def test_timeout_is_indeterminate(self):
        with patch.object(rg.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ndisc6', 10)):
            self.assertIsNone(rg.probe(HOP)[0])

    def test_os_error_is_indeterminate(self):
        with patch.object(rg.subprocess, 'run', side_effect=OSError('missing binary')):
            self.assertIsNone(rg.probe(HOP)[0])

    def test_repeated_two_triggers_dead_after_30(self):
        state = rg.Hop()
        self.assertTrue(state.update(True, 0, 30, 60))
        self.assertFalse(state.update(False, 5, 30, 60))
        self.assertFalse(state.update(False, 25, 30, 60))
        self.assertTrue(state.healthy)
        self.assertTrue(state.update(False, 35, 30, 60))
        self.assertFalse(state.healthy)

    def test_one_does_not_declare_dead(self):
        state = rg.Hop()
        state.update(True, 0, 30, 60)
        state.update(False, 5, 30, 60)
        state.update(None, 25, 30, 60)
        self.assertFalse(state.update(False, 35, 30, 60))
        self.assertTrue(state.healthy)
        self.assertTrue(state.update(False, 65, 30, 60))
        self.assertFalse(state.healthy)

    def test_recovery_after_60_seconds(self):
        state = rg.Hop()
        state.update(False, 0, 30, 60)
        state.update(False, 30, 30, 60)
        self.assertFalse(state.healthy)
        self.assertFalse(state.update(True, 35, 30, 60))
        self.assertFalse(state.update(True, 90, 30, 60))
        self.assertTrue(state.update(True, 95, 30, 60))
        self.assertTrue(state.healthy)

if __name__ == '__main__':
    unittest.main(verbosity=2)
