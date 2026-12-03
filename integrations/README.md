# Adding a JSON source

Start with the generic adapter in website/platform.json. Select the array path, map only the fields suitable for publication, choose identity fields stable across runs and set the copy template. The operating guide contains a full gold-price example. Add a source-specific module under src/ only when mapping cannot express the required filtering. Put source-specific fixtures and regression cases in tests/. Keep request policy and redirects in src/api_client.py.
