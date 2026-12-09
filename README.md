# Latest Job Updates

[Open the published site](https://dng0101.github.io/jobs-india-latest/). Select a dataset and scrape date, enter an inclusive serial range, then select **Copy range**.

## Operate from GitHub

1. Open [config.json](config.json). The existing public Remotive API, field mapping and India search are supplied. Scraping starts disabled. To activate this source, change only `scraping.enabled` to `true` and commit on main.
2. Set `scraping.interval_minutes` to any positive multiple of 30. The default is 180 minutes. Remotive's rolling four-attempt/24-hour allowance takes precedence.
3. Open **Actions → Jobs scraper timer → Run workflow** to select a manual mode. The default checks normal eligibility. Publication and expiry cleanup continue while source collection is paused.
4. For a new source, edit the source and extraction sections, identity and fingerprint fields, and application labels in config.json. The generic adapter accepts nested arrays and map paths. A blank endpoint is valid with scraping disabled.
5. The supplied search response in website/search-response.json remains a data input for the saved employer-link view. Its discovery window and replace/append mode are now extraction.discovered_on and extraction.previous_clear.

When scraping is paused, a newly committed saved response waits for the next eligible collection. Valid checkpointed jobs keep their serials and original expiry. Cleanup, date indexing, pending deployment recovery and browser expiry filtering continue.

Each eligible collection reads one source response. If it contains 30 rows and reports a total of 7,950, only those 30 rows can be processed by that run. Filtering, duplicates and expiry determine how many appear.

The processor assigns each new identity a daily serial and expires it 48 hours after first collection. The displayed URL is clickable. Date selection and range copying run entirely in the browser. Site inputs are limited to approved frontend files and public JSON. Use only data and endpoints suitable for public redistribution.

## Storage and costs

Standard public Ubuntu runners and Pages operate without a paid service or payment method. Repository budgets cap the checkpoint at 16 MiB, the Pages tar at 8 MiB and outstanding artifacts at 96 MiB. Pages artifacts expire after one day. Live source response spools are temporary and never archived. Source input is capped at 64 MiB. Account-wide storage and public traffic remain outside repository control. No paid fallback or keep-alive activity is configured.

[Configuration, modes and precedence](docs/configuration.md) · [Architecture](docs/architecture.md) · [Troubleshooting](docs/troubleshooting.md) · [Recovery](docs/recovery.md) · [Security](docs/security.md) · [Verification](docs/requirements-traceability.md)

[JSON extraction examples and serial order](docs/extraction.md)

Both datasets now use one SQLite identity registry and one serial sequence per India calendar date. See [Identity and retention](docs/identity-retention.md) for matching priorities, migration of existing numbers and what expires.

The dashboard opens on today in India, including when the selected dataset is empty. Use the dated count buttons to browse earlier records. [Public snapshots and dashboard](docs/public-dashboard.md)

Runtime checkpoints live on the scraper-state branch. Keep application and configuration changes on main. A confirmed checkpoint contains the ledger and scheduler together. See [recovery](docs/recovery.md).
