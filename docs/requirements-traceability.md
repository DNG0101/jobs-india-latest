# Implemented sections

| Section | Implementation | Verification |
| --- | --- | --- |
| 1–3. GitHub-only collection and publishing | src/, data/ledger.sqlite3, frontend/, timer.yml and pages.yml | Lifecycle unit tests, Firefox copy-range test, Pages deployment |
| 4. Zero-expenditure controls | Public runner guards, src/budget.py and API request allowance | tests/unit/test_limits.py and hosted budget checks |
| 5. Technology stack | Python standard library, indexed checkpoint, browser APIs, pinned Actions | Unit tests, Firefox test and workflow logs |
| 6. Repository architecture | Separated source, frontend, configuration, durable state and generated deployment; standalone read-only tests | tests/integration/test_publication.py verifies exact deployed filenames and symlink rejection |
| 7–8. Central configuration and heartbeat | config.json, src/config.py, src/scheduler.py, timer.yml, pages.yml | Configuration, disabled source, failed attempt, delayed execution, initial setup, crash recovery and circuit tests |
| 9–10. Pause control and one-request collection | Checkpoint-only maintenance and a single GET/POST transport | Pause/expiry integration test and request counts against a local HTTPS origin, including pagination, redirects and errors |
| 11–12. Universal extraction and reverse order | src/json_input.py, src/extractor.py, src/reverse_batch.py; ordered columns in Pages | Nested records, object keys, scalar maps, required and optional values, malformed documents, stable serials across runs, and 25,000-row reverse traversal |
| 13–15. Global duplicate prevention, IST serials and individual expiry | SQLite identity aliases, transactional daily counters, indexed active expiry, in-browser expiry and copy checks | Global ledger, migration, clock-boundary and Firefox tests |
| 16–19. Date partitions, responsive Pages dashboard, IST today and date pagination | src/publisher.py, frontend/, data/dates.json in the deployment | Manifest and disclosure tests; Firefox checks for three dates, reload defaults, gaps, unsafe URLs, mixed publications, expiry and IST midnight |
| 20. Remove empty historical dates | The browser removes the date button at final expiry and returns a viewer on that date to today. Cleanup rebuilds the public index and date partitions from remaining active records. | tests/integration/test_date_cleanup.py exercises staggered expiry and the date file and manifest at the exact boundary with scraping paused. The Firefox dashboard test checks date removal and fallback to today. |
