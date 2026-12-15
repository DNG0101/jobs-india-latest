# Latest Job Updates

GitHub Actions collects one JSON response per eligible run. GitHub Pages shows the accepted records by their first scrape date in India. Your computer can be switched off. [Open the jobs dashboard](https://dng0101.github.io/jobs-india-latest/)

**Already using DNG0101/jobs-india-latest?** Open **Actions → Jobs scraper timer → Run workflow**, select **main**, choose **normal**, and click **Run workflow**. This checks whether collection is due and publishes changes in the same run. You do not need a second workflow. This installation sends one [anonymous search POST](docs/extraction.md#live-search-setup) per eligible run with a 180-minute automatic interval. Look at the current switch before running. [Open config.json](config.json)

## Unlock the DNG0101 dashboard

1. As DNG0101, [create a fine-grained GitHub token](https://github.com/settings/personal-access-tokens/new) with a short expiration. Choose **Only select repositories → jobs-india-latest** and **Repository permissions → Actions → Read and write** for manual scraping. Leave other optional permissions off.
2. On a trusted device, open [the dashboard](https://dng0101.github.io/jobs-india-latest/), enter the token and click **Unlock**. Never put this token in code, chat, workflow inputs or config.json. GitHub verifies the owner on every reload. **Sign out** removes the saved token. Revoke a lost token in GitHub settings.
3. Click **Scrape now** once and use **View runs** to see the result. GitHub accepting a dispatch does not guarantee new jobs. The normal safety limits, retention rules and deduplication still apply. Published changes load automatically.

This prompt only hides the dashboard. The repository, state and published JSON remain public. Review [browser storage risks](docs/security.md) before saving a token. Forks must change the owner ID, login and workflow target in frontend/app.js before using this dashboard.

## Dashboard controls

- **Scrape now** tracks the dispatched GitHub run. The percentage counts completed workflow steps, including skipped steps. It is not a percentage of listings or time. Pages is checked again after deployment. A successful run can leave the job count unchanged.
- **Settings** loads the current configuration. Set the switch, interval in hours, eligibility check in minutes and rolling attempt limit. Save through the owner-only Actions workflow. Wait for confirmation. The underlying 30-minute workflow still performs maintenance. The switch pauses manual collection too.
- **Settings → Discover time scrap** is off by default. Turn it on and type or pick **Discovered from**, then save. Starting with the next scrape, the direct job search accepts new listings with a source discovery date from that day through today in India. This replaces the two-day display window for those jobs. Turning it off restores the usual window for future jobs. Existing jobs keep their original date and expiry. The date does not request older pages or recover expired jobs.
- **Notifications** shows dashboard issues and failures among the last 20 main-branch runs. The list checks GitHub every five minutes while visible and on opening the bell.
- Click **Seniority** or **Job type** in the table header to filter multiple values. Clear, search, select values and apply. Both filters apply together. Date buttons show all available records for each date. Copy and WhatsApp use the filtered rows within the inclusive on-screen S.No. range in the displayed order. Click the **S.No.** or **Discovered on** column heading to sort. Click again to reverse the order.

## Share a selected range on WhatsApp

Choose a date and serial range, then click **WhatsApp** beside **Copy**. Enter a 10-digit Indian mobile number or a full number with country code. **Save and open WhatsApp** opens a draft with exactly the Copy text. Review the recipient and message, then press Send in WhatsApp yourself.

The number stays in this browser’s local storage, including after dashboard sign-out. **Change number** lets you replace it or **Forget number**. Use a trusted browser. Clicking WhatsApp sends the number and message to wa.me in the link, which may remain in browser history. No number is written to GitHub. For long drafts, choose a smaller range or paste the copied text. This manual link does not activate any automated messaging integration.

## Manage browser URLs from the dashboard

Overlapping searches show one copy of each exact listing across all dates. The dashboard uses the earliest active date and stored serial number for matching public fields, including the employer URL and discovery time. Known tracking parameters are ignored. Different job links or other field values stay separate. New exact repeats do not consume a serial number, even if a different search reports a different ID. Stored serials are never reassigned. Each date’s visible jobs are numbered 1 through the visible count after filtering. Sorting moves those numbers with their jobs. Copy and WhatsApp use the same numbers.

After unlocking, click **Browser URLs**. Close the window with **Close** or Escape. Closing does not cancel a queued update. Open an existing link, paste a new search and click **Add URL**, choose **Edit → Save changes**, or confirm **Delete**. Keep at least one URL. To replace the only URL, use Edit. Paste a public HTTPS Remotive search or an individual job page ending in a numeric ID. Location is optional. Each mark shows the last scrape time in IST and eligible hits before deduplication. A new link shows **Not checked** until the next scrape. **No exact match** means the requested ID was absent from the returned page. **Filtered** means no returned match met the inclusion rules. **Unconfirmed** means the server omitted result groups. An unverified filter is passed as an inferred facet and may be ignored or rejected by the server.

 Omit lang to search all languages. You can add lang, skills, experience, employment-type and industry, alone or together. Skills are optional.

**Update dashboard configuration** uses the existing Actions write permission. The owner-only workflow validates one change, checks that config.json has not changed, and pushes a normal commit to main. No Contents write permission is needed on the browser token. **Reload** discards the draft and reads main again. If a save is unconfirmed, check **View URL updates** before retrying. Wait for confirmation before using **Scrape now**. Saving alone does not request jobs.

## Find jobs by serial number or Browser URL

Choose a date and type `1, 8, 9` in **Show S.Nos.** to display just those jobs. Repeated numbers count once. Copy and WhatsApp operate on the visible matches within the selected range. **Show all** clears the serial list. Changing dates clears it too.

Open **Browser URLs** and click a date with its serial numbers. The dashboard opens that date, clears column filters, fills Show S.Nos. and displays the jobs matched by that link. A shared job can appear under several links with the same daily serial. History follows active jobs on their first scrape date, uses the same retention and discovery rules, and updates the numbers as jobs expire. Latest scrape counts can differ from retained matches. Earlier jobs acquire links when seen again in an identifiable response. Incomplete batches with missing positions do not create guesses.

## Combine several Remotive searches

Edit [config.json](config.json) on main. Keep your existing URL inside **source.search_url** and add a comma followed by each additional quoted browser URL before the closing bracket. Here is an example with two searches.

```json
[
  "https://remotive.com/remote-jobs?location=India&lang=en&skills=python",
  "https://remotive.com/remote-jobs?location=India&lang=en&skills=sql%2Cazure&skillsOperator=or"
]
```

Commit changes. For an immediate update choose **Actions → Jobs scraper timer → Run workflow → immediate**. The scheduled run also uses the list. Leave **api_url** unchanged and **request_body** null. One POST asks for all searches. Check **Search result groups received** in the run log to confirm coverage. The service can limit or reject batches. [Search limits and merging](docs/extraction.md#live-search-setup)

## 1. Set up a new public repository

1. On the source repository select **Fork → Create a new fork**, choose a public destination and select **Copy the main branch only**. Use the default branch name **main**. This gives you the application without inheriting another installation's job history.
2. Alternatively, select **+ → New repository**, choose **Public**, create a README to initialize **main**, then open **Settings → Actions → General** and temporarily disable Actions during upload. Download the application's **Code → Download ZIP**, extract it in your file manager, then use **Add file → Upload files** to upload the contents of the extracted folder directly to the repository root. Include the hidden **.github/workflows/** folder. For a missing workflow, use **Add file → Create new file**, enter its full path, paste the original file and commit. Confirm **config.json**, **src/**, **frontend/**, **tests/** and all six workflow files are present. If GitHub limits a single upload, upload in groups preserving the directory structure.
3. Before enabling Actions in the copy, open **config.json → Edit this file** (pencil), change **scraping.enabled** to the JSON boolean **false** and select **Commit changes** on **main**. An unconfigured installation may also use an empty **source.api_url**. Each later edit uses the same pencil and commit steps.
4. Under **Settings → Actions → General**, enable Actions and permit the GitHub-owned actions used by the workflows. On a fork, open **Actions** and enable workflows if prompted. The workflow requests contents write for checkpoints, Actions read for artifact inventory, Pages write and identity-token write for deployment. Allow those operations under your organization's policies and permit the workflow to create and update **scraper-state**. Tests use contents read. No personal access token is needed.
5. Open **Settings → Pages → Build and deployment → Source**, select **GitHub Actions**. The repository already supplies its deployment workflow. Under **Settings → Environments → github-pages**, allow deployment from **main**. Required reviewers there will pause automatic deployment for approval.
6. Open **Actions → Test JSON platform → Run workflow → main → Run workflow**. Open the resulting run and check the **verify** job, including its test totals. These tests use controlled data.
7. **New installation only:** open **Actions → Initialize empty state → Run workflow**, select **main**, type **NEW**, then run it. Wait for green. Under **Code → branch selector → scraper-state → data**, verify the ledger, manifest and scheduler exist. If an existing installation loses its branch, restore its known-good checkpoint. Starting over would lose duplicate history.

## 2. Configure your source

On **main**, edit [config.json](config.json). Keep scraping paused while changing mappings. Only publish information the provider permits you to redistribute.

| Setting | What to enter |
| --- | --- |
| source.adapter and source.api_url | Use **generic** and the HTTPS endpoint that returns JSON for your dataset. For the optional **remotive** adapter, the API URL fetches the public feed and **source.search_url** describes the location and skills filter. |
| source.method, headers, query_parameters, request_body | Select GET with a null body, or POST with the provider's documented JSON body. Put only public negotiation headers and public parameters here. |
| extraction.records_path and record_structure | For a response shaped like the example below, use **data.jobs** and **array**. A root array uses an empty path. |
| extraction.fields | Map each public column name to its source path. The order of this object sets the copy order. Include the application URL when the source provides it. |
| extraction.identity_fields and deduplication | Map a reliable source ID and, when available, the URL. Include those names in **identifier_priority**, ending with **fingerprint**. Choose at least two distinct stable mapped fields for **fingerprint_fields**. |
| scraping.interval_minutes | Enter a positive multiple of 30. For instance, **60** means hourly eligibility and **360** means every six hours. |
| source.authentication_secret_name | Keep **null** for this anonymous search. No secret or browser session is needed to send the request. For a supported bearer-token source, open **Settings → Secrets and variables → Actions → Secrets → New repository secret**. Name it, for example, **SOURCE_FEED_TOKEN**, paste the token as its value, and enter only the secret name in config.json. |

For example, an authorized jobs endpoint might return this response.

```json
{"data":{"jobs":[{"id":"J101","title":"Java Developer","company":{"name":"Example Company"},"location":"Hyderabad","application_url":"https://example.org/jobs/J101"}]}}
```

For this response use the following **edits inside the existing sections**. Keep their other settings. The endpoint below is an illustrative address to replace with your provider's JSON endpoint.

```json
{
  "source": {"adapter":"generic","source_id":"example_jobs","api_url":"https://example.org/api/jobs","method":"GET","request_body":null,"attribution":"Example Company"},
  "extraction": {
    "records_path":"data.jobs","record_structure":"array",
    "fields":{"job_title":"title","company":"company.name","location":"location","job_url":"application_url"},
    "identity_fields":{"job_id":"id","application_url":"application_url"},
    "required_fields":["job_title","company"]
  },
  "deduplication":{"identifier_priority":["job_id","application_url","fingerprint"],"fingerprint_fields":["job_title","company","location"]}
}
```

For a second example, suppose a generic endpoint returns `{"prices":{"Hyderabad":8200,"Warangal":8150}}`. Choose a distinct **source_id** for the price feed and change the following settings. The district comes from the key. This example treats each district as a single identity. For daily observations, choose a source with a stable district-and-date identifier.

```json
{
  "extraction":{"records_path":"prices","record_structure":"map","fields":{"district":"$key","price":"$value"},"identity_fields":{"district_id":"$key"},"required_fields":["district","price"]},
  "deduplication":{"identifier_priority":["district_id","fingerprint"],"fingerprint_fields":["district","price"]}
}
```

[Extraction examples](docs/extraction.md) · [Every config setting](docs/settings.md) · [Operating rules and limits](docs/configuration.md)

For an authorized endpoint returning search hits with employer links, use the [direct job mapping](docs/extraction.md#direct-job-responses). The supplied public feed publishes Remotive listing links. The footer identifies the active source.

## 3. Validate, enable and run

1. Commit the configured file with scraping paused. Open **Actions → Jobs scraper timer → Run workflow → main**, choose **validate**, and run. This checks configuration offline. The first eligible request checks the real response structure.
2. Set **scraping.enabled** to **true** and commit. The config change triggers a normal timer run. Open **Actions** and inspect that run before requesting another.
3. To start manually, open **Jobs scraper timer → Run workflow** on **main**. Choose **normal** to follow the interval or **immediate** to request collection before the interval elapses. Choose **immediate** for an on-demand search. It still respects the one-minute gap, server cooldowns, disabled scraping and pending publication. Start a new workflow rather than rerunning a completed job. Check **Source API requests** and **New accepted records** in the summary.
4. Open the run's **Summary** and its **heartbeat / publish** job. Compare **source API requests**, **total source records**, **invalid**, **duplicates**, **new accepted**, and the separate **publication status**. A successful scrape can add zero jobs. A completed Pages deployment makes changes visible at **Settings → Pages → Visit site**, normally `https://USERNAME.github.io/REPOSITORY/`.

## 4. Check what visitors see

| Check | How to verify it |
| --- | --- |
| Today's page | Open or refresh the root Pages URL. Today's date in Asia/Kolkata is selected even with zero records. If another date shows **(5)**, click it to see those five. The selected-day count and the all-dates count can differ. |
| Date pagination and serials | Choose a date button. Only that date's rows appear. New identities receive serials in reverse response order and later arrivals continue the sequence for that day. The dashboard closes gaps in that sequence after expiry and filtering. |
| Counts | Compare the date button with the available rows on that date. If only stored serials 6 and 7 remain, the dashboard shows 1 and 2. |
| Copy | Enter two inclusive positive whole serial numbers for the selected date. Check the selected count, click **Copy**, then paste into a text box. Each job has its displayed S.No. and one labeled field per line. A blank line separates jobs. Discovery and scrape times stay on the website. When jobs expire, a custom range follows the surviving jobs or clears if they are no longer contiguous. |
| Duplicates | Compare two eligible runs whose responses include the same stable ID. Check the duplicate count and verify the original date, serial and expiry are preserved. The automated suite also exercises replay with mocked data. |
| Returning jobs | Keep `deduplication.allow_expired_jobs_to_reappear` false for date isolation. A job belongs only to its first scrape date in India. Repeat observations never renew its 48 hours or take another daily serial. Each date opens in ascending serial order, starting at 1 for the first new job. Expiry may leave gaps. Select a date to see only its jobs. |
| Last no. of days jobs | Open **Settings**, enter 1–30 and save. Use 2 for today and yesterday by first scrape date in IST. A job first scraped on 14 December expires at the start of 16 December. The next maintenance run applies the window to active jobs, even when scraping is paused. Shortening removes older jobs and increasing cannot restore them. The optional discovery start still filters incoming jobs. |
| Individual expiry | Leave the days input blank for the original discovery window and rolling expiry. With the scrape-time column visible, compare the row's first scrape time with the same time 48 hours later. The open dashboard hides it at expiry. The backend removes it at cleanup. The last expiry on a historical date removes that button. Today's button stays visible. |

**Which jobs appear?** The current live search shows eligible employer URLs from the first response only. The optional legacy public-feed adapter separates saved direct listings from public API results. Public listings do not have that flag and cannot fill the direct view. The live dataset reads one public API response. A reported total of 7,950 with 30 rows in that response gives the collector at most those 30 candidates. The saved Remotive dataset uses the supplied **website/search-response.json** for employer links and applies its discovery window. Its URLs must be present in the supplied data. A saved response is input for eligible processing. Republishing a checkpoint does not import a new response. [Saved and live dataset details](docs/public-dashboard.md)

## 5. Make changes and recover from failures

| What you want | GitHub steps |
| --- | --- |
| Change frequency | Edit **scraping.interval_minutes** on **main** and commit. The next eligibility check uses the new interval and the last attempted scrape. |
| Pause source requests | Set **scraping.enabled** to **false** and commit. Keep Actions enabled for cleanup, pending publication and recovery. |
| Recover committed data | **Actions → Recover jobs from checkpoint → Run workflow → main → Run workflow**. Recovery validates the last durable checkpoint and rebuilds its public data offline. |
| Retry a Pages publication | **Actions → Publish jobs to Pages → Run workflow → main → Run workflow**. This deploys from the checkpoint. Check the deployment acknowledgement in the run summary. |
| Investigate a red run | Open **Actions → failed run → failed job**, expand the first red step and read its error code and summary. For config failures, correct the named field. For 401/403, check credentials and source authorization. For 429, wait for the indicated retry time. For Pages permission errors, revisit setup steps 4–5. For state corruption, keep the registry and restore the complete verified checkpoint. [Troubleshooting](docs/troubleshooting.md) · [Recovery instructions](docs/recovery.md) |
| Understand zero new rows | Check the dataset, selected IST date, request count and admission result, source filters, discovery window, duplicates and expiry. A skipped run may still publish cleanup. A failed transfer has no new rows to publish. |

## GitHub scheduling, storage and cost

The timer wakes at minutes 07 and 37 UTC each hour. GitHub schedules are best effort and can be delayed or dropped. Public repositories can have schedules disabled after 60 days without repository activity. Check the workflow page for **Enable workflow**. By default automatic Remotive runs wait if the last four attempts occurred within 24 hours. Use higher limits only for direct search with explicit source permission. Manual requests count toward that budget and restart the interval, so they may delay the next automatic collection. [Remotive recommends at most four daily requests](https://github.com/remotive-com/remote-jobs-api#request-rate-limiting). Use manual refresh sparingly. A missed heartbeat never creates a backlog of source requests. [GitHub scheduled events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

The **main** branch holds code and configuration. **scraper-state** holds the SQLite ledger, permanent identity hashes and scheduler in Git. Both branches of a public repository are public. Only frontend files and approved public data go into the Pages artifact. Expiry removes active data while prior commits, downloaded files and cached copies can remain. Losing a runner can lose work after the last confirmed remote checkpoint.

The workflows use standard public Linux runners, short-lived artifacts and repository storage. Operating caps include 16 MiB for the ledger, 8 MiB for the site archive, 96 MiB for outstanding artifacts and 512 MiB for repository size. The registry and Git history grow. Check resource-limit errors before rerunning. Account-wide usage and GitHub service limits still apply. [Repository budgets](docs/configuration.md) · [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) · [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)

[Architecture](docs/architecture.md) · [Identity and retention](docs/identity-retention.md) · [Security](docs/security.md) · [Test coverage](docs/requirements-traceability.md) · [Release evidence and limitations](docs/verification.md)

### Performance and output checks

**Actions → Test JSON platform** measures synthetic ingestion, replay and expiry without contacting Remotive. The 5,000-job replay benchmark prints the first insertion time, the median of five replays and a combined SHA-256 digest of the eight public JSON files. Compare the digest on the same fixture before comparing timings. Runner speed varies.

After GitHub verifies the owner, the browser checks the latest date index and public settings. It keeps up to 8 MiB of verified public date files in a separate IndexedDB cache. Each restored file must match the current manifest hash. Missing or damaged files are fetched again. Storage failure falls back to ordinary downloads. Sign out clears the cache. The page still needs a connection to authenticate and verify the latest manifest on a fresh visit. An open page retains its last verified snapshot during a temporary outage and filters out expired jobs.

Date counts and URL history cover all retained dates, so the page still verifies all date files before switching snapshots. Filtering and sorting reuse the current date's numbered rows. The cache is invalidated on data, dataset, date, filter or expiry changes. The SQLite replay shortcut applies only to byte-identical visible records with matching identity aliases. Changed, hidden and incomplete records follow the normal reconciliation path.
