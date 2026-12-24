# Changelog

## 0.1.5 (development candidate, not deployed)

- Add optional OpenThread Border Router REST health probing.
- Expose `rest_probe_enabled`, `rest_port`, and `rest_timeout`
  in the Home Assistant app Configuration tab.
- Disable REST probing by default to preserve v0.1.4
  Neighbor Solicitation-only behavior.
- Dynamically discover all watched IPv6 next hops from
  RA-learned multipath routes.
- Use the route's outgoing interface for scoped IPv6 REST
  connections to `/node/state`.
- Avoid manually maintained IPv4 addresses, DNS lookups,
  and router-to-next-hop mappings.
- Recognize Thread roles `router`, `leader`, and `child`
  as attached and healthy.
- Classify non-attached roles, HTTP errors, malformed
  responses, connection failures, and REST timeouts
  as failed health observations.
- Preserve indeterminate Neighbor Solicitation handling.
- Retain the existing 30-second failure and 60-second
  recovery hysteresis.
- Continue probing unhealthy advertised next hops so
  recovered border routers can rejoin automatically.
- Preserve dynamic N-next-hop routing support.
- Preserve routing protocol 197, route metric policy,
  persistent ownership journal, and route cleanup logic.
- Add REST health, compatibility, failure/recovery,
  and dynamic next-hop regression tests.
- Correct startup logging to report whether REST
  probing is enabled or disabled.
- Correct Home Assistant translation YAML nesting
  for the REST configuration options.
- Align README and operational documentation with
  the v0.1.5 configuration and qualification process.
- Require Debian lab, isolated kernel, SIGKILL,
  multi-next-hop, GitHub CI, and controlled HAOS
  qualification before production deployment.

## 0.1.4 (production baseline)

- Preserve journal-owned overrides when a watched
  next hop has unknown health.
- Do not infer recovery from missing health evidence.
- Add three- and four-next-hop route transition
  regression tests.
- Add interrupted-replacement regression tests.
- Preserve routing protocol 197.
- Preserve route metric policy, image naming,
  and GitHub Actions workflow behavior.
- Preserve existing Neighbor Solicitation probing.
- Qualified for the current HomeOps production
  deployment through controlled live failover,
  recovery, journal cleanup, and graceful shutdown.
- Remains the known-good production rollback baseline
  until v0.1.5 completes qualification.

## 0.1.3 (experimental probe classification correction)

- Correct `ndisc6` exit status handling:
  - Exit 0: neighbor responded, healthy probe.
  - Exit 2: no response after retries, failed probe.
  - Exit 1: execution error, indeterminate probe.
  - Unexpected exit codes and execution timeouts
    remain indeterminate.
- Preserve the existing 30-second failure and
  60-second recovery hysteresis.
- Add nine regression tests covering probe exit
  codes, errors, timeouts, failure detection,
  and recovery.
- Preserve the write-ahead ownership journal
  and crash-recovery behavior.
- No changes to protocol 197, route metrics,
  app slug, image naming, or GitHub Actions workflow.
- Keep dry-run enabled by default pending qualification.

## 0.1.2 (experimental release candidate)

- Add durable write-ahead route ownership journal
  under the app's existing `/data` volume.
- Record intent before route addition, replacement,
  or deletion.
- Verify kernel state before committing journal records.
- Recover interrupted operations and discard stale
  ownership when kernel routes disappear after reboot.
- Restrict active route changes to configured prefixes
  and journal-owned protocol-197 routes.
- Preserve conflicting routes and routes with missing RA.
- Fail closed on ambiguous ownership.
- Start next-hop health as unknown.
- Validate configuration at startup.
- Add automated journal regression tests and isolated
  kernel/SIGKILL test harnesses.
- Preserve protocol 197, default dry-run mode,
  image naming, and app slug.

## 0.1.1 (experimental fork)

- Treat probe timeout, invocation failure, and
  unexpected `ndisc6` exit status as indeterminate.
- Reset pending contrary-state timer for
  indeterminate probes.
- Exit nonzero if graceful cleanup fails.
- Default to dry-run in this experimental app release.

## 0.1.0

- Original upstream release.