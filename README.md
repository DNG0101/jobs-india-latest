# Jobs India Latest

[Open the published site](https://dng0101.github.io/jobs-india-latest/). Choose a dataset and scrape date, enter an inclusive serial range, and select **Copy range**. The page copies plain text to the clipboard; there is no messaging integration. Mobile browsers that decline clipboard access show a selectable text box.

## Operate from GitHub

- **Actions → Jobs scraper timer → Run workflow** makes one HTTPS GET to the configured public JSON endpoint when WORKING is on. The default schedule is every six hours. Download the successful run's raw response artifact within one day.
- **Actions → Publish jobs to Pages → Run workflow** rebuilds from repository state without calling the source. Use this to retry publication after a deployment outage.
- Edit **website/platform.json** to select an endpoint, record array, field mapping, stable identity and copy template. Edit **website/url.txt** for the Remotive search scope. The Remotive adapter applies the URL's supported location and skill settings to its public API.
- The default **Saved direct jobs** view uses **website/search-response.json** and the existing blurred-record, direct-URL and discovery-date rules. Updating this file publishes that batch. **Public Remotive jobs** shows the separate result of the scheduled HTTP request, with links back to Remotive and source attribution.
- Edit **.github/workflows/timer.yml** for WORKING, cron, discovered_on and previous_clear. The discovery window affects the saved job view. previous_clear=true replaces the current batch on success; false accumulates unique records for the same source. Neither mode extends expiry.
- Pages must use the **GitHub Actions** publishing source. Keep the repository public, use standard hosted runners, and allow the workflow token to commit data/state.json on main. Branch rules must allow that write. No user machine, external database, or service subscription is required. For an endpoint requiring a bearer token, set the optional repository secret SOURCE_TOKEN only for its intended host. All published data, raw artifacts and repository history should be suitable for public disclosure.

## Other JSON datasets

Set live.adapter to "generic". For a price response such as `{"data":{"prices":[{"district":"Warangal","date":"2026-12-03","22k":12530,"24k":13669}]}}`, use this live configuration with your own authorized HTTPS endpoint:

```json
{
  "name": "District gold prices",
  "adapter": "generic",
  "url": "https://example.org/prices.json",
  "records_path": "data.prices",
  "fields": {"district":"district","date":"date","22k":"22k","24k":"24k"},
  "identity": ["district","date"],
  "copy_template": "{serial}.district: {district},22k:{22k},24k:{24k}"
}
```

Paths are dot-separated object keys or array indices; an empty records_path selects a top-level array. Optional count_path verifies the declared number of rows. Each field maps a published name to a relative path within the source row. Missing optional fields become null; absent identities reject the batch. Map only fields appropriate for public display. Choose identities and templates the same way for results, announcements or notifications. Include a version or business date in the identity if later updates represent separate events.

## Record lifecycle

The processor validates a complete JSON response, walks matching rows from last to first, and deduplicates by the configured identity. The first accepted occurrence in that traversal wins within a batch. A later successful batch can update fields without changing the original serial, scrape date, or first-seen time. Each dataset and source scope has its own daily sequence in the configured timezone (Asia/Kolkata by default). Serial gaps after expiry are intentional. The range copy includes only visible records in the selected date and dataset.

Each record expires exactly 172800 seconds after its first successful ingestion, independently of discovery or publication date. The browser checks expiry on load, once a second while active, on return to the tab, and before copying. The workflow prunes expired payloads at the next execution. For existing saved search records, the earliest accepted repository snapshot commit is the migration timestamp. The live feed begins its durable first-seen ledger on its first successful run of this version. Changing the source scope creates a new ledger.

data/state.json is the durable checkpoint. It contains active records, daily counters, compact identity fingerprints and first-seen metadata. Retaining identity metadata prevents an old record from reappearing after expiry when the source serves it again. Git history and existing downloads are not erased by display expiry. GitHub Pages is static: the browser enforces visibility between builds. Reload the site to receive newly deployed records.

## Recovery and verification

The shared Pages concurrency group serializes writes and deployments. A successful scrape is checkpointed before upload; replay of the same checkpointed run ID skips the HTTP request. Failed requests, redirects, incomplete bodies, invalid JSON and count mismatches do not replace valid live records. There is no in-run retry, pagination or browser challenge handling. The next eligible execution tries again; this preserves the one-source-request budget. A failed source attempt is recorded as a workflow warning, and the site can still publish saved and unexpired records. Invalid configuration, tests, state writes, conflicting pushes and deployment errors fail visibly. A non-fast-forward push never overwrites a user's edit; rerun against the latest main. For accidental state edits, revert the affected Git commit in GitHub before republishing.

Tests run in Actions before collection. The run summary reports counts; inspect the processing step for source warnings. Use the Git history of data/state.json to audit or restore a checkpoint. Do not periodically delete the ledger: doing so resets duplicate protection. Standard hosted runners in this public repository and static Pages need no paid service. GitHub service limits still apply: each response is limited here to 64 MiB, and state must fit GitHub's file limits. Monitor checkpoint size and repository growth. GitHub schedules are best effort and can be disabled after extended inactivity in public repositories.
