# Configuration

Use website/platform.json for dataset names, endpoint, adapter, record path, field mappings, fingerprint keys, timezone and copy template. The generic price example is in the [operating guide](../README.md#other-json-datasets). Use website/url.txt for the existing Remotive search and website/search-response.json for supplied batches.

Use the env section of .github/workflows/timer.yml for WORKING, discovered_on and previous_clear. Its schedule uses UTC. Keeping these paths preserves the existing web editing workflow and the saved-snapshot history reader. A manual timer run applies the same settings as a scheduled run.
