# Recovery

1. Check the first failing step in Actions and the latest scraper-state commit affecting the data/ directory.
2. When a checkpoint exists and only deployment failed, run **Publish jobs to Pages** on main. It rebuilds the public output without making a source request.
3. After a transient source failure, the next eligible timer run requests the endpoint. Manual timer runs obey the same rolling allowance.
4. For a damaged checkpoint, pause the timer using scraping.enabled=false in config.json, restore data/ledger.sqlite3, data/scheduler.json and the migration marker together from the same known-good commit on scraper-state through a reviewed Git commit, republish, and re-enable the timer. Restoring an older ledger rolls back serial and deduplication history to that revision.
5. Verify the dataset, scrape date and visible count in Pages. Expiry continues during outages.

Each live ingest validates the response and spools records before assigning serials in reverse order. A record, its identity and its serial allocation share a SQLite savepoint. An interruption during ingestion leaves the previously completed records available for partial publication and skips replacement cleanup. If the processing command exits abnormally, the workflow rebuilds from its committed ledger without contacting the source again. Loss of the entire runner requires the next heartbeat to publish the last repository checkpoint. A failed transfer before records have been accepted has no new committed records to publish.
