# Changelog

## 0.1.4 (experimental N-next-hop safety candidate)
- Preserve journal-owned overrides when a watched next hop has unknown health; do not infer recovery from missing evidence.
- Add three- and four-next-hop route transition and interrupted-replacement regression tests.
- No changes to routing protocol, metric policy, image naming, or builder workflow.
- Requires isolated real-kernel and SIGKILL multi-hop qualification before deployment.

## 0.1.3 (experimental probe classification correction)
- Correct ndisc6 exit status handling:
  - Exit 0: neighbor responded, healthy probe.
  - Exit 2: no response after retries, failed probe.
  - Exit 1: execution error, indeterminate probe.
  - Unexpected exit codes and execution timeouts remain indeterminate.
- Preserve the existing 30-second failure and 60-second recovery hysteresis.
- Add nine regression tests covering probe exit codes, errors, timeouts, failure detection, and recovery.
- Preserve the write-ahead ownership journal and crash-recovery behavior.
- No changes to protocol 197, route metrics, app slug, image naming, or GitHub Actions workflow.
- Keep dry-run enabled by default pending Stage 4 qualification.

## 0.1.2 (experimental release candidate)
- Add durable write-ahead route ownership journal under the app's existing `/data` volume.
- Record intent before route addition, replacement, or deletion; verify kernel state before committing.
- Recover interrupted operations and discard stale ownership when kernel routes disappear after reboot.
- Restrict active route changes to configured prefixes and journal-owned protocol-197 routes.
- Preserve conflicting routes and routes with missing RA; fail closed on ambiguous ownership.
- Start next-hop health as unknown and validate configuration at startup.
- Add automated journal regression tests and isolated kernel/SIGKILL test harnesses.
- Preserve protocol 197, default dry-run mode, image naming, and app slug.

## 0.1.1 (experimental fork)
- Treat probe timeout, invocation failure and unexpected ndisc6 exit status as indeterminate.
- Reset pending contrary-state timer for indeterminate probes.
- Exit nonzero if graceful cleanup fails.
- Default to dry-run in this experimental app release.

## 0.1.0
- Original upstream release.