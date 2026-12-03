# Troubleshooting

| Symptom | Check in Actions |
| --- | --- |
| Count stays the same | Inspect the processing step for matched rows, duplicate identities, expiry and the request allowance. Check the selected dataset and date. |
| Source warning | Inspect the HTTP status, source permissions and JSON shape. Unexpired records remain eligible. |
| Budget step fails | Check checkpoint and artifact sizes. Let one-day artifacts expire or reduce the input. |
| Packaging fails | Check that each approved asset and JSON file is present, correctly typed and a regular file. |
| Checkpoint push fails | Confirm the workflow can write main. Rerun against the latest commit after concurrent edits. |
| Site out of date | Check the deploy step and follow the [recovery procedure](recovery.md). |
