# Thread Route Guard (hardened test fork)

Experimental fork of [skohls/thread_route_guard](https://github.com/skohls/thread_route_guard).
Not an upstream release and not yet qualified for production active routing.

This repository intentionally retains the upstream `thread_route_guard/` directory.
It contains exactly one Home Assistant Home Assistant app with slug
`thread_route_guard_hardened` and version `0.1.3`.

## Install (only after GitHub Actions builds and publishes both architecture images)

Add `https://github.com/diamented/thread_route_guard` under Home Assistant
Settings > Apps > Add App Repository.

**Do not install or run this test app concurrently with the existing local app.**
Plan a controlled one-instance cutover after verifying the published images.
Before starting, configure the production prefix filter and verify `dry_run: true`.
The published default prefix filter is empty to avoid embedding a private OMR
prefix in the public repository; an empty filter watches all eligible RA routes.

The `image` key points to `ghcr.io/diamented/{arch}-addon-thread_route_guard_hardened`.
The workflow keeps `APP: thread_route_guard` because that is the source folder.

## Source and license

The routing implementation is based on the original MIT-licensed project by
Stephan Kohls. See [LICENSE](LICENSE). This fork contains the previously
lab-tested hardening changes; app image publication and installation
must be verified separately.

### v0.1.2 release candidate

The app uses a write-ahead journal in its private persistent `/data` volume when
`dry_run: false`. It does not modify Supervisor's `/data/options.json`.
Protocol 197 and the app slug remain unchanged. Explicit `prefixes` are required
for active routing. This candidate remains experimental until HAOS qualification.

Tests: `python3 -m unittest discover -s tests -p 'test_*.py'`.
Isolated root-only Linux tests are in `tests/lab/`; run them only on a disposable VM.

### v0.1.4 candidate (not deployed)

N-next-hop uncertainty handling and multi-hop regression tests. Production v0.1.3 remains the known-good version until isolated kernel/SIGKILL qualification and controlled upgrade.
