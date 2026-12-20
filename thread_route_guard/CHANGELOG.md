# Changelog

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
