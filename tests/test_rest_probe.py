"""v0.1.5 opt-in REST health and backward compatibility tests."""
import importlib.util
import json
import socket
import unittest
from pathlib import Path
from unittest.mock import patch

src = Path(__file__).resolve().parents[1] / 'thread_route_guard/rootfs/usr/bin/thread_route_guard.py'
spec = importlib.util.spec_from_file_location('rg_rest', src)
rg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rg)
H = ('fe80::a', 'test0')
P = 'fd98:3f8a:845e:1::/64'

class FakeSocket:
    def __init__(self, payload=b'', error=None):
        self.payload, self.error = payload, error
        self.address = None
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def settimeout(self, seconds): self.timeout = seconds
    def connect(self, address):
        self.address = address
        if self.error: raise self.error
    def sendall(self, data): self.request = data
    def recv(self, count):
        chunk, self.payload = self.payload[:count], self.payload[count:]
        return chunk

def http(role, status=200):
    body = json.dumps(role).encode()
    return f'HTTP/1.1 {status} OK\r\nContent-Length: {len(body)}\r\n\r\n'.encode() + body

class RestTests(unittest.TestCase):
    def rest(self, payload=b'', error=None):
        sock = FakeSocket(payload, error)
        with patch.object(rg.socket, 'socket', return_value=sock), patch.object(rg.socket, 'if_nametoindex', return_value=17):
            result = rg.rest_probe(H)
        self.assertEqual(sock.address, ('fe80::a', 8081, 0, 17))
        if error is None:
            self.assertIn(b'GET /node/state HTTP/1.1', sock.request)
        return result[0]
    def test_attached_roles(self):
        for role in ('router', 'leader', 'child'):
            with self.subTest(role=role): self.assertIs(self.rest(http(role)), True)
    def test_unhealthy_roles(self):
        for role in ('detached', 'disabled', 'unknown'):
            with self.subTest(role=role): self.assertIs(self.rest(http(role)), False)
    def test_http_errors_and_malformed(self):
        for payload in (http('router', 503), http('router', 404), b'garbage',
                        b'HTTP/1.1 200 OK\r\n\r\n{bad',
                        b'HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n"router"'):
            with self.subTest(payload=payload): self.assertIs(self.rest(payload), False)
    def test_network_failures(self):
        for error in (socket.timeout('timeout'), ConnectionRefusedError('refused'), OSError('unreachable')):
            with self.subTest(error=error): self.assertIs(self.rest(error=error), False)
    def test_disabled_never_calls_rest(self):
        for ns in (True, False, None):
            with patch.object(rg, 'probe', return_value=(ns, 'ns')), patch.object(rg, 'rest_probe', side_effect=AssertionError('REST called')):
                self.assertIs(rg.combined_probe(H, False)[0], ns)
    def test_enabled_combines_signals(self):
        for ns, rest, expected in ((True, True, True), (True, False, False), (False, True, False), (None, True, None)):
            with patch.object(rg, 'probe', return_value=(ns, 'ns')), patch.object(rg, 'rest_probe', return_value=(rest, 'rest')) as api:
                self.assertIs(rg.combined_probe(H, True)[0], expected)
                self.assertEqual(api.called, ns is True)
    def test_dynamic_ra_hop_count(self):
        for count in (1, 2, 3, 4):
            nh = [{'gateway': f'fe80::{i+1}', 'dev': 'test0'} for i in range(count)]
            with patch.object(rg, 'ip', return_value=json.dumps([{'dst':P,'protocol':'ra','metric':105,'nexthops':nh}])):
                watched, own, taken = rg.read_routes([rg.ipaddress.IPv6Network(P)])
            self.assertEqual(len(watched.get(P, {}).get('hops', ())), count if count >= 2 else 0)
            self.assertEqual(own, {})
            self.assertEqual(taken[P], {105})
    def test_failure_recovery_and_indeterminate_hysteresis(self):
        h=rg.Hop()
        h.update(True, 0, 30, 60)
        h.update(False, 5, 30, 60)
        h.update(None, 25, 30, 60)
        h.update(False, 35, 30, 60)
        self.assertTrue(h.healthy)
        h.update(False, 65, 30, 60)
        self.assertFalse(h.healthy)
        h.update(True, 70, 30, 60)
        h.update(True, 125, 30, 60)
        self.assertFalse(h.healthy)
        h.update(True, 130, 30, 60)
        self.assertTrue(h.healthy)

if __name__ == '__main__': unittest.main()