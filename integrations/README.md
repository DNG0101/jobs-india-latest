# Adding a JSON source

Start with the generic adapter in config.json. Select the array path, map only the fields suitable for publication, choose identity fields stable across runs and set the copy template. Map a business date and district as stable identifiers for price observations. Add a source-specific module under src/ only when mapping cannot express the required filtering. Put source-specific fixtures and regression cases in tests/. Keep request policy and redirects in src/api_client.py.
