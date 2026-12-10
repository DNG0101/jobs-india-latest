# Adding a JSON source

Start with the generic adapter in config.json. Select the array path, map only the fields suitable for publication, choose identity fields stable across runs and set the copy template. Map a business date and district as stable identifiers for price observations. Add a source-specific module under src/ only when mapping cannot express the required filtering. Put source-specific fixtures and regression cases in tests/. Keep request policy and redirects in src/api_client.py.

### Processed data for future consumers

After a public snapshot has been generated, an optional, separate Actions job can call `integrations.snapshot.records("dist", "2026-12-02", "live")`. It receives a list of active public records with original serial numbers, dates, timestamps and configured fields. An absent date returns an empty list. A mixed or damaged snapshot raises an error before a consumer receives any rows. The caller should discard that attempt and reopen a complete deployment. A saved-dataset consumer can apply its own discovery display window.

A future PNG or collage renderer can lay out these rows locally with Pillow on a standard Linux runner. An HTML renderer should escape field values. An authorized WhatsApp, Telegram, Discord or other delivery adapter can consume the same records or generated report through its own opt-in workflow. Keep delivery credentials and delivery state outside the scraper. No integration is scheduled, no image library is installed and no messaging account is required by this interface.
