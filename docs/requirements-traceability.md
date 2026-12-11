# Requirements and verification

Paths below are relative to the repository root. In the test column, bare test module names are under `tests/integration/` or `tests/unit/` and have the `test_` prefix and `.py` extension. The browser suite is `tests/frontend/browser_check.py`. Named configuration, parser, URL, calendar and checkpoint cases in `test_contracts.py` run as individually reported tests.

| Section and requirement | Implementation | Automated evidence |
|---|---|---|
| 1. End-to-end engineering and maintenance | src/main.py, src/health.py, .github/workflows/pages.yml | december_lifecycle, runner_loss, workflow_contract |
| 2. One response, reversed, deduplicated, numbered, expired and published | src/extractor.py, src/batches.py, src/ledger.py, src/publisher.py | december_lifecycle, universal, partial_ingestion |
| 3. GitHub-only infrastructure and durable storage | .github/workflows/, src/checkpoint.py | workflow_contract, remote_checkpoint |
| 4. Free public runners and resource budgets | src/budget.py, .github/workflows/pages.yml | limits, workflow_contract |
| 5. Standard-library processing and standalone browser | requirements.txt, src/, frontend/ | hosted unit suite and Firefox suite |
| 6. Separate state branch, source tree and public deployment | src/checkpoint.py, src/publisher.py | remote_checkpoint, publication |
| 7. Central configuration, validation and precedence | config.json, src/config.py, src/config_schema.json | contracts.Configuration, preventive |
| 8. Fixed heartbeat, configurable interval and manual modes | src/scheduler.py, .github/workflows/timer.yml | scheduler, scheduler_transitions, workflow_contract |
| 9. Disabled scraping with continued retention | src/main.py, src/recovery.py | pause, date_cleanup |
| 10. Exactly one eligible request and zero offline requests | src/api_client.py, src/scheduler.py | single_request, eligible, runner_loss |
| 11. Arrays, objects, maps, paths, Unicode and projection | src/json_input.py, src/extractor.py | universal, contracts.JSONContracts |
| 12. Reverse order for large responses and later batches | src/reverse_batch.py, src/batches.py | universal, december_lifecycle |
| 13. Global ID, URL and fingerprint registry | src/identity.py, src/ledger.py | global_ledger, contracts.IdentityURLs, runner_loss |
| 14. IST daily serial counters and calendar boundaries | src/ledger.py | contracts.Calendar, global_ledger, december_lifecycle |
| 15. Rolling 48-hour retention, original timestamps | src/ledger.py, frontend/app.js | december_lifecycle, date_cleanup, runner_loss, browser suite |
| 16. Versioned public date files and manifest hashes | src/publisher.py | publication, optional_consumers |
| 17. Responsive browser dashboard, safe URLs, status | frontend/ | desktop and mobile browser suites |
| 18. Today default, reload and midnight transition | frontend/app.js | browser suite |
| 19. Date navigation including three active dates | frontend/app.js | browser suite, december_lifecycle |
| 20. Empty historical date removal and today fallback | src/publisher.py, frontend/app.js | date_cleanup, december_lifecycle, browser suite |
| 21. Counts from actual active records | src/publisher.py, frontend/app.js | december_lifecycle, partial_ingestion, browser suite |
| 22. Inclusive date-local serial range and validation | frontend/app.js | browser suite, including off-screen rows |
| 23. Plain-text copy, per-field spacing, clipboard fallback | frontend/app.js | browser suite checks exact multiline output and denied clipboard |
| 24. Refresh, stale snapshot, offline expiry and tab return | frontend/app.js | browser suite exercises mixed snapshots, slow refresh, offline clock jumps |
| 25. Publish durable partial results | src/batches.py, .github/workflows/pages.yml | partial_ingestion, runner_loss |
| 26. Atomic batches and remote checkpoint acknowledgement | src/batches.py, src/checkpoint.py | batches, remote_checkpoint, runner_loss |
| 27. Identities, counters and active state survive fresh runners | src/ledger.py, src/checkpoint.py | global_ledger, runner_loss |
| 28. Independent watchdog, resource and time limits | src/watchdog.py | watchdog, runner_loss |
| 29. Independent recovery and pending publication | src/recovery.py, .github/workflows/recovery.yml | offline_recovery, runner_loss, workflow_contract |
| 30. Typed exceptions and sanitized diagnostics | src/errors.py, src/safe_run.py | preventive, offline_recovery, single_request |
| 31. Validate inputs, state and staged artifacts | src/config.py, src/validation.py, src/deployment.py | contracts, preventive, deployment |
| 32. Isolate bad records and incomplete batches | src/batches.py, src/extractor.py | preventive, partial_ingestion, batches |
| 33. HTTP deadlines, TLS, size, redirects and cooldown | src/api_client.py, src/scheduler.py | single_request, contracts.RetryAfter, scheduler |
| 34. Empty, malformed, ambiguous and oversized JSON | src/json_input.py, src/batches.py | contracts.JSONContracts, universal, batches |
| 35. Atomic state, integrity, version and conflict checks | src/checkpoint.py, src/state.py | remote_checkpoint, preventive, contracts.CheckpointMetadata |
| 36. Circuit breaker and bounded retry | src/scheduler.py, src/checkpoint.py | scheduler_transitions, scheduler, remote_checkpoint |
| 37. Graceful stop and hard-loss recovery | src/watchdog.py, src/main.py | watchdog, runner_loss |
| 38. Safe triggers, permissions, concurrency and finalization | .github/workflows/, src/deployment.py | workflow_contract, deployment |
| 39. Validate public content and retry failed publication | src/publisher.py, src/deployment.py, src/scheduler.py | publication, deployment, runner_loss |
| 40. Indexed lookup, compact batching and reverse processing | src/ledger.py, src/batches.py, src/reverse_batch.py | tests/performance.py, universal |
| 41. Bounded spooling, adaptive batches and resource reserves | src/api_client.py, src/watchdog.py, src/batches.py | watchdog, limits, tests/performance.py |
| 42. Compression, conditional requests, bounded Git and artifacts | src/api_client.py, src/checkpoint.py, src/budget.py | single_request, remote_checkpoint, limits |
| 43. Windowed DOM, expiry scheduling, cache and copy | frontend/app.js, frontend/style.css | browser suite with 1,500 records |
| 44. Untrusted JSON, safe DOM, secret and workflow boundaries | src/validation.py, src/publisher.py, frontend/app.js, .github/workflows/ | limits, publication, workflow_contract, browser suite |
| 45. Atomic identity allocation, replay and ambiguous pushes | src/ledger.py, src/checkpoint.py | remote_checkpoint, deployment, global_ledger, runner_loss |
| 46. Preflight, postflight and compatible migrations | src/health.py, src/validation.py | monitoring, preventive, contracts.CheckpointMetadata |
| 47. Separate scrape, execution and deployment outcomes | src/metrics.py, src/summary.py | monitoring, runner_loss |
| 48. Controlled lifecycle and failure-aware finalization | src/main.py, .github/workflows/pages.yml | eligible, workflow_contract, december_lifecycle, runner_loss |
| 49. Independent processed-data interface | integrations/snapshot.py, integrations/README.md | optional_consumers, december_lifecycle |
| 50. Offline test discovery, browser and performance verification | tests/run_suite.py, .github/workflows/tests.yml | hosted read-only workflow with actual counts |
| 51. December 2–5 reverse order, IST dates and expiry | src/main.py, src/ledger.py, src/publisher.py | december_lifecycle with mock HTTP, real SQLite, staged publications and acknowledgements |
| 52. 10,000 observations, stall, hard termination and failed deployment | src/watchdog.py, src/checkpoint.py, src/recovery.py, src/scheduler.py | partial_ingestion, runner_loss with real child processes, isolated bare Git remote and local Pages destination |
| 53. Browser-only setup, examples and configuration reference | README.md, docs/settings.md, .github/workflows/initialize.yml | release_gates checks settings coverage and extracts both sample responses |
| 54. Engineering quality gates | .github/workflows/tests.yml, src/health.py, src/deployment.py | workflow_contract, release_gates, remote_checkpoint, deployment and browser suite |
| 55. Source, documentation, verification and limitations | README.md, docs/, config.json, frontend/, src/, tests/, .github/workflows/ | tests/run_suite.py, tests/performance.py and the hosted verify job |
| 56. Prevent, validate, isolate, preserve, recover and publish | src/main.py, src/batches.py, src/checkpoint.py, src/recovery.py, src/publisher.py | preventive, partial_ingestion, runner_loss, offline_recovery and december_lifecycle |

Additional regression coverage in `tests/integration/test_audit_regressions.py` exercises visibility on source switches and replacement, alternate IDs and conflicts, historical counter loss, version 1 migration, duplicate-only checkpoints, delayed recovery and direct-link extraction.

Service billing, platform outages and permanent deletion from Git history cannot be established by an offline test. Hosted runs exercise GitHub's runner. Fault-injection tests use a local deployment destination so a deliberate deployment failure cannot replace the production site.
