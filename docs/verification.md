# Release verification for 11 December 2026

The following measurements are from application revision [d9704b2](https://github.com/DNG0101/jobs-india-latest/commit/d9704b2f77fc4b88c9c63c2b49a7a5aa9dff5a97). The [requirements matrix](requirements-traceability.md) maps individual checks to modules.

| Gate | Observed result |
| --- | --- |
| Python 3.12 | 234 passed, 0 failed, 0 skipped locally and in the [hosted verification job](https://github.com/DNG0101/jobs-india-latest/actions/runs/48706948124). All 25 processing modules imported locally. |
| Browser | Hosted Firefox checks passed at desktop width and in a 390-pixel mobile viewport. They exercised IST midnight, three dates, expired gaps, exact clipboard output, denied clipboard access, 1,500 windowed records, unsafe markup, slow requests and offline refresh. |
| Configuration and Actions | Parsed five workflows, checked their shell syntax, validated the supplied config and tested both README mappings. Workflow contracts cover pinned actions, permissions, shared writer concurrency, deployment ordering and failure reporting. |
| December lifecycle | Simulated December 2–5 with a mocked endpoint and real SQLite. Verified reverse order, daily serials, removal at the individual expiry boundary, and permanent exclusion of Job A. |
| Interruption | A 10,000-row simulation reached 6,500 observations with 500 duplicates. The stall case recovered 6,000 new records plus the previous row. A hard kill with 1,000-row checkpoints recovered 5,500 new records plus the previous row. The failed-deployment case with 500-row checkpoints recovered 6,000 new records plus the previous row. Tests used an isolated Git remote and simulated Pages destination. |
| Performance | Hosted synthetic test projected 25,000 rows in 1.23 seconds and expired them in 0.032 seconds. Peak RSS was 44,236 KiB. In-memory ingestion of 10,000 rows took 0.252 seconds and replay took 0.125 seconds. These timings exclude network, remote checkpoint and deployment latency. |
| Live offline recovery | The [recovery workflow](https://github.com/DNG0101/jobs-india-latest/actions/runs/48706948110) made zero source requests, successfully deployed the verified state and recorded no pending publication. |
| Live collection | At 09:06:54 IST the [timer workflow](https://github.com/DNG0101/jobs-india-latest/actions/runs/48706948062) recorded one HTTP 200 response, 14 source records, six matches, six duplicates, zero invalid rows, zero new records and zero active rows. Pages deployment succeeded. |

The interruption test deliberately raises a write error. Earlier runs can therefore contain a STATE_WRITE annotation beside a passing test. Test output is now buffered so successful fault simulations do not generate misleading workflow annotations. Failed assertions still report their captured diagnostics. Production errors remain visible.

## Operating limits

- A single response bounds each scrape. The public feed can contain fewer jobs than the website, and a repeat observation never restarts a 48-hour lifetime. A working site may have no active jobs.
- Source availability, scheduling, hosted runner capacity and Pages propagation are external dependencies. Actual retry and eligibility times can move. A delayed run issues at most one eligible request.
- The deployment workflow uses standard GitHub-hosted public runners. Account-wide storage, bandwidth and future billing rules are outside this repository's control. The [operating budgets](configuration.md) bound local artifacts and checkpoint size.
- Previously committed history can outlive active data. Recovery after runner loss is limited to confirmed remote checkpoints. Identity matching depends on reliable source IDs, URLs or sufficiently distinct fingerprint fields.
- The destructive failure cases run against temporary state. Live verification checked ordinary scraping, recovery and deployment without deliberately taking the public site offline.

## Output and performance checks

The regression in tests/integration/test_optimizations.py compares every public JSON filename and byte with a known digest from commit 98e03e6 using frozen, synthetic input across two dates. Other tests cover conversion rollback, identity reuse, impending expiry, pending work and invalidation of the unchanged-build shortcut. The Firefox checks exercise a mixed deployment and verify that a previously validated, unchanged date needs only one download. They also compare clipboard and WhatsApp content exactly.

A local five-pair measurement compared 98e03e6 with the compact registry. Each pair inserted 5,000 unique synthetic direct jobs and replayed all of them once in a separate on-disk database with the same config and local checkpoint policy. Median insert time changed from 0.405 to 0.391 seconds. Median repeat time changed from 0.247 to 0.148 seconds. Total SQLite file size changed from 6,742,016 to 4,464,640 bytes. These figures exclude source access, Git transport and deployment. SQLite reuses free pages, so an existing small file may initially keep its size.

The standard **Test JSON platform** workflow also runs the offline suite and tests/performance.py. Use the workflow summary and benchmark logs to compare future runs. Timings depend on runner load.

## Unchanged scheduled checks

A direct-search schedule may skip worker launch and site generation only after validation, restore, retention cleanup and scheduler admission. Its last staged fingerprint must match the exact code revision, SQLite bytes, publication digest and relevant scraped status. Pending or interrupted work, changing data, upcoming expiration within the 20-minute job budget and manual modes keep the full path. Repository checks, reservation persistence, final health checks and summaries still run. The saved-file adapter fetches the history it needs. Active checks use the same one-response and checkpoint rules as before.

No automatic rollback can safely replace a newer checkpoint with older data. Recovery retries a verified current build. Invalid releases stop before deployment. The last valid in-memory browser view remains available during refresh errors and continues to expire records.
