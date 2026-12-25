# Thread Route Guard (Hardened Test Fork)

Experimental fork of [skohls/thread_route_guard](https://github.com/skohls/thread_route_guard).

Maintained repository: [diamented/thread_route_guard](https://github.com/diamented/thread_route_guard)

This is not an official upstream release.

**Current candidate: v0.1.6.** Debian lab qualification is complete. Home Assistant OS (HAOS) v0.1.6 acceptance remains pending.

## Purpose

Thread Route Guard maintains IPv6 routing between Home Assistant OS and Matter-over-Thread devices when one or more OpenThread Border Routers (OTBRs) become unavailable.

Home Assistant OS can retain stale Router Advertisement (RA) next hops after an OTBR failure. Route Guard monitors the advertised next hops and, when justified by confirmed health observations, installs a temporary lower-metric IPv6 route through healthy next hops.

Route Guard does not modify NetworkManager's RA-learned routes. Its own routes use routing protocol 197 and are managed through a persistent ownership journal.

## Repository structure

The repository retains the upstream `thread_route_guard/` application directory.

Application properties:

| Property | Value |
| --- | --- |
| App slug | `thread_route_guard_hardened` |
| Candidate version | `0.1.6` |
| Architectures | `amd64`, `aarch64` |
| Registry | GitHub Container Registry (GHCR) |
| Routing protocol | `197` |
| Release stage | Experimental |
| Default mode | Dry-run |

Container image template:

`ghcr.io/diamented/{arch}-addon-thread_route_guard_hardened`

The GitHub Actions workflow uses `APP: thread_route_guard`, matching the application source directory.

## Version status

### v0.1.6: Lab-qualified candidate

Version 0.1.6 corrects a monitoring gap discovered during an OTBR reboot.

NetworkManager can temporarily change an RA-learned multipath route into a single-next-hop route. Earlier Route Guard logic could stop monitoring that prefix while only one next hop remained advertised.

Version 0.1.6:

- Recognizes a valid RA-learned route containing one next hop.
- Continues monitoring that next hop instead of requiring a multipath route.
- Supports transitions between multiple, single, and zero advertised next hops.
- Preserves dynamic support for additional OTBRs without manually maintained router mappings.
- Reports degraded routing conditions through warning and error logging.
- Avoids inventing replacement next hops when no valid advertised candidate is available.
- Preserves route ownership, journal reconciliation, recovery hysteresis, and safe cleanup.

The implementation retains the existing REST and Neighbor Solicitation health mechanisms.

**Completed Debian lab qualification:**

| Test group | Result |
| --- | --- |
| Python unit tests | 42/42 passed |
| Existing isolated kernel tests | 17/17 passed |
| Stage 5 single-hop kernel checks | 10/10 passed |
| Total kernel checks | 27/27 passed |
| Test namespace cleanup | Completed |

These results qualify the tested lab candidate. They do not establish HAOS production acceptance.

### v0.1.5: Previous operational version and rollback baseline

Version 0.1.5 introduced optional OpenThread Border Router REST health probing and dynamic next-hop discovery.

It passed Debian lab qualification and controlled HAOS testing, including bidirectional failover and recovery, journal cleanup, and OTBR-B Ethernet isolation.

Its identified limitation is the single-next-hop monitoring gap addressed by v0.1.6.

Retain the working v0.1.5 installation and configuration for rollback until v0.1.6 passes controlled HAOS acceptance.

### v0.1.4: Earlier production baseline

Version 0.1.4 established the hardened route-ownership and recovery behavior, including:

- Protocol-197 ownership.
- Persistent write-ahead journal.
- Controlled route replacement and cleanup.
- Bidirectional failure and recovery handling.
- Graceful shutdown.
- Neighbor Solicitation health probing.

Historical changes are documented in `thread_route_guard/CHANGELOG.md`.

## Health monitoring

### Neighbor Solicitation

Neighbor Solicitation is the compatibility health mechanism.

It evaluates IPv6 neighbor reachability while preserving indeterminate results for execution errors, timeouts, and other conditions that do not establish a definite healthy or failed observation.

### Optional OTBR REST probing

When `rest_probe_enabled` is true, Route Guard:

1. Discovers watched IPv6 next hops from the RA-learned route.
2. Uses each next hop's outgoing interface for scoped link-local IPv6 communication.
3. Performs Neighbor Solicitation and REST health assessment.
4. Queries the OTBR `/node/state` endpoint.
5. Recognizes `router`, `leader`, and `child` as attached Thread roles.
6. Treats non-attached roles, invalid responses, HTTP failures, and REST connection failures as failed health observations.
7. Continues probing advertised unhealthy next hops for recovery.

REST probing is disabled by default.

No manually configured IPv4 addresses, DNS mappings, or router-to-next-hop tables are required.

REST health confirms an OTBR's reported Thread attachment state. It does not independently prove end-to-end Matter or OMR forwarding.

## Single-next-hop and degraded routing behavior

Version 0.1.6 monitors RA-learned routes according to their actual advertised next hops.

| RA next-hop state | Expected behavior |
| --- | --- |
| Multiple next hops | Monitor discovered candidates and apply existing health-based routing policy. |
| One next hop | Continue monitoring the single advertised candidate. Do not discard the route merely because it is no longer multipath. |
| Zero next hops | Report the missing advertised route state; do not invent a next hop. |
| Previously unhealthy next hop returns | Apply the existing recovery hysteresis before declaring recovery. |
| Route ownership ambiguous | Preserve conflicting or unowned routes rather than making unsafe changes. |

A single advertised next hop is not proof that the router is healthy. Health probing and the configured hysteresis remain authoritative.

## Configuration

The Home Assistant app Configuration tab exposes:

| Option | Default | Purpose |
| --- | --- | --- |
| `prefixes` | `[]` | IPv6 prefixes to monitor |
| `probe_interval` | `5` | Health-check interval in seconds |
| `dead_after` | `30` | Failed-observation duration before declaring a next hop dead |
| `healthy_after` | `60` | Successful-observation duration before declaring recovery |
| `dry_run` | `true` | Log proposed changes without mutating routes |
| `log_level` | `info` | Logging verbosity |
| `rest_probe_enabled` | `false` | Enable optional REST health probing |
| `rest_port` | `8081` | OTBR REST TCP port |
| `rest_timeout` | `3` | REST response timeout in seconds |

Active routing requires an explicitly configured prefix filter. An empty prefix filter is permitted in dry-run mode but must not be used to initialize active routing.

For the HomeOps environment, the monitored OMR prefix is:

`fd98:3f8a:845e:1::/64`

This environment-specific value is not embedded in the published application defaults.

## Persistent route ownership journal

In active mode, Route Guard maintains its write-ahead ownership journal at:

`/data/route_guard_state.json`

The journal records intended route mutations before modifying kernel routes and verifies the resulting kernel state.

The application must not adopt, replace, or delete conflicting routes unless it can establish ownership.

Supervisor-managed configuration is stored separately at:

`/data/options.json`

Dry-run mode does not mutate routes or write the ownership journal.

## Development and testing

Development changes originate in the canonical Mac development source. The complete source directory, including hidden files and directories, is transferred to the disposable Debian CD-LAB VM for testing.

No code or test corrections should originate on CD-LAB. If qualification identifies a defect, correct the Mac source first, transfer the complete tree again, and retest.

From the repository root on CD-LAB, run the Python qualification commands:

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m compileall -q thread_route_guard/rootfs/usr/bin tests
```

The isolated Linux kernel tests are under `tests/lab/` and require root privileges.

The qualification suite includes:

- Stage 2C kernel tests.
- Stage 2D kernel tests.
- Stage 4 kernel tests.
- Stage 5 single-hop transition tests.

The Stage 5 suite validates transitions involving metric-105 RA multipath routes, metric-100 single-hop routes, journal-owned protocol-197 overrides, cleanup, and recovery.

Run privileged namespace tests only on the disposable Debian lab VM, using `sudo` as required.

Do not run these tests on HAOS or the production OTBR Raspberry Pi appliances.

See `QUALIFICATION.md` for qualification stages, acceptance criteria, and rollback requirements.

## GitHub Actions and image publication

The build workflow is located at:

`.github/workflows/builder.yaml`

The existing workflow supports pull-request validation and GHCR image publication on the configured publishing branch.

The immutable-version policy must be preserved: previously published version tags must not be overwritten.

The v0.1.6 application manifest must declare:

`version: "0.1.6"`

A successful GitHub Action does not itself establish that the application manifest, release documentation, and published architecture images are correct.

Before HAOS acceptance, verify:

- The v0.1.6 manifest is published.
- The workflow completes successfully.
- Both `amd64` and `aarch64` images are available for v0.1.6.
- The source and tests match the lab-qualified candidate.
- The previous operational version remains available for rollback.

Repository synchronization uses the complete Mac development directory copied into the existing GitHub Desktop-managed repository, followed by review, commit, and push through GitHub Desktop.

## Installation and controlled upgrade

Home Assistant application repository:

[https://github.com/diamented/thread_route_guard](https://github.com/diamented/thread_route_guard)

Do not run two active Route Guard instances concurrently.

Before upgrading to v0.1.6:

1. Confirm the completed Debian lab qualification record.
2. Confirm successful GitHub Actions execution and publication of the correct v0.1.6 images.
3. Preserve the working v0.1.5 installation, options, and persistent journal for rollback.
4. Record the current RA-learned IPv6 route and protocol-197 route state.
5. Schedule a controlled HAOS maintenance window.
6. Stop the existing Route Guard instance before starting v0.1.6.
7. Begin v0.1.6 acceptance in dry-run mode.
8. Confirm multipath and single-hop discovery, REST behavior, and absence of unexpected route mutations.
9. Obtain explicit approval before enabling active routing.
10. Validate controlled failure, recovery, journal reconciliation, and shutdown cleanup.

The existing Home Assistant OTBR integrations continue using their working IPv4 REST endpoints.

Route Guard can use scoped IPv6 REST connections to the OTBRs. No changes to the completed OTBR REST or firewall infrastructure are required solely for this candidate.

## Rollback

If v0.1.6 fails controlled HAOS acceptance:

1. Stop v0.1.6.
2. Inspect its journal and protocol-197 routes.
3. Verify cleanup of routes the application owns.
4. Preserve unresolved route or journal state for investigation.
5. Do not blindly delete protocol-197 routes.
6. Restore the preserved v0.1.5 application and configuration.
7. Reconcile journal state using the established recovery procedure if necessary.
8. Start only one Route Guard instance.
9. Confirm the RA route, Matter connectivity, and both existing IPv4 Home Assistant OTBR integrations.

Do not declare v0.1.6 production-qualified until dry-run and active-mode HAOS acceptance have passed.

## Documentation

- thread_route_guard/DOCS.md
- thread_route_guard/CHANGELOG.md
- [Qualification and rollback](QUALIFICATION.md)

## Source and license

The routing implementation is based on the original MIT-licensed Thread Route Guard project by Stephan Kohls.

See [LICENSE](LICENSE) for the applicable license.

This hardened fork remains experimental and is not an official upstream release.