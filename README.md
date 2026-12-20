# Thread Route Guard (hardened test fork)

Experimental fork of [skohls/thread_route_guard](https://github.com/skohls/thread_route_guard).
Not an upstream release and not yet qualified for production active routing.

This repository intentionally retains the upstream `thread_route_guard/` directory.
It contains exactly one Home Assistant Marketplace app with slug
`thread_route_guard_hardened` and version `0.1.1`.

## Install (only after GitHub Actions builds and publishes both architecture images)

Add `https://github.com/diamented/thread_route_guard` under Home Assistant
Settings > Apps > Marketplace > Repositories.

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
lab-tested hardening changes; Marketplace image publication and installation
must be verified separately.
