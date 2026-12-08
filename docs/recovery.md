# Recovery

1. Check the first failing step in Actions and the latest scraper-state commit affecting the data/ directory.
2. When a checkpoint exists and only deployment failed, run **Publish jobs to Pages** on main. It rebuilds the public output without making a source request.
3. After a transient source failure, the next eligible timer run requests the endpoint. Manual timer runs obey the same rolling allowance.
4. For a damaged checkpoint, pause the timer using scraping.enabled=false in config.json, restore data/ledger.sqlite3, data/scheduler.json and the migration marker together from the same known-good commit on scraper-state through a reviewed Git commit, republish, and re-enable the timer. Restoring an older ledger rolls back serial and deduplication history to that revision.
5. Verify the dataset, scrape date and visible count in Pages. Expiry continues during outages.

Each live ingest validates the response and spools records before assigning serials in reverse order. A record, its identity and its serial allocation share a SQLite savepoint. An interruption during ingestion leaves the previously completed records available for partial publication and skips replacement cleanup. If the processing command exits abnormally, the workflow rebuilds from its committed ledger without contacting the source again. Loss of the entire runner requires the next heartbeat to publish the last repository checkpoint. A failed transfer before records have been accepted has no new committed records to publish.

### Processing watchdog

A separate Linux supervisor monitors the worker process group once a second. Downloads, JSON traversal, saved-history replay and completed ingestion work report forward progress. Progress stops while a blocking operation is stuck. Connection, read and total HTTP deadlines still apply independently. The supervisor requests a safe stop on a stall, deadline, RSS reaching 90% of the configured memory limit, or less than 128 MiB free on the workspace or temporary filesystem. A failed remote checkpoint stops ingestion and is logged separately.

The worker can finish its current record and flush completed work at the next boundary. After eight seconds the supervisor kills any remaining processes in its group. SQLite rolls back an open transaction on recovery. The workflow then runs one bounded offline recovery attempt, expires old records, rebuilds the public data, confirms the consistent checkpoint, validates the snapshot and attempts deployment. The workflow publishes only if checkpoint confirmation and validation succeed. An unavailable runner or exhausted filesystem can still require a later run to recover the last confirmed repository checkpoint.

### Independent offline recovery

Actions → **Recover jobs from checkpoint** runs on a new runner after an unsuccessful main-branch timer or Pages run, on manual dispatch, and daily at 02:19 UTC as a fallback. It shares the publication concurrency group and uses the trusted main workflow with recovery mode fixed. It restores and verifies scraper-state, closes interrupted reservations, prunes expired rows, rebuilds from the ordered ledger and compares the public digest. It can deploy a pending snapshot even while scraping is disabled. An unchanged acknowledged snapshot skips deployment. Recovery requires no source secret, saved-response import, or source request. It never replays a truncated input or promises to resume a lost response.

Read the recovery run summary for every completed attempt. After successful staging, data/scheduler.json on scraper-state records last_recovery with the run ID, time and outcome. A failure before safe staging leaves the checkpoint untouched by result reporting. GitHub retains the workflow failure log even when the state branch is unavailable. Diagnostic codes and recovery guidance are defined in src/errors.py. Workflow diagnostics omit exception payloads, URLs, raw records and secret values.

### Source and checkpoint failures

Each admission allows one HTTPS request. Redirects and source retries are disabled. The client accepts identity and gzip bodies and checks the wire and inflated byte limits independently. A valid empty collection preserves unexpired records in replacement mode. Empty bodies, invalid UTF-8, duplicate JSON keys, and strings larger than 4 MiB fail live JSON validation before ingestion starts. Existing records still expire individually.

A source Retry-After in seconds or HTTP-date format sets a persisted earliest retry time, including for manual immediate runs. Source admission also observes the configured circuit breaker and provider limits. Cleanup and offline recovery can continue during the wait.

Restore verifies the three committed Git blobs and SQLite relationships before use. If the digest or ledger checks fail, inspect the state branch and identify the last verified complete checkpoint before restoring all three files together. Preserve later commits for reconciliation. Transient checkpoint transport failures use bounded retries. After automatic publication retries are exhausted, correct the reported problem and run publication manually.

On SIGTERM or SIGINT the supervisor requests a stop at a processing boundary. A stalled worker has a limited grace period. Following forced runner loss only checkpoints confirmed on GitHub are recoverable.

### Workflow safety and run summaries

Timer, publication and recovery enter the same concurrency group on main. The group keeps its active writer and queues up to 100 pending runs. Pull requests run read-only tests. Each writer loads main and the current state after admission. Publication runs directly in the same workflow. A queued run builds from the state it actually obtains.

The final summary reports source admission, worker exit status, confirmed checkpoint revision and Pages deployment separately. Exit 42 means a handled source or processing failure finalized its state. Other interrupted workers rebuild offline from the remote checkpoint. A successful partial deployment can therefore appear inside a failed scraper run. Independent recovery can then verify the durable result without contacting the source.

Before deployment the workflow checks the exact tar members against the staged content digest and compares the staged state revision to the current remote branch. Each retry attempt has its own named Pages artifact. All automated state writes and deployments must use this shared workflow for the revision check and deployment to remain serialized.

### Pages publication checks

After processing, the writer confirms a remote checkpoint, restores its verified files into a clean directory and reapplies retention using one UTC cutoff. The publisher reads the restored SQLite ledger, projects approved columns and checks the per-date counts against SQL. Every active date/serial pair must be unique across datasets. The public index includes counts and hashes for one snapshot. Historical partitions disappear as their final records expire.

Before upload the publisher scans every approved asset and JSON file for the supplied credentials, common token signatures, private key markers and credential-bearing JSON keys. These checks supplement the public-field allowlist. Custom fields must still contain only information suitable for public release.

An unchanged acknowledged digest skips deployment even on manual publication. A changed snapshot is checkpointed as pending before upload, and only a successful Pages deployment acknowledges it. The independent recovery workflow can retry from durable state without a source request.
