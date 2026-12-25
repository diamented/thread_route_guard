#!/usr/bin/env python3
"""Thread Route Guard: supervise RA-learned OMR routes and avoid dead next hops.

Every Thread border router announces its OMR prefix to the LAN in a Route
Information Option. With several border routers, NetworkManager on the host
installs one route with several next hops. When a border router disappears
without withdrawing its prefix, its next hop stays in that route until the
RIO lifetime runs out (1800 s with OpenThread).

The kernel keeps hashing flows onto the dead next hop: it only honours
neighbour state for multipath routes with forwarding=0, and Home Assistant
OS runs with forwarding=1.

This guard probes every next hop with Neighbor Solicitations. While at least
one next hop is dead and at least one is healthy, it installs its own route
over the healthy ones with a metric one below NetworkManager's.

It removes that route when no longer needed, including when NetworkManager
changes to a healthy single-next-hop route.

Own routes carry the routing protocol number PROTO, so they can be
recognised after a restart.

NetworkManager uses <device metric> for a prefix announced by one router
and <device metric> + 5 for a prefix announced by several.
"""

import ipaddress
import json
import logging
import os
import tempfile
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

PROTO = 197
OPTIONS_FILE = "/data/options.json"
JOURNAL_FILE = "/data/route_guard_state.json"

DEFAULTS = {
    "prefixes": [],
    "probe_interval": 5,
    "dead_after": 30,
    "healthy_after": 60,
    "dry_run": False,
    "log_level": "info",
    "rest_probe_enabled": False,
    "rest_port": 8081,
    "rest_timeout": 3,
}

log = logging.getLogger("thread_route_guard")


class Hop:
    """Health of one next hop, switching after sustained contrary results."""

    def __init__(self):
        self.healthy = None
        self.contrary_since = None

    def update(self, ok, now, dead_after, healthy_after):
        if ok is None:
            self.contrary_since = None
            return False

        if self.healthy is None:
            if ok:
                self.healthy, self.contrary_since = True, None
                return True
            if self.contrary_since is None:
                self.contrary_since = now
            if now - self.contrary_since >= dead_after:
                self.healthy, self.contrary_since = False, None
                return True
            return False

        if ok == self.healthy:
            self.contrary_since = None
            return False

        if self.contrary_since is None:
            self.contrary_since = now

        if now - self.contrary_since >= (
            healthy_after if ok else dead_after
        ):
            self.healthy, self.contrary_since = ok, None
            return True

        return False


def ip(*args):
    result = subprocess.run(
        ["ip", *args],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode:
        raise RuntimeError(
            f"ip {' '.join(args)}: {result.stderr.strip()}"
        )
    return result.stdout


def hops_of(route):
    """Sorted (gateway, device) pairs, single or multipath."""
    entries = route.get("nexthops") or [route]
    return tuple(sorted(
        (h["gateway"], h["dev"])
        for h in entries
        if "gateway" in h and "dev" in h
    ))


def describe(hops):
    devs = {dev for _, dev in hops}
    via = ", ".join(gw for gw, _ in hops)
    return (
        f"via {via} dev {devs.pop()}"
        if len(devs) == 1 else via
    )


def read_routes(filters):
    """Return watched RA routes, owned routes, and occupied metrics.

    watched: RA routes with one or more next hops.
    own: protocol-197 routes.
    taken: metrics used by routes not owned by Route Guard.
    """
    out = ip("-j", "-6", "route", "show", "table", "main")
    watched, own, taken = {}, {}, {}

    for route in json.loads(out) if out.strip() else []:
        dst = route.get("dst")
        if not dst or dst == "default":
            continue

        try:
            net = ipaddress.IPv6Network(dst)
        except ValueError:
            continue

        key = str(net)
        metric = route.get("metric", 0)
        hops = hops_of(route)
        protocol = str(route.get("protocol", "boot"))

        if protocol == str(PROTO):
            if filters and not any(
                net.subnet_of(f) for f in filters
            ):
                continue
            own.setdefault(key, []).append({
                "metric": metric,
                "hops": hops,
            })
            continue

        taken.setdefault(key, set()).add(metric)

        # Single-next-hop RA routes must remain supervised.
        if protocol != "ra" or not hops or net.prefixlen == 0:
            continue

        if filters and not any(
            net.subnet_of(f) for f in filters
        ):
            continue

        if (
            key not in watched
            or metric < watched[key]["metric"]
        ):
            watched[key] = {
                "metric": metric,
                "hops": hops,
            }

    return watched, own, taken


def probe(hop):
    """True if next hop answers Neighbor Solicitation."""
    gateway, dev = hop

    try:
        result = subprocess.run(
            [
                "ndisc6", "-q", "-1", "-r", "3",
                "-w", "1000", gateway, dev,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        return None, "probe timed out (unknown, not dead)"
    except OSError as exc:
        return None, f"probe execution failed: {exc}"

    if result.returncode == 0:
        return True, result.stderr.strip()
    if result.returncode == 2:
        return False, "no neighbor advertisement after retries"

    return (
        None,
        f"ndisc6 error {result.returncode}: "
        f"{result.stderr.strip()}",
    )


def rest_probe(hop, port=8081, timeout=3):
    """Scoped IPv6 REST role health."""
    gateway, dev = hop

    try:
        if not ipaddress.IPv6Address(gateway).is_link_local:
            return False, "non-link-local next hop"

        scope = socket.if_nametoindex(dev)

        with socket.socket(
            socket.AF_INET6, socket.SOCK_STREAM
        ) as sock:
            sock.settimeout(timeout)
            sock.connect((gateway, port, 0, scope))
            sock.sendall(
                b"GET /node/state HTTP/1.1\r\n"
                b"Host: otbr\r\n"
                b"Connection: close\r\n"
                b"Accept: application/json\r\n\r\n"
            )

            response = bytearray()
            while len(response) <= 8192:
                chunk = sock.recv(
                    min(4096, 8193 - len(response))
                )
                if not chunk:
                    break
                response.extend(chunk)

        if len(response) > 8192:
            return False, "REST response too large"

        header, sep, body = bytes(response).partition(
            b"\r\n\r\n"
        )
        if not sep:
            return False, "incomplete REST headers"

        lines = header.split(b"\r\n")
        status_line = lines[0].split()

        if (
            len(status_line) != 3
            or not status_line[0].startswith(b"HTTP/1.")
            or status_line[1] != b"200"
        ):
            return False, "REST non-200 response"

        headers = {}
        for line in lines[1:]:
            if b":" not in line:
                return False, "malformed REST header"
            key, val = line.split(b":", 1)
            headers[key.strip().lower()] = (
                val.strip().lower()
            )

        if b"transfer-encoding" in headers:
            return False, "unsupported transfer encoding"

        if b"content-length" in headers:
            length = int(headers[b"content-length"])
            if length != len(body):
                return False, "incomplete REST body"

        role = json.loads(body.decode("utf-8"))
        if not isinstance(role, str):
            return False, "invalid REST role type"

        role = role.strip().lower()
        if role in ("router", "leader", "child"):
            return True, role

        return False, "REST role " + repr(role)

    except (
        OSError, TimeoutError, ValueError, UnicodeError
    ) as exc:
        return (
            False,
            f"REST failure: {type(exc).__name__}: {exc}",
        )


def combined_probe(
    hop,
    rest_enabled=False,
    rest_port=8081,
    rest_timeout=3,
):
    ns_ok, ns_detail = probe(hop)

    if not rest_enabled:
        return ns_ok, ns_detail

    if ns_ok is not True:
        return ns_ok, "NS: " + ns_detail

    rest_ok, rest_detail = rest_probe(
        hop, rest_port, rest_timeout
    )
    return rest_ok, "REST: " + rest_detail


def route_args(dst, route):
    args = [
        dst, "proto", str(PROTO),
        "metric", str(route["metric"]),
    ]

    if len(route["hops"]) == 1:
        gateway, dev = route["hops"][0]
        return args + ["via", gateway, "dev", dev]

    for gateway, dev in route["hops"]:
        args += ["nexthop", "via", gateway, "dev", dev]

    return args


def route_record(route):
    if route is None:
        return None
    return {
        "metric": route["metric"],
        "hops": [list(h) for h in route["hops"]],
    }


def decode_record(value):
    if value is None:
        return None

    if (
        not isinstance(value, dict)
        or set(value) != {"metric", "hops"}
    ):
        raise ValueError("Invalid route record")

    if (
        type(value["metric"]) is not int
        or not 0 <= value["metric"] <= 4294967295
    ):
        raise ValueError("Invalid metric")

    hops = value["hops"]
    if not isinstance(hops, list) or not hops:
        raise ValueError("Invalid next hops")

    clean = []
    for hop in hops:
        if (
            not isinstance(hop, list)
            or len(hop) != 2
            or not all(isinstance(x, str) for x in hop)
        ):
            raise ValueError("Invalid next hop")

        gw, dev = hop
        if (
            not ipaddress.IPv6Address(gw).is_link_local
            or not dev
            or not dev.replace("_", "").replace(
                "-", ""
            ).replace(".", "").isalnum()
        ):
            raise ValueError("Invalid gateway or interface")

        clean.append((gw, dev))

    if len(set(clean)) != len(clean):
        raise ValueError("Duplicate next hop")

    return {
        "metric": value["metric"],
        "hops": tuple(sorted(clean)),
    }


class OwnershipJournal:
    """One write-ahead record per destination."""

    def __init__(self, path, filters):
        self.path = path
        self.filters = filters
        self.entries = {}

        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)

            if (
                not isinstance(data, dict)
                or data.get("version") != 1
                or not isinstance(data.get("entries"), dict)
            ):
                raise ValueError("Invalid journal schema")

            for dst, entry in data["entries"].items():
                self.validate_dst(dst)

                if (
                    not isinstance(entry, dict)
                    or set(entry) != {
                        "state", "before", "after"
                    }
                    or entry["state"] not in (
                        "pending", "installed"
                    )
                ):
                    raise ValueError("Invalid journal entry")

                before = decode_record(entry["before"])
                after = decode_record(entry["after"])

                if (
                    entry["state"] == "installed"
                    and (
                        before is not None
                        or after is None
                    )
                ):
                    raise ValueError(
                        "Invalid committed journal entry"
                    )

                if before is None and after is None:
                    raise ValueError(
                        "Empty journal transition"
                    )

                self.entries[dst] = {
                    "state": entry["state"],
                    "before": before,
                    "after": after,
                }

    def validate_dst(self, dst):
        net = ipaddress.IPv6Network(
            dst, strict=True
        )
        if not self.filters or not any(
            net == f for f in self.filters
        ):
            raise ValueError(
                "Journal destination not explicitly configured: "
                + dst
            )

    def persist(self):
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, exist_ok=True)

        data = {
            "version": 1,
            "entries": {
                dst: {
                    "state": e["state"],
                    "before": route_record(e["before"]),
                    "after": route_record(e["after"]),
                }
                for dst, e in self.entries.items()
            },
        }

        fd, temp = tempfile.mkstemp(
            prefix=".route_guard_", dir=directory
        )

        try:
            with os.fdopen(
                fd, "w", encoding="utf-8"
            ) as f:
                json.dump(data, f, sort_keys=True)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())

            os.replace(temp, self.path)

            dirfd = os.open(
                directory,
                os.O_RDONLY
                | getattr(os, "O_DIRECTORY", 0),
            )
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def set(self, dst, state, before, after):
        self.validate_dst(dst)

        if state == "installed":
            before = None

        self.entries[dst] = {
            "state": state,
            "before": before,
            "after": after,
        }
        self.persist()

    def remove(self, dst):
        self.entries.pop(dst, None)
        self.persist()

    def owned(self, dst):
        entry = self.entries.get(dst)
        return (
            entry["after"]
            if entry and entry["state"] == "installed"
            else None
        )


class Guard:
    def __init__(
        self, options, journal_path=JOURNAL_FILE
    ):
        self.opt = options
        self.filters = [
            ipaddress.IPv6Network(p, strict=False)
            for p in options["prefixes"]
        ]
        self.dry_run = options["dry_run"]

        if not self.dry_run and not self.filters:
            raise ValueError(
                "Active mode requires explicit prefixes"
            )

        self.journal = (
            None if self.dry_run
            else OwnershipJournal(
                journal_path, self.filters
            )
        )

        self.hops = {}
        self.watched = {}
        self.simulated = {}
        self.blocked = set()
        self.uncertain = set()

        # New topology and availability states.
        self.degraded = set()
        self.single_hop = set()
        self.missing_ra = set()

        self.failing = None
        self.pool = ThreadPoolExecutor(
            max_workers=8
        )

    def own_routes(self, kernel_own):
        return (
            self.simulated
            if self.dry_run else kernel_own
        )

    def kernel_state(self, dst):
        _, own, _ = read_routes(self.filters)
        routes = own.get(dst, [])

        if len(routes) > 1:
            raise RuntimeError(
                f"Ambiguous protocol-{PROTO} routes "
                f"for {dst}: {routes}"
            )

        return routes[0] if routes else None

    def recover(self):
        if self.dry_run:
            return

        for dst, entry in list(
            self.journal.entries.items()
        ):
            actual = self.kernel_state(dst)
            before = entry["before"]
            after = entry["after"]

            if entry["state"] == "pending":
                if actual == after:
                    if after is None:
                        self.journal.remove(dst)
                    else:
                        self.journal.set(
                            dst, "installed", None, after
                        )
                    log.warning(
                        "Recovered completed pending "
                        "route operation for %s", dst
                    )

                elif actual == before:
                    if before is None:
                        self.journal.remove(dst)
                    else:
                        self.journal.set(
                            dst, "installed", None, before
                        )
                    log.warning(
                        "Recovered unexecuted pending "
                        "route operation for %s", dst
                    )

                elif actual is None:
                    self.journal.remove(dst)
                    log.warning(
                        "Cleared pending journal after "
                        "kernel route disappeared for %s",
                        dst,
                    )
                else:
                    raise RuntimeError(
                        "Unresolved journal/kernel "
                        f"conflict for {dst}: {actual}"
                    )

            elif actual is None:
                self.journal.remove(dst)
                log.warning(
                    "Cleared stale committed journal "
                    "after kernel route disappeared "
                    "for %s", dst
                )

            elif actual != after:
                raise RuntimeError(
                    "Committed journal/kernel mismatch "
                    f"for {dst}: {actual}"
                )

    def mutate(
        self, dst, before, after, action
    ):
        if self.dry_run:
            return

        self.journal.validate_dst(dst)

        if any(
            r is not None
            and decode_record(route_record(r)) != r
            for r in (before, after)
        ):
            raise ValueError(
                "Noncanonical route identity"
            )

        if self.kernel_state(dst) != before:
            raise RuntimeError(
                f"Preflight route mismatch for {dst}"
            )

        recorded = self.journal.owned(dst)

        if (
            before is not None
            and recorded != before
        ):
            raise RuntimeError(
                f"Route not owned by journal for {dst}"
            )

        if (
            before is None
            and dst in self.journal.entries
        ):
            raise RuntimeError(
                f"Unexpected journal entry for {dst}"
            )

        _, _, taken = read_routes(self.filters)

        if (
            after is not None
            and after["metric"]
            in taken.get(dst, set())
        ):
            raise RuntimeError(
                f"Metric conflict for {dst}"
            )

        self.journal.set(
            dst, "pending", before, after
        )

        if action == "add":
            ip(
                "-6", "route", "add",
                *route_args(dst, after)
            )
        elif action == "replace":
            ip(
                "-6", "route", "replace",
                *route_args(dst, after)
            )
        elif action == "delete":
            ip(
                "-6", "route", "del",
                *route_args(dst, before)
            )
        else:
            raise ValueError(
                "Invalid operation"
            )

        if self.kernel_state(dst) != after:
            raise RuntimeError(
                "Route mutation readback mismatch "
                f"for {dst}"
            )

        if after is None:
            self.journal.remove(dst)
        else:
            self.journal.set(
                dst, "installed", None, after
            )

    def add(self, dst, route, reason):
        log.info(
            "%s route %s %s (%s)",
            "Would add" if self.dry_run else "Adding",
            dst,
            describe(route["hops"]),
            reason,
        )

        if self.dry_run:
            self.simulated.setdefault(
                dst, []
            ).append(route)
        else:
            self.mutate(
                dst, None, route, "add"
            )

    def delete(self, dst, route, reason):
        log.info(
            "%s route %s %s (%s)",
            (
                "Would remove"
                if self.dry_run else "Removing"
            ),
            dst,
            describe(route["hops"]),
            reason,
        )

        if self.dry_run:
            self.simulated[dst].remove(route)
            if not self.simulated[dst]:
                del self.simulated[dst]
        else:
            self.mutate(
                dst, route, None, "delete"
            )

    def verify(self, dst, expected):
        if self.kernel_state(dst) != expected:
            raise RuntimeError(
                f"Route verification failed for {dst}"
            )

    def replace(self, dst, old, new):
        if self.dry_run:
            self.delete(
                dst, old, "replacing override"
            )
            self.add(
                dst, new, "replacement override"
            )
        else:
            if old["metric"] != new["metric"]:
                raise RuntimeError(
                    "Refusing metric change "
                    "during replacement"
                )
            self.mutate(
                dst, old, new, "replace"
            )

    def log_watched(self, watched):
        # Emit warnings/errors on transitions,
        # not on every five-second probe.
        single = {
            dst for dst, route in watched.items()
            if len(route["hops"]) == 1
        }

        configured = {
            str(net) for net in self.filters
        }
        missing = configured - set(watched)

        for dst in missing - self.missing_ra:
            log.error(
                "No RA route advertised for configured "
                "OMR prefix %s; no verified failover "
                "available", dst
            )

        for dst in self.missing_ra - missing:
            log.info(
                "RA route restored for OMR prefix %s",
                dst,
            )

        for dst in single - self.single_hop:
            log.warning(
                "Only one RA next hop for %s; "
                "monitoring continues without "
                "failover redundancy", dst
            )

        for dst in self.single_hop - single:
            if dst in watched:
                log.info(
                    "RA next-hop redundancy restored "
                    "for %s", dst
                )

        for dst in (
            self.watched.keys() - watched.keys()
        ):
            log.info(
                "No longer watching %s "
                "(RA route absent)", dst
            )

        for dst, route in watched.items():
            if self.watched.get(dst) != route:
                log.info(
                    "Watching %s %s "
                    "(NetworkManager metric %d)",
                    dst,
                    describe(route["hops"]),
                    route["metric"],
                )

        self.single_hop = single
        self.missing_ra = missing
        self.watched = watched

    def check_hops(self, watched):
        keys = {
            hop
            for route in watched.values()
            for hop in route["hops"]
        }

        for hop in self.hops.keys() - keys:
            del self.hops[hop]

        results = dict(zip(
            keys,
            self.pool.map(
                lambda h: combined_probe(
                    h,
                    self.opt["rest_probe_enabled"],
                    self.opt["rest_port"],
                    self.opt["rest_timeout"],
                ),
                keys,
            ),
        ))

        now = time.monotonic()

        for hop, (ok, detail) in results.items():
            state = self.hops.setdefault(
                hop, Hop()
            )

            if ok is None:
                state.contrary_since = None
                log.warning(
                    "Probe indeterminate for "
                    "%s%%%s: %s",
                    hop[0], hop[1], detail,
                )
                continue

            log.debug(
                "Probe %s%%%s: %s %s",
                hop[0],
                hop[1],
                "ok" if ok else "failed",
                detail,
            )

            if state.update(
                ok,
                now,
                self.opt["dead_after"],
                self.opt["healthy_after"],
            ):
                log.info(
                    "Next hop %s dev %s is %s",
                    hop[0],
                    hop[1],
                    (
                        "healthy again"
                        if state.healthy else "dead"
                    ),
                )

    def desired(self, watched, taken):
        result = {}
        self.uncertain = set()
        degraded = set()

        for dst, route in watched.items():
            if any(
                self.hops[h].healthy is None
                for h in route["hops"]
            ):
                self.uncertain.add(dst)
                continue

            healthy = tuple(
                h for h in route["hops"]
                if self.hops[h].healthy is True
            )

            if not healthy:
                degraded.add(dst)
                continue

            # When only one advertised next hop
            # exists and is healthy, NetworkManager
            # already owns the correct route.
            if len(healthy) == len(
                route["hops"]
            ):
                continue

            metric = route["metric"] - 1

            if (
                metric < 0
                or metric in taken.get(
                    dst, set()
                )
            ):
                if dst not in self.blocked:
                    log.error(
                        "Cannot route around the "
                        "dead next hop for %s: "
                        "metric %d is already used "
                        "by another route",
                        dst, metric,
                    )
                    self.blocked.add(dst)
                continue

            self.blocked.discard(dst)
            result[dst] = {
                "metric": metric,
                "hops": healthy,
            }

        for dst in degraded - self.degraded:
            log.error(
                "No verified healthy RA next hop "
                "for %s; no safe override available",
                dst,
            )

        for dst in self.degraded - degraded:
            log.info(
                "Verified RA next-hop availability "
                "restored for %s",
                dst,
            )

        self.degraded = degraded
        return result

    def reconcile(self, desired, own):
        for dst, routes in list(
            own.items()
        ):
            if (
                dst in self.uncertain
                and dst in self.watched
            ):
                continue

            if self.dry_run:
                ra = self.watched.get(dst)
                if (
                    not ra
                    or len(routes) != 1
                ):
                    continue
                old = routes[0]

            else:
                old = self.journal.owned(dst)

                if (
                    old is None
                    or routes != [old]
                ):
                    log.warning(
                        "Preserving unowned or "
                        "ambiguous protocol-%d "
                        "route %s",
                        PROTO, dst,
                    )
                    continue

                if dst not in self.watched:
                    log.warning(
                        "Preserving journal-owned "
                        "override %s while RA "
                        "is absent", dst,
                    )
                    continue

            want = desired.get(dst)

            if want == old:
                continue

            if want:
                self.replace(
                    dst, old, want
                )
            else:
                self.delete(
                    dst, old,
                    "no longer needed",
                )

        for dst, route in desired.items():
            if dst not in own:
                self.add(
                    dst, route,
                    "failed next hop detected",
                )

    def step(self):
        self.recover()

        watched, kernel_own, taken = (
            read_routes(self.filters)
        )

        self.log_watched(watched)
        self.check_hops(watched)

        self.reconcile(
            self.desired(watched, taken),
            self.own_routes(kernel_own),
        )

    def cleanup(self):
        if self.dry_run:
            return

        watched, own, _ = read_routes(
            self.filters
        )
        self.watched = watched

        for dst, routes in own.items():
            old = self.journal.owned(dst)
            if (
                old is not None
                and routes == [old]
            ):
                self.delete(
                    dst, old,
                    "graceful shutdown",
                )

    def run(self):
        while True:
            started = time.monotonic()

            try:
                self.step()
                if self.failing:
                    log.info(
                        "Recovered from: %s",
                        self.failing,
                    )
                    self.failing = None

            except Exception as exc:
                message = (
                    f"{type(exc).__name__}: {exc}"
                )
                if message != self.failing:
                    log.error(message)
                self.failing = message

            time.sleep(max(
                0.5,
                self.opt["probe_interval"]
                - (time.monotonic() - started),
            ))


def load_options():
    options = dict(DEFAULTS)

    try:
        with open(OPTIONS_FILE) as f:
            options.update(json.load(f))
    except FileNotFoundError:
        pass

    if (
        not isinstance(
            options.get("prefixes"), list
        )
        or not all(
            isinstance(p, str)
            for p in options["prefixes"]
        )
    ):
        raise ValueError(
            "prefixes must be a list of strings"
        )

    for key, low, high in (
        ("probe_interval", 2, 60),
        ("dead_after", 5, 1800),
        ("healthy_after", 5, 3600),
    ):
        val = options.get(key)
        if (
            type(val) is not int
            or not low <= val <= high
        ):
            raise ValueError(
                f"{key} must be an integer "
                f"in [{low}, {high}]"
            )

    if type(options.get("dry_run")) is not bool:
        raise ValueError(
            "dry_run must be boolean"
        )

    if options.get("log_level") not in (
        "debug", "info", "warning", "error"
    ):
        raise ValueError(
            "invalid log_level"
        )

    if (
        type(
            options.get("rest_probe_enabled")
        ) is not bool
    ):
        raise ValueError(
            "rest_probe_enabled must be boolean"
        )

    for key, low, high in (
        ("rest_port", 1, 65535),
        ("rest_timeout", 1, 10),
    ):
        value = options.get(key)
        if (
            type(value) is not int
            or not low <= value <= high
        ):
            raise ValueError(
                f"{key} must be integer "
                f"in [{low}, {high}]"
            )

    for p in options["prefixes"]:
        ipaddress.IPv6Network(
            p, strict=False
        )

    return options


def main():
    try:
        options = load_options()
    except (
        ValueError, TypeError
    ) as exc:
        print(
            f"Invalid configuration: {exc}",
            file=sys.stderr,
        )
        sys.exit(1)

    logging.basicConfig(
        level=options["log_level"].upper(),
        stream=sys.stdout,
        format=(
            "%(asctime)s %(levelname)s "
            "%(message)s"
        ),
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    try:
        guard = Guard(options)
        guard.recover()
    except (
        ValueError, RuntimeError, OSError
    ) as exc:
        log.error(
            "Cannot safely initialize guard: %s",
            exc,
        )
        sys.exit(1)

    def stop(signum, _frame):
        log.info(
            "Received %s, removing own routes",
            signal.Signals(signum).name,
        )

        try:
            guard.cleanup()
        except Exception as exc:
            log.error(
                "Cleanup failed: %s: %s",
                type(exc).__name__,
                exc,
            )
            sys.exit(1)

        sys.exit(0)

    signal.signal(
        signal.SIGTERM, stop
    )
    signal.signal(
        signal.SIGINT, stop
    )

    log.info(
        "Thread Route Guard started: "
        "prefixes=%s, probe every %ds, "
        "dead after %ds, healthy after %ds, "
        "REST %s%s",
        options["prefixes"] or "all",
        options["probe_interval"],
        options["dead_after"],
        options["healthy_after"],
        (
            "enabled"
            if options["rest_probe_enabled"]
            else "disabled"
        ),
        (
            ", DRY RUN (no route changes)"
            if guard.dry_run else ""
        ),
    )

    guard.run()


if __name__ == "__main__":
    main()
