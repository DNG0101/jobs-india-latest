# Repository and data flow

| Location | Responsibility |
| --- | --- |
| website/ | Supplied search response data |
| src/main.py | Coordinates the two datasets and writes the projected public JSON |
| src/config.py, src/api_client.py | Validate mappings, enforce request limits, download a response |
| src/remotive.py, src/saved_jobs.py | Apply Remotive-specific filters and reconstruct accepted saved snapshots from Git history |
| src/extractor.py, src/identity.py, src/ledger.py | Project, fingerprint, merge, assign serials and expire records |
| src/budget.py, src/publisher.py | Enforce storage limits and assemble deployment files |
| data/ledger.sqlite3 | Durable identity registry, active payloads and shared serial counters on main |
| data/state.json | Migration marker identifying the SQLite ledger |
| frontend/ | HTML, CSS, JS, icon and compatibility route |
| build/, dist/ | Generated processing files and separately assembled Pages website |
| tests/ | Unit, publication-boundary integration and headless Firefox tests |

The timer first checks eligibility and persists the request reservation. An eligible worker reads the supplied saved batch locally and makes one configured GET or POST for live data. It extracts records, checks duplicate identities and assigns serials inside the runner. The worker never follows pagination links or application URLs. Cleanup and publication read the durable checkpoint, prune expired records and regenerate the date index. Pages uploads are gated on publication settings and the public content digest.

**State decision.** Keeping one versioned checkpoint on main preserves the existing ledger and ties each state revision to a recoverable Git commit. A shared workflow concurrency group serializes writers. A non-fast-forward push fails safely. Path filters exclude checkpoint commits. A separate state branch would require cross-branch synchronization without improving recovery for this bounded single-writer workload.

**Deployment boundary.** The runner assembles a new dist/ directory from the exact asset and JSON names in src/publisher.py. It rejects linked inputs and a pre-existing destination. The workflow archives only dist/. The repository is public: keeping the checkpoint out of the Pages artifact does not make the repository file private.
