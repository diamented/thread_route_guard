## Changelog

### 0.1.1 (experimental fork)
- Treat probe timeout, invocation failure and unexpected ndisc6 exit status as indeterminate.
- Reset pending contrary-state timer for indeterminate probes.
- Exit nonzero if graceful cleanup fails.
- Default to dry-run in this experimental Marketplace release.

# Changelog

## 0.1.0

- First version: watches RA-learned multipath routes, probes every next hop with Neighbor
  Solicitations and routes around dead ones with a route one metric below NetworkManager's.
