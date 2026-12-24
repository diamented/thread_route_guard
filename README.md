# Thread Route Guard (Hardened Test Fork)

Experimental fork of [skohls/thread_route_guard](https://github.com/skohls/thread_route_guard).

This repository is maintained at:
https://github.com/diamented/thread_route_guard

It is not an upstream release. Version 0.1.5 is a development candidate and
has not yet been qualified or deployed to production.

## Purpose

Thread Route Guard maintains IPv6 connectivity between Home Assistant OS
and Matter-over-Thread devices when one or more OpenThread Border Routers
become unavailable.

Home Assistant OS can retain stale Router Advertisement (RA) multipath
next hops after an OTBR failure. Route Guard detects unhealthy next hops
and installs a temporary, lower-metric IPv6 route through confirmed
healthy next hops.

The application does not modify NetworkManager's RA-learned routes.
Its own routes use routing protocol 197.

## Repository structure

The repository retains the upstream `thread_route_guard/` directory.

It contains one Home Assistant app with:

- App slug: `thread_route_guard_hardened`
- Candidate version: `0.1.5`
- Supported architectures: `amd64`, `aarch64`
- Container registry: GitHub Container Registry (GHCR)
- Routing protocol: `197`

The app image configuration uses:

`ghcr.io/diamented/{arch}-addon-thread_route_guard_hardened`

The GitHub Actions workflow uses `APP: thread_route_guard` because
that is the application source directory.

## Version status

### v0.1.4: Production baseline

Version 0.1.4 is the existing, operational Home Assistant OS
installation.

The production deployment has previously passed controlled validation
of:

- Bidirectional OTBR failure and recovery
- IPv6 route failover
- Protocol-197 route ownership
- Persistent journal recovery
- Graceful shutdown and route cleanup
- Existing Neighbor Solicitation health probing

Production v0.1.4 must remain the known-good rollback baseline
until v0.1.5 completes qualification.

### v0.1.5: Development candidate, not deployed

Version 0.1.5 introduces optional OpenThread Border Router REST
health probing.

REST probing is disabled by default.

With REST disabled, the application retains the original
Neighbor Solicitation-only health assessment behavior.

With REST enabled, the application:

1. Discovers IPv6 next hops dynamically from the watched
   RA-learned multipath route.
2. Uses the route's outgoing network interface to scope
   link-local IPv6 REST connections.
3. Performs Neighbor Solicitation before attempting REST.
4. Queries the discovered OTBR's `/node/state` endpoint.
5. Recognizes `router`, `leader`, and `child` as attached roles.
6. Treats REST failures and non-attached roles as failed
   health observations.
7. Applies the existing failure and recovery hysteresis.
8. Continues probing unhealthy advertised next hops so that
   recovered routers can rejoin.
9. Supports an arbitrary number of discovered RA next hops,
   without manually configured router-to-IP mappings.

REST is an additional health signal, not proof of end-to-end
OMR forwarding.

The application continues to use protocol 197, its existing
route ownership journal, and its existing routing metric policy.

## Configuration

The Home Assistant app Configuration tab provides:

| Option | Default | Purpose |
|---|---|---|
| `prefixes` | `[]` | IPv6 prefixes to monitor |
| `probe_interval` | `5` | Seconds between health checks |
| `dead_after` | `30` | Seconds of failed observations before declaring a next hop dead |
| `healthy_after` | `60` | Seconds of successful observations before declaring recovery |
| `dry_run` | `true` | Log proposed route changes without modifying routes |
| `log_level` | `info` | Application logging verbosity |
| `rest_probe_enabled` | `false` | Enable optional REST health probing |
| `rest_port` | `8081` | OTBR REST TCP port |
| `rest_timeout` | `3` | REST response timeout in seconds |

Active routing requires an explicitly configured prefix filter.

An empty prefix filter is permitted in dry-run mode, but active
routing will refuse to initialize without an explicit prefix.

For the current HomeOps environment, the watched OMR prefix is:

`fd98:3f8a:845e:1::/64`

This environment-specific prefix is not embedded in the published
default configuration.

## Persistent route ownership journal

When active routing is enabled, Route Guard maintains a write-ahead
ownership journal in its private persistent application data volume:

`/data/route_guard_state.json`

The journal records intended route mutations before changing kernel
routes and verifies kernel state afterward.

The application must not adopt, replace, or delete conflicting
routes that it cannot establish ownership of.

The journal is separate from the Supervisor-managed configuration file:

`/data/options.json`

Dry-run mode does not write the ownership journal or mutate routes.

## Development and testing

The application must be qualified on a disposable Debian Linux
lab VM before any production upgrade.

From the repository root, run:

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m compileall -q thread_route_guard/rootfs/usr/bin tests
```

The repository also contains isolated Linux network-namespace
qualification tests under `tests/lab/`.

These tests require root privileges and must be executed only
on a disposable Debian lab VM.

Do not run the namespace tests on Home Assistant OS or on
the production OTBR Raspberry Pi hosts.

See QUALIFICATION.md for the complete staged
qualification and rollback procedure.

Passing Python unit tests alone does not establish that v0.1.5
is ready for production.

## GitHub Actions and image publication

The workflow is located at:

`.github/workflows/builder.yaml`

Pull requests run lint, unit tests, and image builds without
publishing images.

Pushes to `main` can publish GHCR images after the required
jobs succeed.

The workflow retains its existing immutable-version policy:
an already published version tag is not overwritten.

Do not merge to `main` or publish v0.1.5 without explicit approval.

Both `amd64` and `aarch64` images must be verified before
a Home Assistant OS upgrade.

## Installation and controlled upgrade

Add the repository to the Home Assistant app store:

https://github.com/diamented/thread_route_guard

Do not install or run this experimental app concurrently with
the existing active Route Guard instance.

Before upgrading:

1. Complete Debian lab qualification.
2. Pass GitHub pull-request CI.
3. Verify both architecture images have been published.
4. Back up the production v0.1.4 installation, options,
   and persistent ownership journal.
5. Record the current protocol-197 route state.
6. Schedule a controlled maintenance window.
7. Stop v0.1.4 before starting v0.1.5.
8. Begin v0.1.5 validation in dry-run mode.
9. Confirm correct RA next-hop discovery and REST role results.
10. Obtain explicit approval before enabling active routing.

The existing Home Assistant OTBR integrations continue using
their working IPv4 REST endpoints.

No changes to the completed OTBR REST/firewall infrastructure
are required for this development candidate.

## Rollback

If v0.1.5 fails qualification or controlled acceptance:

1. Stop v0.1.5.
2. Verify cleanup of its journal-owned protocol-197 routes.
3. Preserve unresolved route and journal state for investigation.
4. Do not blindly delete protocol-197 routes.
5. Restore the backed-up v0.1.4 application and configuration.
6. Reconcile the persistent journal using the verified recovery
   procedure if necessary.
7. Start only one Route Guard instance.
8. Confirm the RA route, Matter connectivity, and both existing
   IPv4 Home Assistant OTBR integrations.

The production v0.1.4 baseline remains authoritative until
v0.1.5 has passed all required acceptance tests.

## Documentation

- [Detailed application documentation](thread_routeHANGELOG.md
- QUALIFICATION.md

## Source and license

The routing implementation is based on the original MIT-licensed
Thread Route Guard project by Stephan Kohls.

See [LICENSE](LICENSE) for the applicable license.

This hardened fork remains experimental and is not an official
upstream release.