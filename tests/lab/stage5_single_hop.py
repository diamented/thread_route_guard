#!/usr/bin/env python3
"""Stage 5: single-hop RA transition and owned override cleanup.

Uses a disposable Linux network namespace and real iproute2.
No HAOS, OTBR, or production routing changes.
Health probe results are controlled test inputs.
"""

import importlib.util
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

NS = "trg-stage5"
DEV = "trgtest0"
P = "fd71:2026:1202:1::/64"
A = ("fe80::a", DEV)
B = ("fe80::b", DEV)

SOURCE = (
    Path(__file__).resolve().parents[2]
    / "thread_route_guard/rootfs/usr/bin/thread_route_guard.py"
)


def cmd(*args):
    result = subprocess.run(
        args, capture_output=True, text=True
    )
    if result.returncode:
        raise RuntimeError(
            "{}: {}".format(
                " ".join(args), result.stderr.strip()
            )
        )
    return result.stdout


def module():
    spec = importlib.util.spec_from_file_location(
        "trg_stage5", SOURCE
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ra_add(metric, hops):
    args = [
        "ip", "-6", "route", "add", P,
        "proto", "ra", "metric", str(metric),
    ]
    if len(hops) == 1:
        gateway, dev = hops[0]
        args += ["via", gateway, "dev", dev]
    else:
        for gateway, dev in hops:
            args += ["nexthop", "via", gateway, "dev", dev]
    cmd(*args)


def ra_delete(metric):
    cmd(
        "ip", "-6", "route", "del", P,
        "proto", "ra", "metric", str(metric)
    )


def child():
    if (
        os.readlink("/proc/self/ns/net")
        == os.readlink("/proc/1/ns/net")
    ):
        raise RuntimeError("REFUSING host network namespace")

    mod = module()

    cmd("ip", "link", "add", DEV, "type", "dummy")
    cmd("ip", "link", "set", DEV, "up")
    cmd("ip", "-6", "addr", "add", "fe80::1/64", "dev", DEV)

    temp = tempfile.TemporaryDirectory()
    journal_path = str(Path(temp.name) / "journal.json")

    options = dict(
        mod.DEFAULTS,
        prefixes=[P],
        dry_run=False,
        rest_probe_enabled=True,
    )

    guard = mod.Guard(options, journal_path=journal_path)

    multipath = tuple(sorted((A, B)))
    override = {"metric": 104, "hops": (B,)}

    def own_routes():
        return mod.read_routes(guard.filters)[1].get(P, [])

    def ra_route():
        return mod.read_routes(guard.filters)[0].get(P)

    try:
        # 1. Install a real multipath RA route.
        ra_add(105, multipath)

        assert ra_route() == {
            "metric": 105,
            "hops": multipath,
        }

        print("PASS multipath RA metric 105", flush=True)

        # 2. Install a real journal-owned override.
        guard.add(P, override, "stage5 setup")

        assert own_routes() == [override]
        assert guard.journal.owned(P) == override

        print(
            "PASS owned protocol-197 override metric 104",
            flush=True,
        )

        # 3. NetworkManager-style topology transition:
        # single surviving router at metric 100.
        ra_add(100, (B,))
        ra_delete(105)

        assert ra_route() == {
            "metric": 100,
            "hops": (B,),
        }

        print("PASS single-hop RA metric 100", flush=True)

        # 4. Route Guard must continue monitoring B
        # and remove its now-unnecessary owned override.
        with patch.object(
            mod, "combined_probe", return_value=(True, "test healthy")
        ):
            guard.step()

        assert P in guard.watched
        assert guard.watched[P]["hops"] == (B,)
        assert guard.hops[B].healthy is True
        assert not own_routes()
        assert guard.journal.owned(P) is None
        assert P not in guard.journal.entries

        print(
            "PASS continued single-hop supervision",
            flush=True,
        )
        print(
            "PASS exact protocol-197 deletion and journal cleanup",
            flush=True,
        )

        # 5. Simulate an unhealthy sole router after
        # the configured failure threshold has elapsed.
        # No alternative route may be invented.
        guard.hops[B].healthy = False

        watched, own, taken = mod.read_routes(guard.filters)
        desired = guard.desired(watched, taken)

        assert desired == {}
        assert P in guard.degraded
        assert not own_routes()

        print(
            "PASS last-router failure reports degraded state",
            flush=True,
        )
        print(
            "PASS no unverified failover route installed",
            flush=True,
        )

        # 6. Recover the surviving router.
        guard.hops[B].healthy = True
        desired = guard.desired(watched, taken)

        assert desired == {}
        assert P not in guard.degraded

        print("PASS sole-router health recovery", flush=True)

        # 7. Restore the original multipath topology.
        ra_add(105, multipath)
        ra_delete(100)

        with patch.object(
            mod, "combined_probe", return_value=(True, "test healthy")
        ):
            guard.step()

        assert guard.watched[P]["hops"] == multipath
        assert P not in guard.single_hop
        assert not own_routes()
        assert not guard.journal.entries

        print("PASS multipath redundancy restored", flush=True)

        # 8. Remove the test RA route.
        ra_delete(105)

        assert ra_route() is None
        assert not own_routes()

        print("PASS fixture removed", flush=True)
        print("RESULT: 10/10 PASS", flush=True)

    finally:
        guard.pool.shutdown(wait=True)
        temp.cleanup()


def parent():
    if os.geteuid() != 0:
        raise RuntimeError("Run with sudo")

    if not SOURCE.is_file():
        raise RuntimeError("Missing adjacent thread_route_guard.py")

    if any(
        line.split()[0] == NS
        for line in cmd("ip", "netns", "list").splitlines()
    ):
        raise RuntimeError("REFUSING existing namespace " + NS)

    created = False
    try:
        cmd("ip", "netns", "add", NS)
        created = True
        cmd("ip", "-n", NS, "link", "set", "lo", "up")

        print(
            cmd(
                "ip", "netns", "exec", NS,
                sys.executable,
                str(Path(__file__).resolve()),
                "--child",
            ),
            end="",
            flush=True,
        )
    finally:
        if created:
            result = subprocess.run(
                ["ip", "netns", "del", NS],
                capture_output=True,
                text=True,
            )
            if result.returncode:
                print(
                    "WARNING namespace removal failed:",
                    result.stderr.strip(),
                    flush=True,
                )
            elif any(
                line.split()[0] == NS
                for line in cmd("ip", "netns", "list").splitlines()
            ):
                print(
                    "WARNING namespace still listed",
                    flush=True,
                )
            else:
                print("PASS namespace removed", flush=True)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--child"]:
            child()
        elif len(sys.argv) == 1:
            parent()
        else:
            raise RuntimeError("Unexpected arguments")
    except Exception as exc:
        print(
            "FAIL",
            type(exc).__name__,
            str(exc),
            file=sys.stderr,
            flush=True,
        )
        sys.exit(1)