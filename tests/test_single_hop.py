
import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "thread_route_guard"
    / "rootfs"
    / "usr"
    / "bin"
    / "thread_route_guard.py"
)

spec = importlib.util.spec_from_file_location(
    "thread_route_guard_candidate", SOURCE
)
guard_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard_module)

PREFIX = "fd98:3f8a:845e:1::/64"
B = ("fe80::9afe:54ff:fe6b:c588", "enp6s18")
M = ("fe80::9afe:54ff:fe6b:bf79", "enp6s18")

OPTIONS = dict(
    guard_module.DEFAULTS,
    prefixes=[PREFIX],
    dry_run=True,
)


class SingleHopTests(unittest.TestCase):

    def test_discovery_one_and_two(self):
        one = [{
            "dst": PREFIX,
            "protocol": "ra",
            "metric": 100,
            "gateway": M[0],
            "dev": M[1],
        }]

        two = [{
            "dst": PREFIX,
            "protocol": "ra",
            "metric": 105,
            "nexthops": [
                {"gateway": hop[0], "dev": hop[1]}
                for hop in (B, M)
            ],
        }]

        for rows, expected in ((one, 1), (two, 2)):
            with self.subTest(expected=expected):
                with patch.object(
                    guard_module,
                    "ip",
                    return_value=json.dumps(rows),
                ):
                    watched, _, _ = guard_module.read_routes([
                        guard_module.ipaddress.IPv6Network(PREFIX)
                    ])

                self.assertEqual(
                    len(watched[PREFIX]["hops"]),
                    expected,
                )

    def test_warning_error_and_recovery_transitions(self):
        guard = guard_module.Guard(OPTIONS)

        try:
            single = {
                PREFIX: {"metric": 100, "hops": (M,)}
            }
            multipath = {
                PREFIX: {
                    "metric": 105,
                    "hops": tuple(sorted((B, M))),
                }
            }

            with self.assertLogs(
                "thread_route_guard", level="INFO"
            ) as captured:
                guard.log_watched(single)
                guard.log_watched(single)
                guard.log_watched({})
                guard.log_watched({})
                guard.log_watched(multipath)

            messages = "\n".join(captured.output)

            self.assertEqual(
                messages.count("Only one RA next hop"), 1
            )
            self.assertEqual(
                messages.count("No RA route advertised"), 1
            )
            self.assertEqual(
                messages.count("RA route restored"), 1
            )
        finally:
            guard.pool.shutdown(wait=True)

    def test_transition_and_recovery(self):
        guard = guard_module.Guard(OPTIONS)

        try:
            multipath = {
                PREFIX: {
                    "metric": 105,
                    "hops": tuple(sorted((B, M))),
                }
            }
            single = {
                PREFIX: {"metric": 100, "hops": (M,)}
            }

            guard.hops = {
                B: guard_module.Hop(),
                M: guard_module.Hop(),
            }
            guard.hops[B].healthy = False
            guard.hops[M].healthy = True

            guard.log_watched(multipath)
            guard.reconcile(
                guard.desired(multipath, {PREFIX: {105}}),
                guard.simulated,
            )

            self.assertEqual(
                guard.simulated[PREFIX][0]["hops"], (M,)
            )

            guard.log_watched(single)
            guard.reconcile(
                guard.desired(single, {PREFIX: {100}}),
                guard.simulated,
            )

            self.assertNotIn(PREFIX, guard.simulated)
            self.assertIn(PREFIX, guard.watched)

            guard.hops[M].healthy = False
            self.assertEqual(
                guard.desired(single, {PREFIX: {100}}),
                {},
            )
            self.assertIn(PREFIX, guard.degraded)

            guard.hops[M].healthy = True
            guard.desired(single, {PREFIX: {100}})
            self.assertNotIn(PREFIX, guard.degraded)

        finally:
            guard.pool.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()