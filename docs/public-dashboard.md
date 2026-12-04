# Public snapshots and date navigation

The Pages artifact contains the frontend and approved public JSON. Its data directory contains dates.json, public_config.json, status.json and one YYYY-MM-DD.json file per occupied IST scrape date. Each record carries its dataset, serial number, scrape date, ISO UTC first-scrape and expiry times, configured public fields, and a display flag for legacy serial collisions. The root records.json, direct-jobs.json, jobs.json and date-window.json feeds are retained for existing readers. The dashboard uses the partitioned files.

The publisher builds a fresh artifact, checks each record's date, serial uniqueness within its dataset, and 48-hour expiry, then writes only configured public fields. The date index names a content-derived snapshot and contains SHA-256 hashes for the public configuration, status and each date file. All partitions of a snapshot carry its version. Identical inputs produce identical files. As publication exposes the status artifact, “Published” means that snapshot was served by Pages; a source scrape can have a different status or timestamp.

The browser downloads the index and verifies every referenced file before replacing the displayed snapshot. Reading all occupied dates together makes the date counts and range table consistent as records expire. On a missing, corrupt or mismatched file it keeps the last verified snapshot, flags stale data and retries. An initial failure displays an error. If no successful source scrape was recorded, the site says so. The dashboard does not query the source.

Opening or reloading the site selects today in Asia/Kolkata. Today remains a button even at zero. The large total, available serial range, selection count and table refer to the selected dataset and date. A secondary total spans all visible dates in that dataset. Yesterday's selection survives ordinary background checks while it is valid. The page switches to today at IST midnight or when a selected date expires. Future dates are hidden. The saved dataset also respects its configured discovery-date window.

The table follows the public column order. HTTP and HTTPS application links display their full URLs. Invalid URLs and URLs containing credentials stay plain text. On narrow screens, the table scrolls independently of the dashboard controls.

The saved view explains how many unexpired records fall outside the discovery window when the selected date is empty. The last successful API scrape refers to the live dataset. When scraping is enabled, normal and immediate runs check for committed saved-input changes even between API requests. Publication, cleanup and recovery only rebuild from durable records.

The root page opens the live API dataset. When today has zero visible records, a separate table shows the latest earlier scrape date with eligible records for the selected dataset. Select that date to copy its records.
