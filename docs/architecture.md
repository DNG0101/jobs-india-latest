# Repository and data flow

| Location | Responsibility |
| --- | --- |
| website/ | Supplied search response data |
| src/main.py | Coordinates the two datasets and writes the projected public JSON |
| src/config.py, src/api_client.py | Validate mappings, enforce request limits, download a response |
| src/remotive.py, src/saved_jobs.py | Apply Remotive-specific filters and reconstruct accepted saved snapshots from Git history |
| src/extractor.py, src/identity.py, src/ledger.py | Project, fingerprint, merge, assign serials and expire records |
| src/budget.py, src/publisher.py | Enforce storage limits and assemble deployment files |
| data/ledger.sqlite3 | Durable identity registry, active payloads and shared serial counters on scraper-state |
| data/scheduler.json | Admission history, cooldowns, progress and pending publication digest |
| data/state.json | Migration marker identifying the SQLite ledger |
| frontend/ | HTML, CSS, JS, icon and compatibility route |
| build/, dist/ | Generated processing files and separately assembled Pages website |
| tests/ | Unit, publication-boundary integration and headless Firefox tests |

```mermaid
flowchart TD
    Start["Timer or manual run"] --> Gate["Validate config and restore verified state"]
    Recover["Independent recovery"] --> Gate
    Gate --> Cleanup["Expire individual rows"]
    Cleanup --> Due{"Eligible live run?"}
    Due -->|Yes| Reserve["Persist request reservation"]
    Reserve --> Request["One HTTPS request"]
    Request --> Parse["Validate and spool response"]
    Parse --> Batch["Reverse order and commit unique rows"]
    Batch --> Git["Confirmed checkpoint on scraper-state"]
    Due -->|No| Git
    Git --> Check{"Public data changed or pending?"}
    Check -->|Yes| Stage["Validate snapshot and archive"]
    Stage --> Pages["Deploy to Pages"]
    Pages -->|Confirmed| Ack["Record deployed digest"]
    Pages -->|Failed| Pending["Keep pending for recovery"]
    Check -->|No| Report["Workflow summary"]
    Ack --> Report
    Pending --> Report
```

The timer first checks eligibility and persists the request reservation. An eligible worker reads the supplied saved batch locally and makes one configured GET or POST for live data. It extracts records, checks duplicate identities and assigns serials inside the runner. The worker never follows pagination links or application URLs. Cleanup and publication read the durable checkpoint, prune expired records and regenerate the date index. Pages uploads are gated on publication settings and the public content digest.

**Durable state.** The scraper-state branch holds the authoritative three-file data directory. Each operational run restores the branch into an isolated workspace. At each checkpoint the worker backs up committed SQLite data using the SQLite backup API, flushes journaled changes, and verifies the backup schema, integrity and foreign keys. One Git commit contains that backup, the scheduler including per-dataset run ID, attempt and processed/total counts, and the schema marker. The worker confirms the remote revision after a fast-forward push. Competing writers fail closed. Identical snapshots reuse the existing commit.

Each dataset checkpoints after 100 completed records or 30 seconds by default, at a safe record boundary. Cleanup and deployment can use those records on a fresh runner without the original response. Processing progress counts projected records visited, including duplicates. It does not imply that a lost response can be resumed from its offset.

**Deployment boundary.** The runner assembles a new dist/ directory from the exact asset and JSON names in src/publisher.py. It rejects linked inputs and a pre-existing destination. The workflow archives only dist/. The repository is public: keeping the checkpoint out of the Pages artifact does not make the repository file private.
