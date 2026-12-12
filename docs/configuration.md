# Central configuration and scheduler

Edit **config.json** at the repository root. See the [field-by-field reference](settings.md) for every supplied value and its meaning. The schema under src/ validates keys, types and permitted values; it is implementation code. The fixture under tests/ is synthetic test input. Only root config.json is read for current operation. Historical revisions of retired configuration files are consulted solely to reconstruct older saved batches.

**Precedence.** Validation runs before state changes. Public-runner and repository budgets, one verified HTTPS request, source limits, duplicate prevention, daily serial preservation and 48-hour expiry take precedence. The scraping and publication switches are independent. Recovery of a pending enabled publication precedes a new fetch. An immediate run ignores the configured interval. For direct search and the standard Remotive public GET feed it also ignores the local automatic budget. It still obeys enablement, one-minute Remotive pacing, Retry-After, circuit cooldown and run-ID replay prevention. The configured rolling maximum (default four) and recent attempts, including manual runs, determine the next automatic eligibility. Config and display dates use the application timezone. Durable scheduling uses Unix time.

**Frequency.** GitHub wakes the default branch at minutes 07 and 37 UTC every hour. The eligibility_minutes setting gates scheduled source checks in 30-minute slots independently of cleanup. The maximum_automatic_per_day setting controls the rolling budget. Set interval_minutes to 30, 60, 120, 180, 240, 360, 720, 1440 or another positive multiple of 30. Eligibility is measured from the last attempt, including a failed attempt. Missed ticks result in at most one request. Changing the interval recalculates eligibility at the next check. GitHub may delay or drop scheduled jobs under load and disable schedules after repository inactivity. [GitHub schedule documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

| Manual mode | Effect |
| --- | --- |
| normal | Clean up, check interval, collect when eligible, deploy changes |
| immediate | Request one collection now, independently of the automatic timetable |
| cleanup | Expire records and publish changed public data |
| publication | Rebuild and deploy changed or pending content if publishing is enabled |
| recovery | Rebuild from checkpoints and retry pending publication |
| validate | Validate configuration without state changes, source access or deployment |
| test | Validate and run backend and browser tests without collection or deployment |

**Source.** Set adapter to generic for arbitrary supported JSON, configure a credential-free HTTPS API URL and GET or POST. Use public content negotiation headers, query parameters and an optional JSON POST body. For bearer authentication, specify a repository Actions secret name starting with SOURCE_. Credentials remain in GitHub. The Remotive adapter additionally uses source.search_url and retains attribution. An empty URL requires scraping.enabled=false.

**Extraction and identity.** records_path selects the record container (empty means the root). See [JSON extraction](extraction.md) for singleton objects, arrays, maps, wildcard groups, and nested field examples. fields maps public field names to dot-separated source paths; identity_fields independently maps identifiers. Map reliable source IDs first, then application_url, and fingerprint last. The registry retains alternative identity hashes and isolates ambiguous observations. Set fingerprint_fields and required_fields to mapped public names. Invalid rows can be isolated; wholly invalid responses retain existing records. With previous_clear enabled an incomplete batch does not clear previous records. Search changes affect the active view. The registry and daily counters span both datasets and all searches.

For an intentional immediate refresh on a qualifying main-branch push, start the commit subject with `[scrape-now] ` followed by the description. The same scheduler and safety checks apply as for manual immediate mode. Regular pushes and scheduled runs still use normal mode.

**Frontend.** Configure record labels, count/time visibility, date order, display order, refresh and expiry check periods, and clipboard options. Copy uses configured field, record, serial and key/value separators. Internal state and source credentials are excluded. An empty day can still display today's page.

**Recovery.** The scheduler reserves a request in Git before contacting the source. An interrupted reservation is counted as a failure on the next run. Published content is identified by its file digest; deployment acknowledgement is recorded only after Pages succeeds. Automatic publication recovery uses a bounded exponential delay plus jitter between heartbeat attempts. After the ordinary retries, one final probe runs on the first heartbeat at least one interval (minimum one hour) past publication_after. A failed probe releases the collection gate. The digest stays pending for manual recovery or replacement by a newer verified snapshot. A new content digest resets its retry count. Remotive's next eligibility includes both the one-minute minimum spacing and the rolling limit of four attempts in 24 hours. Manual publication and manual recovery can retry a pending snapshot before its automatic delay elapses. An already acknowledged, unchanged site skips deployment. Check data/scheduler.json on scraper-state for attempt, success and completion times, next eligibility, circuit status and pending publication.

**Bounded implementation.** Settings with a schema const are enforced operating constraints. Unsupported combinations fail validation. The zero-budget worker streams HTTP bytes into a disk spool and incrementally validates one bounded JSON document with the Python standard library. It accepts identity and gzip encodings. Parsing must complete before any batch is accepted. A truncated transfer is discarded. The default profile uses a disk-backed reverse record reader, an indexed expiry query and windowed rendering for large dates. Accepted rows are processed in bounded adaptive batches. Intermediate checkpoints preserve accepted rows in Git when either the record or time threshold is reached. Replace mode removes missing records only after completing a valid batch. Recovery starts from the last durable transaction. Integration switches remain disabled. Config fields that identify a future optimization cannot activate unimplemented behavior.

### Copying a serial range

Select a scrape date and enter two inclusive positive whole-number serials within its displayed range. Gaps are skipped. Highlighting and the selection count reflect available records in that dataset and date. With `copy.layout` set to `details`, each job starts with its original number, followed by one labeled field per line and a blank line between jobs. Choose `compact` for one comma-separated line per job. Both formats omit discovery and scrape timestamps while preserving the dashboard columns. Embedded line breaks become spaces. When clipboard permission is denied, the same text is selected for manual copying.

For a space after a particular field name and colon, set `copy.field_key_value_separators` to an object such as `{"district": ": "}`. Its default is an empty object. Other columns use a colon with one space in details mode and no added space in compact mode.

### Watchdog settings

In config.json, recovery.maximum_stall_seconds defaults to 60, recovery.maximum_processing_seconds to 600 and recovery.publication_reserve_seconds to 180. A stall threshold must be at least 5 seconds and no greater than the processing limit. Processing is capped at 900 seconds. The publication reserve accepts 180–480 seconds, with processing plus reserve capped at 1,080 seconds. The 20-minute job measures elapsed setup time from its first step and shortens the worker budget if necessary. The reserve covers offline recovery, checkpoint verification, validation and deployment. GitHub service latency can exceed the reserve. The optimization.memory_safety_limit_mb setting accepts 256–2,048 MiB and defaults to 1,024.

### Validation and isolated records

Configuration diagnostics identify schema paths and expected types without echoing source values. An enabled source must return JSON with an application/json or application/*+json media type. The collector validates declared and received size separately. The workflow validates scheduler metadata, identity aliases, ledger dates, expiry and serial counters before reserving a source request.

Invalid-record counts are recorded per dataset in scraper-state/data/scheduler.json. Logs include source or batch position for the first 20 rejected records per dataset and execution. Required-field diagnostics reference the configured field index. An incomplete batch cannot clear earlier records in replacement mode. Only record validation failures can be skipped inside an ingestion savepoint. Ledger corruption and checkpoint conflicts abort the affected operation.

### Performance and storage

The dashboard starts windowing at 1,000 records by default. Set optimization.frontend_virtualization_threshold between 25 and 5,000. The complete active date remains selectable, including rows outside the viewport. Date files are verified once per snapshot, with at most three IST dates for a 48-hour window. Each new snapshot refreshes those partitions together. Inactive tabs reconcile on return.

The worker stops cooperatively at 90% of its configured memory budget or below optimization.minimum_free_disk_mb (128 by default, up to 4096). Disk-backed projections have a separate 128 MiB cap. The registry count and ledger bytes appear in the run summary. Expired IDs and Git history accumulate. Review capacity before the 16 MiB ledger, 8 MiB site archive, 96 MiB outstanding artifact or 512 MiB repository operating budget is reached. Retain the identity registry and daily counters during any storage migration.

The [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) include a 1 GB published site and a soft 100 GB monthly bandwidth allowance. GitHub [blocks individual Git files over 100 MiB](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github).

Anonymous GET sources with compatible quoted hexadecimal ETags can return 304. Validators are scoped to source and processing settings. A 304 consumes one request, preserves existing timestamps and still permits cleanup. Authenticated requests and POSTs use ordinary responses. The source spool is closed after extraction. The existing manually supplied saved dataset is separate.

Open **Actions → Test JSON platform → Run workflow** to run the benchmark from GitHub. The benchmark measures reverse iteration, transaction batches and duplicate replay against in-memory SQLite. It excludes downloads, Git, Pages and browser costs.
