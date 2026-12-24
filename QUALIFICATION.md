# v0.1.5 controlled qualification and rollback

No deployment or publication is authorized by this document.

## Debian lab VM (first)

Extract repository and run from its root:

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m compileall -q thread_route_guard/rootfs/usr/bin tests
sudo ip netns list
```

The named namespace inventory must be empty before isolated tests.
The lab tests require `iproute2` and root on a disposable Debian VM:

```sh
sudo python3 tests/lab/stage2c.py
sudo python3 tests/lab/stage2d_sigkill.py
sudo python3 tests/lab/stage4_multi_hop.py
sudo ip netns list
```

Expected: all tests PASS and the final namespace list is empty. Each
script refuses a pre-existing test namespace, checks it is not operating
in the host namespace, and cleans up in the parent `finally` block.
If a script fails or leaves a namespace, stop; capture `sudo ip netns list`
and `sudo ip netns pids NAME` before any manual deletion. Do not delete
unknown namespaces. Do not run these scripts on HAOS or the Pi hosts.

## GitHub staging (after lab acceptance)

Create a feature branch through GitHub Desktop. Push that branch and open
a pull request for lint/test/build CI; PR builds do not publish images.
Only merge to `main` after explicit approval: pushes to main publish GHCR
images, and the existing immutable-version policy prevents replacing a tag.
Verify both amd64 and aarch64 images exist before upgrading HAOS.

## HAOS controlled dry-run (user-declared maintenance window)

Back up the existing v0.1.4 app, settings and private journal. Record the
installed slug, version, and protocol-197 routes. Do not install a second
active instance. Stop v0.1.4 in the chosen maintenance window; this may
remove its owned overrides. Upgrade to the approved v0.1.5 image and set:

```yaml
prefixes:
  - fd98:3f8a:845e:1::/64
probe_interval: 5
dead_after: 30
healthy_after: 60
dry_run: true
rest_probe_enabled: true
rest_port: 8081
rest_timeout: 3
log_level: debug
```

Confirm the discovered next hops and REST role results in app logs. Check
`ip -6 route show proto 197` before and after: dry-run must not create or
remove routes. Existing IPv4 Home Assistant OTBR integrations stay unchanged.
Only switch to active mode with explicit user approval after dry-run acceptance.

## Active acceptance and rollback

Test B and M healthy, one REST/agent outage with LAN NS still answering,
30-second failure, protocol-197 exact override and journal ownership,
60-second recovery, graceful stop and reboot recovery. No changes to
Item 1 REST/firewall infrastructure.

Rollback: stop v0.1.5; verify graceful journal-owned route cleanup. If
cleanup fails, preserve journal and routes for ownership reconciliation,
never blindly delete protocol-197 routes. Restore v0.1.4 image/options
from backup, retain its journal unless a verified recovery procedure
requires otherwise, and start only one instance. Confirm RA route,
Matter connectivity and both IPv4 HA OTBR integrations.