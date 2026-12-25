# Thread Route Guard v0.1.6 Qualification and Rollback

**Release status:** Debian lab-qualified development candidate. HAOS v0.1.6 acceptance pending.

**No deployment, active-mode change, or production upgrade is authorized by this document.**

## 1. Qualification summary

Version 0.1.6 corrects the monitoring gap encountered when NetworkManager changes an RA-learned multipath route into a single-next-hop route.

The correction permits monitoring of a valid single advertised next hop while preserving dynamic multi-next-hop support, health hysteresis, route ownership, and journal reconciliation.

### Completed Debian CD-LAB qualification

| Test group | Result | Status |
| --- | --- | --- |
| Python unit tests | 42/42 | PASS |
| Stage 2C isolated kernel tests | 7/7 | PASS |
| Stage 2D SIGKILL/recovery tests | 7/7 | PASS |
| Stage 4 multi-hop kernel tests | 3/3 | PASS |
| Stage 5 single-hop kernel checks | 10/10 | PASS |
| Total existing kernel tests | 17/17 | PASS |
| Total kernel checks | 27/27 | PASS |
| Test namespace cleanup | No leftover test namespaces | PASS |

These results establish qualification of the tested Debian lab candidate, not HAOS production acceptance.

### Stage 5 coverage

The single-hop regression suite validates:

- Metric-105 RA multipath discovery.
- Journal-owned protocol-197 metric-104 overrides.
- Transition to a metric-100 RA single-next-hop route.
- Continued monitoring when only one advertised next hop remains.
- Handling of missing advertised next hops.
- No invented replacement routes.
- Ownership journal cleanup.
- Recovery and restored multipath monitoring.

The new tests are:

- `tests/test_single_hop.py`
- `tests/lab/stage5_single_hop.py`

The REST discovery regression test was also updated:

- `tests/test_rest_probe.py`

The qualified implementation is:

- `thread_route_guard/rootfs/usr/bin/thread_route_guard.py`

## 2. Development source and lab rules

The Mac development directory is the authoritative source for v0.1.6 changes:

`~/Downloads/thread_route_guard-main-v0.1.6`

This Downloads directory is not the Git repository.

All source, test, manifest, and documentation changes originate in the Mac development directory.

The complete directory, including hidden files and directories, is transferred to the disposable Debian CD-LAB VM for testing.

No temporary fixes, new test files, or source modifications may originate on CD-LAB.

If a lab test identifies a defect:

1. Correct the authoritative Mac development source.
2. Transfer the complete source tree to CD-LAB again.
3. Rerun the affected qualification and regression tests.
4. Record the new results before publication.

After qualification, the complete Mac development directory is synchronized into the existing GitHub Desktop-managed repository under the user's personal directory.

No selective file-copy workflow is used for GitHub synchronization.

## 3. Debian lab qualification procedure

These instructions apply to the disposable Debian CD-LAB VM only.

Do not run isolated kernel namespace tests on HAOS or the production OTBR Raspberry Pi hosts.

### 3.1 Preflight

From the repository root on CD-LAB:

```bash
pwd
python3 --version
ip -V
sudo ip netns list
```

Confirm the expected v0.1.6 source tree is present.

Record any existing namespaces before proceeding. Do not delete unknown or unrelated namespaces.

The test scripts must not be run inside the production host namespace.

### 3.2 Python unit and syntax checks

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v

python3 -m compileall -q \
  thread_route_guard/rootfs/usr/bin tests
```

Expected v0.1.6 unit-test result:

**42 tests passed, zero failures, zero errors.**

Compilation must complete successfully.

### 3.3 Existing isolated kernel qualification

```bash
sudo python3 tests/lab/stage2c.py

sudo python3 tests/lab/stage2d_sigkill.py

sudo python3 tests/lab/stage4_multi_hop.py
```

Expected results:

- Stage 2C: 7 checks passed.
- Stage 2D: 7 checks passed.
- Stage 4: 3 checks passed.

Total: 17 existing kernel checks.

### 3.4 Stage 5 single-hop qualification

```bash
sudo python3 tests/lab/stage5_single_hop.py
```

Expected result:

**10 of 10 Stage 5 checks passed.**

Stage 5 must validate single-hop monitoring, route transitions, safe route ownership, journal cleanup, and recovery.

### 3.5 Namespace cleanup verification

```bash
sudo ip netns list
```

No test-created namespaces may remain after qualification.

If a test fails or leaves a namespace:

1. Stop further testing.
2. Record the failed test and its output.
3. Inspect the namespace inventory.

```bash
sudo ip netns list
```

For a known test-created namespace, inspect its processes before any cleanup:

```bash
sudo ip netns pids NAME
```

Replace `NAME` with the actual namespace name.

Do not delete unknown namespaces or attempt blind cleanup.

The existing test scripts are responsible for their own controlled cleanup.

## 4. GitHub release qualification

### 4.1 Release files

Before publishing v0.1.6, verify the release metadata and documentation are consistent.

Required release files:

- `thread_route_guard/config.yaml`
- `thread_route_guard/CHANGELOG.md`
- `thread_route_guard/DOCS.md`
- `README.md`
- `QUALIFICATION.md`

The app manifest must declare:

```yaml
version: "0.1.6"
```

The app slug, image naming, supported architectures, configuration schema, and existing build behavior must remain unchanged unless an independently justified modification has been approved.

### 4.2 Source synchronization

Synchronize the complete qualified Mac development directory into the GitHub Desktop-managed repository.

Review all changed, added, and removed files in GitHub Desktop.

Confirm that the intended v0.1.6 implementation, tests, manifest, and documentation are included.

Do not treat the number of changed files alone as proof of source integrity.

### 4.3 GitHub Actions and image publication

The existing workflow is:

`.github/workflows/builder.yaml`

GitHub Actions must complete successfully for the intended v0.1.6 source.

The existing immutable-version policy must be preserved. Previously published image tags must not be overwritten.

Before HAOS upgrade:

- Confirm the app manifest advertises `0.1.6`.
- Confirm the intended commit passed CI.
- Verify that the v0.1.6 `amd64` image is published.
- Verify that the v0.1.6 `aarch64` image is published.
- Confirm the published images correspond to the intended qualified release.
- Preserve the previous operational version for rollback.

A successful GitHub Action does not, by itself, establish production acceptance.

## 5. HAOS controlled acceptance

**Status: Not yet completed for v0.1.6.**

HAOS acceptance requires an explicitly approved maintenance window.

Do not restart HAOS, Matter Server, the OTBR agents, or the RCP radios solely to perform release preparation.

Do not modify the completed OTBR REST/firewall infrastructure.

### 5.1 Pre-upgrade evidence and backup

Before replacing the working v0.1.5 installation:

1. Record the installed Route Guard slug and version.
2. Preserve the existing v0.1.5 application and configuration.
3. Back up the persistent ownership journal.
4. Record the existing RA-learned OMR route.
5. Record protocol-197 routes.
6. Confirm both Home Assistant OTBR integrations are operational over IPv4.
7. Confirm a verified rollback image is available.
8. Confirm that only one Route Guard instance will be active.

From the HAOS host shell, collect read-only route evidence:

```bash
ip -6 route show proto ra

ip -6 route show proto 197

ip -6 neigh show dev enp6s18
```

The monitored HomeOps OMR prefix is:

`fd98:3f8a:845e:1::/64`

### 5.2 Controlled cutover

Only after backup verification and explicit approval:

1. Stop the working v0.1.5 Route Guard instance.
2. Verify that its owned route state has been reconciled.
3. Preserve unresolved journal or route state rather than deleting it blindly.
4. Install or upgrade to the verified v0.1.6 image.
5. Confirm the installed version reports `0.1.6`.
6. Begin acceptance in dry-run mode.

Do not run two active Route Guard instances concurrently.

### 5.3 HAOS dry-run configuration

Use the Home Assistant app Configuration tab.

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

This enables REST health observations without allowing route mutations.

### 5.4 Dry-run acceptance criteria

Verify:

- The application starts without configuration errors.
- The configured OMR prefix is recognized.
- Both advertised OTBR next hops are discovered when present.
- A valid single-next-hop RA route remains eligible for monitoring.
- REST `/node/state` responses are correctly classified.
- Degraded or missing route states are logged appropriately.
- No replacement next hop is invented.
- No protocol-197 route is added, replaced, or removed by the dry-run application.
- No ownership journal is written by dry-run operation.
- Both existing IPv4 Home Assistant OTBR integrations continue working.

Record the relevant logs and route evidence.

Do not enable active routing merely because dry-run starts successfully.

## 6. Active-mode HAOS acceptance

**Requires explicit user approval after dry-run acceptance.**

The active acceptance plan must include controlled rollback and an agreed outage procedure.

Required scenarios:

1. Both OTBRs healthy.
2. OTBR-B failure with OTBR-M remaining healthy.
3. OTBR-B recovery.
4. OTBR-M failure with OTBR-B remaining healthy.
5. OTBR-M recovery.
6. An OTBR REST/agent outage while LAN Neighbor Solicitation still responds.
7. NetworkManager multipath-to-single-hop transition.
8. Restoration from single-hop to multipath.
9. Thirty-second failure hysteresis.
10. Sixty-second recovery hysteresis.
11. Correct protocol-197 override ownership and metric policy.
12. Persistent journal reconciliation.
13. Graceful shutdown and owned-route cleanup.
14. Restart/recovery behavior.
15. Matter connectivity and existing OTBR integration checks.

A scenario passes only when the observed logs, kernel routes, and journal state support the expected behavior.

The prior v0.1.5 results do not substitute for v0.1.6 HAOS acceptance.

## 7. Rollback to v0.1.5

If v0.1.6 fails acceptance:

1. Stop v0.1.6.
2. Inspect its ownership journal and protocol-197 routes.
3. Verify cleanup of routes it demonstrably owns.
4. Preserve ambiguous or unresolved state for investigation.
5. Do not blindly delete protocol-197 routes.
6. Restore the preserved v0.1.5 application and configuration.
7. Reconcile the persistent journal using the established recovery procedure if required.
8. Start only one Route Guard instance.
9. Verify the RA-learned OMR route.
10. Verify Matter connectivity.
11. Confirm both IPv4 Home Assistant OTBR integrations are operational.

Do not factory-reset Matter devices or modify the Thread dataset as part of Route Guard rollback.

If journal ownership is ambiguous, stop and preserve evidence rather than forcing route deletion.

## 8. Release acceptance record

| Gate | Status |
| --- | --- |
| v0.1.6 implementation correction | Complete |
| Python unit qualification | PASS, 42/42 |
| Existing kernel qualification | PASS, 17/17 |
| Stage 5 single-hop qualification | PASS, 10/10 |
| Namespace cleanup | PASS |
| Release manifest updated | Pending publication verification |
| README, DOCS, changelog, qualification updates | Prepared, pending repository synchronization |
| GitHub Actions for complete v0.1.6 release | Pending verification |
| Published amd64/aarch64 images | Pending verification |
| HAOS v0.1.6 dry-run acceptance | Pending |
| HAOS v0.1.6 active-mode acceptance | Pending |
| Production acceptance | Not approved |

## 9. Final release criteria

Version 0.1.6 is production-qualified only when:

- The qualified source and release metadata are synchronized.
- GitHub Actions passes for the intended release commit.
- Both architecture images are verified.
- Controlled HAOS dry-run acceptance passes.
- Controlled HAOS active-mode acceptance passes.
- Route ownership and journal cleanup are verified.
- Matter connectivity and both existing OTBR integrations remain operational.
- The v0.1.5 rollback path is retained and verified.
- The user explicitly approves production acceptance.

Until then, **v0.1.6 remains a lab-qualified development candidate**.