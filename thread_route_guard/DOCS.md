# Thread Route Guard

Thread Route Guard keeps Matter-over-Thread devices reachable from Home Assistant OS (HAOS) when one or more OpenThread Border Routers (OTBRs) become unavailable.

This documentation covers the hardened fork through **v0.1.6**.

- **v0.1.6:** Debian lab-qualified development candidate. HAOS acceptance pending.
- **v0.1.5:** Previously qualified and deployed operational version. Retained for rollback.
- **v0.1.4:** Earlier qualified production baseline.

The hardened fork is experimental and is not an official upstream release.

## The problem

Thread border routers advertise routes to their Thread network's Off-Mesh-Routable (OMR) prefix on the infrastructure LAN using Router Advertisement (RA) Route Information Options.

When multiple border routers advertise the same OMR prefix, NetworkManager on HAOS can install an IPv6 multipath route.

For example:

```text
fd98:3f8a:845e:1::/64 proto ra metric 105
    nexthop via fe80::9afe:54ff:fe6b:bf79 dev enp6s18 weight 1
    nexthop via fe80::9afe:54ff:fe6b:c588 dev enp6s18 weight 1
```

If a border router disappears without withdrawing its advertisement, its next hop can remain in the RA-learned route until the advertised lifetime expires.

An advertised lifetime of 1800 seconds can leave a stale route for up to 30 minutes.

During that interval, Linux may continue selecting an unreachable next hop for some IPv6 traffic, causing intermittent Matter connectivity failures even when another border router remains operational.

Restarting Matter Server does not correct the underlying stale route selection.

NetworkManager can also restore manually deleted RA-learned routes from cached advertisements.

### The v0.1.6 single-next-hop problem

During controlled testing of an OTBR-B reboot, NetworkManager changed the watched OMR route from a metric-105 multipath route to a metric-100 route containing only OTBR-M.

The earlier Route Guard implementation required multiple advertised next hops before considering an RA route eligible for monitoring.

Consequently, it could stop monitoring the prefix during this transition, even though a valid RA-learned route and next hop still existed.

Version 0.1.6 corrects that discovery limitation.

## What Thread Route Guard does

Route Guard monitors eligible RA-learned IPv6 routes and probes their advertised next hops.

When an advertised next hop is confirmed unhealthy and another is confirmed healthy, it can install a temporary lower-metric IPv6 route containing only the confirmed healthy next hops.

This override takes precedence over NetworkManager's RA route.

When the original advertised next hops recover, or an override is no longer justified, Route Guard reconciles and removes its owned override subject to health and ownership safeguards.

Route Guard:

- Does not modify or delete NetworkManager's RA-learned routes.
- Uses routing protocol **197** for its own routes.
- Maintains a persistent write-ahead ownership journal.
- Does not adopt or delete routes whose ownership cannot be established.
- Supports dynamically discovered next hops without a manually maintained router inventory.

## Route discovery

Version 0.1.6 recognizes eligible routes with one or more advertised next hops.

Eligible routes must be:

- IPv6 routes learned from Router Advertisements.
- Non-default routes.
- Within the configured prefix filter.
- Associated with a valid outgoing interface and advertised next hop.

The outgoing interface is discovered from the route itself.

No static router-to-next-hop mapping is required.

### Multiple advertised next hops

When two or more next hops are advertised, Route Guard monitors the discovered candidates independently.

It applies the existing health, hysteresis, route-selection, and ownership policies.

The architecture supports additional border routers without requiring manual mappings.

### One advertised next hop

A valid single-next-hop RA route remains eligible for monitoring.

Route Guard continues health observations and tracks route transitions even when NetworkManager no longer represents the prefix as a multipath route.

One advertised next hop does not automatically mean that next hop is healthy.

If there is no confirmed healthy alternative, Route Guard cannot create a safe alternate path.

It must not invent a next hop or assume recovery.

### No advertised next hops

If no eligible advertised next hop remains:

- The missing route state is treated as a degraded condition.
- Route Guard must not invent a replacement gateway.
- It must not infer that a previously unhealthy router has recovered.
- Any existing journal-owned route state remains subject to ownership and reconciliation safeguards.

Loss of RA information does not authorize deletion of unrelated routes.

### Route transition example

The following transition was included in v0.1.6 Stage 5 kernel qualification:

| Stage | Kernel route state | Expected monitoring |
| --- | --- | --- |
| Normal | Metric-105 RA multipath, OTBR-B and OTBR-M | Monitor both |
| OTBR-B unavailable | Metric-100 RA single-hop, OTBR-M | Continue monitoring OTBR-M |
| No eligible advertised next hop | No usable RA candidate | Report degraded state; invent no route |
| OTBR-B returns | Multipath advertisement restored | Rediscover and monitor both |

Recovery remains subject to the configured hysteresis and route ownership rules.

## Route metrics

NetworkManager determines the metric of the RA-learned route.

Route Guard's override uses a metric one below the watched route's metric.

For example:

```text
NetworkManager RA route: metric 105
Route Guard override:    metric 104
```

A lower metric causes the Route Guard override to take precedence.

For a watched metric-100 route, the corresponding one-below metric would be 99 if an override were justified and safe.

This does not mean Route Guard automatically installs an override for every single-next-hop route.

Before a mutation, Route Guard must verify:

- The health evidence justifies the action.
- A confirmed healthy next hop exists.
- The proposed route does not conflict with unrelated routes.
- Existing route ownership can be established.
- The action remains within the configured prefix filter.

## Route ownership

All Route Guard-managed routes use routing protocol 197.

Inspect them on the HAOS host with:

```bash
ip -6 route show proto 197
```

In active mode, the persistent write-ahead journal is stored at:

```text
/data/route_guard_state.json
```

The journal records intended route mutations before kernel changes.

After a mutation, Route Guard verifies kernel state and commits the corresponding journal record.

On restart, the application reconciles journal records with actual kernel routes.

It must not adopt, replace, or delete routes whose ownership cannot be established.

The journal is separate from the Supervisor-managed configuration file:

```text
/data/options.json
```

Dry-run mode does not modify kernel routes or write the ownership journal.

## Health probing

### Neighbor Solicitation

The original health mechanism uses IPv6 Neighbor Solicitation through `ndisc6`.

A successful response indicates neighbor-level reachability, not necessarily successful end-to-end Thread forwarding.

| `ndisc6` result | Interpretation |
| --- | --- |
| Exit code 0 | Healthy observation |
| Exit code 2 | Failed observation |
| Exit code 1 | Indeterminate execution error |
| Timeout | Indeterminate |
| Invocation failure | Indeterminate |
| Unexpected exit code | Indeterminate |

Indeterminate results do not establish health or failure.

They reset pending contrary-state timing rather than forcing an unjustified state transition.

This behavior is preserved in v0.1.6.

### Optional OTBR REST probing

Introduced in v0.1.5 and retained in v0.1.6, REST probing is disabled by default.

With REST disabled, Route Guard uses Neighbor Solicitation-only health assessment.

When REST probing is enabled:

1. Discover the next hop from the watched RA route.
2. Perform Neighbor Solicitation against that next hop.
3. If NS succeeds, establish a scoped IPv6 TCP connection using the route's outgoing interface.
4. Request the OTBR `/node/state` endpoint.
5. Classify the returned Thread attachment role.
6. Apply the existing failure and recovery hysteresis.

No manually configured IPv4 addresses, DNS lookups, or router-to-next-hop mappings are needed.

### REST health classification

| REST result | Health observation |
| --- | --- |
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

A successful Neighbor Solicitation followed by a failed REST request is a failed health observation.

A failed Neighbor Solicitation does not require a REST request.

An indeterminate Neighbor Solicitation result remains indeterminate rather than becoming a REST failure.

A REST failure does not immediately trigger route replacement. The existing hysteresis applies.

### REST limitations

REST `/node/state` reports Thread attachment state.

It does not independently establish successful forwarding to every Matter-over-Thread device.

All watched OTBRs must support and permit REST requests when REST probing is enabled.

A firewall, REST listener, or shared connectivity failure may cause otherwise operational border routers to be classified unhealthy.

If no confirmed healthy alternative remains, Route Guard cannot select a safe replacement.

Operators should disable REST probing if the REST infrastructure cannot be relied upon.

## Failure and recovery hysteresis

Default timing:

| Parameter | Default |
| --- | --- |
| Probe interval | 5 seconds |
| Failure threshold | 30 seconds |
| Recovery threshold | 60 seconds |

Health is tracked independently for each advertised next hop.

Sustained failed observations are required before declaring a next hop dead.

Sustained successful observations are required before declaring recovery.

Indeterminate observations reset pending contrary-state timing.

Unhealthy next hops continue to be probed while advertised so recovered routers can rejoin automatically.

## Unknown health and N-next-hop safety

Newly discovered next hops begin with unknown health.

Route Guard does not assume an unknown next hop is healthy.

If advertised next-hop health is unresolved, the application must not make an unjustified new route-selection decision.

An existing journal-owned override is preserved when required by ownership and health uncertainty safeguards.

This policy prevents uncertain observations from causing unsafe route changes.

It cannot guarantee connectivity when all available paths are unavailable or indeterminate.

The same principles apply whether one, two, or more next hops are advertised.

## Configuration

The Home Assistant app Configuration tab exposes:

| Option | Default | Description |
| --- | --- | --- |
| `prefixes` | `[]` | IPv6 prefixes to monitor |
| `probe_interval` | `5` | Seconds between health checks |
| `dead_after` | `30` | Failed-observation duration before declaring a next hop dead |
| `healthy_after` | `60` | Successful-observation duration before declaring recovery |
| `dry_run` | `true` | Log proposed route changes without changing kernel routes |
| `log_level` | `info` | Logging verbosity |
| `rest_probe_enabled` | `false` | Enable optional REST health probing |
| `rest_port` | `8081` | OTBR REST TCP port |
| `rest_timeout` | `3` | REST request timeout in seconds |

### Prefix filtering

The `prefixes` option restricts which RA-learned routes Route Guard may manage.

An empty list allows dry-run observation of eligible routes.

Active routing requires an explicit nonempty prefix list.

For the current HomeOps installation:

```yaml
prefixes:
  - fd98:3f8a:845e:1::/64
```

This is an environment-specific value, not a published default.

### Dry-run mode

With `dry_run: true`:

- Route Guard discovers eligible RA routes.
- It probes next-hop health.
- It logs proposed routing decisions.
- It does not add, replace, or delete kernel routes.
- It does not write the ownership journal.

Dry-run is required for initial v0.1.6 HAOS acceptance.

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

This uses Neighbor Solicitation-only health probing.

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

REST is enabled for observation while route mutation remains disabled.

Do not enable active routing until controlled acceptance and explicit approval.

## Current HomeOps environment

| Component | Value |
| --- | --- |
| HAOS IPv4 | `10.1.10.30` |
| HAOS network interface | `enp6s18` |
| Thread OMR prefix | `fd98:3f8a:845e:1::/64` |
| OTBR-B IPv4 | `10.1.10.31` |
| OTBR-M IPv4 | `10.1.10.32` |
| OTBR-B IPv6 next hop | `fe80::9afe:54ff:fe6b:c588` |
| OTBR-M IPv6 next hop | `fe80::9afe:54ff:fe6b:bf79` |
| OTBR REST port | `8081` |
| Previous operational Route Guard | `0.1.5` |
| Current development candidate | `0.1.6` |

Both OTBR appliances have completed their dual-stack REST and firewall configuration.

Their REST endpoints have been verified from HAOS.

The Home Assistant OTBR integrations use IPv4 REST endpoints.

Route Guard uses dynamically discovered IPv6 next hops and does not depend on the specific addresses in this table.

No changes to the completed OTBR REST or firewall infrastructure are required solely for the v0.1.6 candidate.

## Permissions

The Home Assistant app operates in the host network namespace using `host_network`.

It requires `NET_ADMIN` for active IPv6 route management.

It does not require unrestricted privileged mode or Docker API access.

## Supported installations

- **Home Assistant OS:** Target platform, `amd64` and `aarch64`.
- **Home Assistant Supervised:** Potentially compatible, but not independently qualified.
- **Home Assistant Container/Core:** Home Assistant apps are not available in these installation types.

Version 0.1.6 requires controlled HAOS acceptance before production use.

## Operational inspection

Run these commands on the HAOS host, not on the OTBR Raspberry Pis.

Show Route Guard-owned routes:

```bash
ip -6 route show proto 197
```

Inspect the selected route to a specific Matter device, replacing the address with the actual device IPv6 address:

```bash
ip -6 route get <device-ipv6-address>
```

Inspect IPv6 neighbor state:

```bash
ip -6 neigh show dev enp6s18
```

Inspect RA-learned routes:

```bash
ip -6 route show proto ra
```

During v0.1.6 dry-run acceptance, the new application must not add or remove protocol-197 routes.

Existing production-owned routes must be accounted for before a controlled cutover.

## v0.1.6 qualification

### Completed Debian lab qualification

| Qualification | Result |
| --- | --- |
| Python unit tests | 42/42 passed |
| Existing isolated kernel tests | 17/17 passed |
| Stage 5 single-hop kernel checks | 10/10 passed |
| Kernel checks total | 27/27 passed |
| Test namespace cleanup | Completed |

Stage 5 exercised:

- Metric-105 RA multipath discovery.
- Journal-owned protocol-197 override handling.
- Metric-100 single-next-hop discovery.
- Multipath-to-single-hop transitions.
- Missing advertised next-hop handling.
- No invented replacement routes.
- Ownership journal cleanup.
- Recovery and restored multipath monitoring.

The existing kernel suite covers earlier route ownership, interruption, and reconciliation behavior.

These results establish Debian lab qualification only.

### Remaining acceptance

Before v0.1.6 is considered production-qualified:

1. Confirm that the app manifest advertises version `0.1.6`.
2. Confirm successful GitHub Actions validation.
3. Verify published images for both supported architectures.
4. Preserve v0.1.5 configuration and persistent journal for rollback.
5. Record the current RA and protocol-197 routes.
6. Start controlled HAOS acceptance in dry-run mode.
7. Verify correct monitoring of multiple and single advertised next hops.
8. Verify REST health observations and degraded-state logging.
9. Confirm no unintended kernel route mutations in dry-run mode.
10. Obtain explicit approval before active-mode acceptance.
11. Validate controlled failover, recovery, journal reconciliation, and shutdown cleanup.
12. Confirm Matter connectivity and the existing Home Assistant OTBR integrations.

The full staged qualification and rollback procedure is maintained in the repository root `QUALIFICATION.md`.

Do not run isolated kernel namespace tests on HAOS or the production OTBR Raspberry Pi hosts.

## Rollback

If v0.1.6 fails controlled acceptance:

1. Stop v0.1.6.
2. Inspect the persistent journal and protocol-197 route state.
3. Verify cleanup of routes the application owns.
4. Preserve ambiguous or unresolved state for investigation.
5. Do not blindly delete protocol-197 routes.
6. Restore the preserved v0.1.5 application and configuration.
7. Reconcile journal state using the established recovery procedure if needed.
8. Start only one Route Guard instance.
9. Verify the RA-learned OMR route, Matter connectivity, and both IPv4 Home Assistant OTBR integrations.

Do not treat GitHub publication or Debian lab qualification as HAOS production acceptance.

## Background

- [OpenThread route lifetime discussion](https://github.com/openthread/openthread/issues/13656)
- OpenThread border routing active-check configuration:
  `OPENTHREAD_CONFIG_BORDER_ROUTING_ROUTER_ACTIVE_CHECK_TIMEOUT`

## Source and license

Thread Route Guard is based on the original MIT-licensed project by Stephan Kohls.

This hardened fork is experimental and is not an official upstream release.

See the repository `LICENSE` file.