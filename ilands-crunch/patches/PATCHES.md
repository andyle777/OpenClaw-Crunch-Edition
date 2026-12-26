# Staged TypeScript patches for the OpenClaw Crunch Edition fork

These patches are **staged, not applied**. Each file is a minimal diff
*description* written from the upstream issue report, in our own words:
no upstream code is lifted, and none of these files will apply cleanly
with `git apply` as-is. Turning one into a real diff means reading the
fork's code, writing the change in the fork's style, and running the
fork's tests -- and every one of them waits for Andy's tap.

Ranked by severity:

| # | File | Upstream source | Severity | Verified present at fork head? |
|---|------|------|----------|------|
| 1 | `001-placeholder-credentials-rejected-at-startup.patch` | issue #217825, gateway accepts published placeholder tokens/passwords | High | Unverified -- issue open upstream 2026-12-26, fork head dated 2026-12-26, likely present |
| 2 | `002-compaction-respects-tools-deny.patch` | issue #221870, compaction starts a `tools.deny`-excluded MCP server; exec ignores legacy security settings | High | Unverified -- same basis as above. Crunch-layer counterpart already applied and tested in `crunch.py` |
| 3 | `003-security-audit-ssrf-flags.patch` | issue #219858, audit misses private-network fetch and cron webhook SSRF settings | Medium-high | Unverified -- same basis |
| 4 | `004-audit-effective-bind-in-containers.patch` | issue #217966, audit assumes loopback for unset `gateway.bind` in containers that bind 0.0.0.0 | Medium-high | Unverified -- same basis |
| 5 | `005-npm-audit-findings.patch` | issue #233051, 25 npm audit findings in stable/beta installs | Medium | Unverified -- no audit run against a fork checkout yet |

Full triage record, including the fixes applied to the Crunch layer
itself and everything skipped with its reason: see `../TRIAGE.md`.
