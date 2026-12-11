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
