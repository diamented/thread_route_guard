# Thread Route Guard

Thread Route Guard keeps Matter-over-Thread devices reachable from
Home Assistant OS when one or more OpenThread Border Routers become
unavailable.

This documentation covers the hardened fork through the v0.1.5
development candidate.

Version 0.1.4 remains the production baseline. Version 0.1.5
has not yet completed qualification or been deployed.

## The problem

Every Thread border router announces the route to its Thread network
(the OMR prefix) to the LAN in a Router Advertisement (RA) Route
Information Option.

With two or more border routers, NetworkManager on the Home Assistant
OS host can install one IPv6 route with several next hops:

```text
fd98:3f8a:845e:1::/64 proto ra metric 105
    nexthop via fe80::9afe:54ff:fe6b:bf79 dev enp6s18 weight 1
    nexthop via fe80::9afe:54ff:fe6b:c588 dev enp6s18 weight 1
```

The example above represents the existing HomeOps environment.

When a border router disappears without withdrawing its route,
its next hop can remain in the RA-learned route until the
announced lifetime expires.

OpenThread commonly announces a route lifetime of 1800 seconds,
so the stale route may remain for up to 30 minutes.

During this period, the kernel can continue selecting the
unreachable next hop for some IPv6 flows.

Matter devices reached through that next hop can become
temporarily unreachable, even though another Thread border
router remains operational.

Restarting Matter Server does not correct the underlying
stale IPv6 next-hop selection.

The Linux kernel can detect failed neighbors, but its
multipath behavior depends on IPv6 forwarding configuration.
Home Assistant OS operates with forwarding enabled.

NetworkManager may also restore manually deleted next hops
from its cached Router Advertisements.

## What Thread Route Guard does

Thread Route Guard monitors the RA-learned IPv6 multipath
routes and probes their advertised next hops.

When at least one next hop is confirmed unhealthy and
another is confirmed healthy, it installs a temporary
lower-metric route containing only confirmed healthy next hops.

This route takes precedence over NetworkManager's
RA-learned multipath route.

When all advertised next hops recover, Route Guard removes
its temporary override.

It also removes an override when the RA route no longer
requires it, subject to its route ownership and health
uncertainty safeguards.

Route Guard does not modify or delete NetworkManager's
RA-learned routes.

Its own routes use routing protocol number 197.

## Route discovery

Route Guard discovers watched routes automatically.

Eligible routes are:

- IPv6 routes learned from Router Advertisements
- Routes with at least two next hops
- Non-default routes
- Routes matching the configured prefix filter

The outgoing interface is obtained from the route.

No manually maintained router-to-next-hop mapping is required.

The design supports two, three, four, or more discovered
next hops, subject to successful qualification.

## Route metrics

NetworkManager assigns metrics to its RA-learned routes.

Route Guard installs its temporary override with a metric
one below the watched multipath route's metric.

For example:

```text
NetworkManager RA route: metric 105
Route Guard override:    metric 104
```

The lower metric makes the Route Guard route preferred.

Before installing an override, Route Guard checks for
conflicting routes using the proposed metric.

It must not overwrite unrelated routes.

## Route ownership

All Route Guard-managed routes use routing protocol 197.

Inspect them with:

```sh
ip -6 route show proto 197
```

The application also maintains a persistent write-ahead
ownership journal in active mode:

```text
/data/route_guard_state.json
```

The journal records intended route mutations before
changing kernel routes.

After a mutation, Route Guard verifies kernel state
and commits the journal record.

On restart, it reconciles journal records against
actual kernel routes.

The application must not adopt, replace, or delete
routes whose ownership cannot be established.

The journal is separate from:

```text
/data/options.json
```

which is managed by the Home Assistant Supervisor.

## Health probing

### Neighbor Solicitation

The original health mechanism uses IPv6 Neighbor
Solicitation through `ndisc6`.

A successful response indicates that the next hop
is reachable at the IPv6 neighbor-discovery level.

The following probe outcomes are recognized:

| ndisc6 result | Interpretation |
|---|---|
| Exit code 0 | Healthy observation |
| Exit code 2 | Failed observation |
| Exit code 1 | Indeterminate execution error |
| Timeout | Indeterminate |
| Invocation failure | Indeterminate |
| Unexpected exit code | Indeterminate |

Indeterminate results do not establish that a router
is healthy or dead.

They reset the pending contrary-state timing interval.

This behavior is preserved from v0.1.4.

### Optional OTBR REST probing in v0.1.5

Version 0.1.5 introduces optional REST-based Thread
attachment health probing.

REST probing is disabled by default.

When disabled, Route Guard uses only Neighbor Solicitation,
retaining the v0.1.4 health assessment behavior.

When enabled, Route Guard performs:

1. Dynamic discovery of the next hop from the watched RA route.
2. Neighbor Solicitation against that next hop.
3. If NS succeeds, a scoped IPv6 TCP connection to the
   discovered next hop.
4. An HTTP GET request to `/node/state`.
5. Classification of the returned Thread role.

The REST request uses the outgoing interface associated
with the discovered RA next hop.

For IPv6 link-local addresses, the socket interface scope
is determined dynamically.

No static IPv4 addresses, DNS lookups, manually configured
router inventories, or escaped IPv6 URL zone identifiers
are required.

### REST health classification

| REST result | Health observation |
|---|---|
| `router` | Healthy |
| `leader` | Healthy |
| `child` | Healthy |
| `detached` | Failed |
| `disabled` | Failed |
| Other non-attached role | Failed |
| HTTP error | Failed |
| Connection refused | Failed |
| Connection timeout | Failed |
| Malformed response | Failed |
| Unavailable REST endpoint | Failed |

A successful Neighbor Solicitation followed by a failed
REST request is classified as a failed health observation.

A failed Neighbor Solicitation does not require a REST request.

An indeterminate Neighbor Solicitation result remains
indeterminate rather than being treated as a REST failure.

REST failure is not an instantaneous route failure.
The existing hysteresis timers still apply.

### REST limitations

REST `/node/state` provides a Thread attachment signal.

It does not independently prove successful end-to-end
forwarding to every Matter-over-Thread device.

When REST probing is enabled, all watched OTBR next hops
must support and permit the configured REST requests.

If REST is unavailable or blocked, the next hop can be
classified as unhealthy after the failure hysteresis.

A shared REST outage could cause all next hops to be
classified unhealthy.

In that situation, Route Guard cannot select a confirmed
healthy alternative and leaves the original NetworkManager
route in control, subject to existing journal-owned
override reconciliation.

Operators should disable REST probing if the REST service
cannot be relied upon.

## Failure and recovery hysteresis

Route Guard tracks health independently for every
advertised next hop.

Default timing:

- Probe interval: 5 seconds
- Failure threshold: 30 seconds
- Recovery threshold: 60 seconds

A next hop must produce sustained failed observations
before being classified as dead.

A dead next hop must produce sustained successful
observations before being classified as recovered.

Indeterminate observations reset pending contrary-state
timing.

Unhealthy next hops continue to be probed while they
remain advertised by the watched RA route.

This allows a recovered border router to rejoin
the preferred route automatically.

## Unknown health and N-next-hop safety

A newly discovered next hop begins with unknown health.

Route Guard does not assume an unknown next hop is healthy.

If any advertised next hop has unknown health, the
application makes no new route-selection decision for
that watched prefix.

An existing journal-owned override is preserved until
the required health information is established.

This conservative policy prevents uncertain observations
from causing an unjustified route change.

It does not guarantee that an already selected next hop
remains reachable during a prolonged indeterminate state.

The N-next-hop behavior requires isolated qualification
before v0.1.5 deployment.

## Configuration

The Home Assistant app Configuration tab provides:

| Option | Default | Description |
|---|---|---|
| `prefixes` | `[]` | List of IPv6 prefixes to monitor |
| `probe_interval` | `5` | Seconds between health checks |
| `dead_after` | `30` | Seconds of failed observations before declaring a next hop dead |
| `healthy_after` | `60` | Seconds of successful observations before declaring recovery |
| `dry_run` | `true` | Log proposed route changes without modifying kernel routes |
| `log_level` | `info` | Logging verbosity |
| `rest_probe_enabled` | `false` | Enable optional REST health probing |
| `rest_port` | `8081` | TCP port for the OTBR REST endpoint |
| `rest_timeout` | `3` | REST request timeout in seconds |

### Prefix filtering

The `prefixes` option restricts which RA-learned routes
Route Guard is permitted to manage.

An empty list allows observation of all eligible RA
multipath routes in dry-run mode.

Active routing requires an explicit nonempty prefix list.

For the current HomeOps installation:

```yaml
prefixes:
  - fd98:3f8a:845e:1::/64
```

This is an environment-specific value, not a published
default for other installations.

### Dry-run mode

Dry-run is enabled by default in the hardened test fork.

When `dry_run: true`:

- Route Guard discovers eligible routes.
- It probes next-hop health.
- It logs proposed routing decisions.
- It does not add, replace, or delete kernel routes.
- It does not write the ownership journal.

Dry-run is required for initial v0.1.5 HAOS qualification.

### REST disabled configuration

```yaml
prefixes:
  - fd98:3f8a:845e:1::/64
probe_interval: 5
dead_after: 30
healthy_after: 60
dry_run: true
log_level: info
rest_probe_enabled: false
rest_port: 8081
rest_timeout: 3
```

This retains Neighbor Solicitation-only health probing.

### REST enabled qualification configuration

```yaml
prefixes:
  - fd98:3f8a:845e:1::/64
probe_interval: 5
dead_after: 30
healthy_after: 60
dry_run: true
log_level: debug
rest_probe_enabled: true
rest_port: 8081
rest_timeout: 3
```

REST is enabled for observation, but routing changes
remain disabled.

Do not change to active routing until qualification
has passed and explicit approval has been given.

## Current HomeOps environment

The existing HomeOps deployment includes:

| Component | Value |
|---|---|
| Home Assistant OS IPv4 | `10.1.10.30` |
| HAOS network interface | `enp6s18` |
| Thread OMR prefix | `fd98:3f8a:845e:1::/64` |
| OTBR-B IPv4 | `10.1.10.31` |
| OTBR-M IPv4 | `10.1.10.32` |
| OTBR-B IPv6 next hop | `fe80::9afe:54ff:fe6b:c588` |
| OTBR-M IPv6 next hop | `fe80::9afe:54ff:fe6b:bf79` |
| OTBR REST port | `8081` |
| Production Route Guard | `0.1.4` |
| Development candidate | `0.1.5` |

Both OTBR appliances have completed their dual-stack
REST and firewall configuration.

Their REST endpoints have been verified from HAOS.

The Home Assistant OTBR integrations use IPv4.

Route Guard v0.1.5 must not require changes to that
completed REST/firewall architecture.

The REST implementation must continue to discover
next hops dynamically from the RA route, rather than
depending on the specific addresses shown above.

## Permissions

The Home Assistant app operates in the host network
namespace using `host_network`.

It requires `NET_ADMIN` for active IPv6 route management.

It does not require full privileged access or the
Docker API.

## Supported installations

- Home Assistant OS: target platform, amd64 and aarch64
- Home Assistant Supervised: potentially compatible,
  but not qualified
- Home Assistant Container/Core: Home Assistant apps
  are not available in those installation types

The hardened v0.1.5 candidate requires independent
qualification before production use.

## Operational inspection

Show Route Guard-owned routes:

```sh
ip -6 route show proto 197
```

Inspect the selected route to a Matter device:

```sh
ip -6 route get <device-ipv6-address>
```

Inspect IPv6 neighbor state:

```sh
ip -6 neigh show dev enp6s18
```

Inspect RA-learned routes:

```sh
ip -6 route show proto ra
```

During dry-run qualification, Route Guard must not
add or remove protocol-197 routes.

Existing production-owned routes must be accounted
for before the controlled cutover.

## Qualification and rollback

The required qualification sequence is:

1. Python unit and regression tests on the Debian lab VM.
2. Isolated real-kernel namespace tests.
3. Interrupted-replacement and SIGKILL recovery tests.
4. Three- and four-next-hop route tests.
5. GitHub pull-request lint, test, and build validation.
6. Verification of both architecture images.
7. Controlled HAOS dry-run testing.
8. Explicit approval before active routing.
9. Controlled failover and recovery acceptance.
10. Verification of the v0.1.4 rollback path.

The detailed procedure is in the repository root:

`QUALIFICATION.md`

Production v0.1.4 remains the known-good baseline
until v0.1.5 completes acceptance.

Do not run the isolated namespace tests on HAOS
or the OTBR Raspberry Pi hosts.

## Background

- OpenThread route lifetime discussion:
  https://github.com/openthread/openthread/issues/13656
- OpenThread border routing active-check behavior:
  `OPENTHREAD_CONFIG_BORDER_ROUTING_ROUTER_ACTIVE_CHECK_TIMEOUT`

## Source and license

Thread Route Guard is based on the original MIT-licensed
project by Stephan Kohls.

This hardened fork is experimental and is not an
official upstream release.

See the repository LICENSE file.