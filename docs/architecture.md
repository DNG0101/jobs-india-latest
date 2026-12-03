# Repository and data flow

| Location | Responsibility |
| --- | --- |
| website/ | Source URL, public dataset mappings and supplied search response |
| src/main.py | Coordinates the two datasets and writes the projected public JSON |
| src/config.py, src/api_client.py | Validate mappings, enforce request limits, download a response |
| src/remotive.py, src/saved_jobs.py | Apply Remotive-specific filters and reconstruct accepted saved snapshots from Git history |
| src/extractor.py, src/state.py | Project, fingerprint, merge, assign serials and expire records |
| src/budget.py, src/publisher.py | Enforce storage limits and assemble deployment files |
| data/state.json | Durable indexed checkpoint on main |
| frontend/ | HTML, CSS, JS, icon and compatibility route |
| build/, dist/ | Generated processing files and separately assembled Pages website |
| tests/ | Unit, publication-boundary integration and headless Firefox tests |

The timer calls the publishing workflow with collection enabled. Manual publication uses the same path with collection disabled. The workflow rebuilds saved data from repository history, loads the checkpoint, processes the batch, generates public output, checks sizes, commits the updated checkpoint, and deploys the Pages artifact.

**State decision.** Keeping one versioned checkpoint on main preserves the existing ledger and ties each state revision to a recoverable Git commit. A shared workflow concurrency group serializes writers. A non-fast-forward push fails safely. Path filters exclude checkpoint commits. A separate state branch would require cross-branch synchronization without improving recovery for this bounded single-writer workload.

**Deployment boundary.** The runner assembles a new dist/ directory from the exact asset and JSON names in src/publisher.py. It rejects linked inputs and a pre-existing destination. The workflow archives only dist/. The repository is public: keeping the checkpoint out of the Pages artifact does not make the repository file private.
