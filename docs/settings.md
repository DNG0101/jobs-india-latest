# config.json setting reference

Edit [the root configuration](../config.json) on **main**. Each heading is a JSON section. Values below describe the supplied installation. **Fixed** means the validator enforces the value. **Editable** values must also satisfy the relationships in the [configuration guide](configuration.md). Map entries are user-defined names. JSON booleans and numbers are unquoted.

The top-level `schema_version` is fixed at `1`. An unknown key or an unsupported fixed value fails validation.

## application

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `name` | `"Latest Job Updates"` | Editable | Dashboard heading and dataset label. |
| `record_name` | `"Job"` | Editable | Singular display noun. |
| `record_name_plural` | `"Jobs"` | Editable | Plural display noun used in counts. |
| `timezone` | `"Asia/Kolkata"` | Fixed | Calendar zone for grouping and display. |

## scraping

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Editable | Permit eligible source requests. Pausing keeps cleanup and recovery active. |
| `interval_minutes` | `360` | Editable | Minutes between attempts. Positive multiple of 30. Provider limits take precedence. |
| `eligibility_minutes` | `30` | Editable | Evaluate automatic collection every 30–1440 minutes in 30-minute steps. Maintenance still runs each heartbeat. |
| `last_job_days` | `null` | Editable | **Last no. of days jobs** accepts 1–30 whole calendar days by first scrape date in IST. Today counts as day 1. This overrides the rolling lifetime and the display filter on discovery age. Clear the field to restore both defaults. The next maintenance run recalculates expiry for active rows only, leaving serials and first-scraped times unchanged. Shortening can delete rows. Increasing cannot recover deleted rows or fetch historical pages. |
| `discovered_from` | `null` | Editable | Discover time scrap. Off uses the rolling window. Set YYYY-MM-DD through today (IST) for direct jobs. Future runs accept discoveries from that date inclusive through today before assigning serials. This source filter remains independent of the number of scrape days kept. |
| `maximum_automatic_per_day` | `4` | Editable | Rolling 24-hour attempt budget. 1–48 for direct search, 1–4 for the public feed. Manual requests count towards future automatic attempts. |
| `run_on_initial_setup` | `true` | Editable | Make the first enabled heartbeat eligible immediately. False waits one interval. |
| `maximum_source_requests_per_run` | `1` | Fixed | Upper bound on source calls per eligible execution. |

## source

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `source_id` | `"primary_source"` | Editable | Stable namespace for this source's IDs. Keep it when the same provider continues issuing the same identifiers. |
| `api_url` | `"https://remotive.com/api/v2/jobs/search/"` | Editable | Credential-free HTTPS JSON endpoint. May be empty when paused. |
| `method` | `"POST"` | Editable | GET or POST. GET requires a null request body. |
| `headers` | `{"Accept":"application/json"}` | Editable | Public string header map. Allowed names are Accept, Accept-Language and Content-Type. |
| `query_parameters` | `{}` | Editable | Public query key/value string map appended to the request. |
| `request_body` | `null` | Editable | For the configured search, null generates the POST body from search_url. Other endpoints accept a JSON body or null. |
| `authentication_secret_name` | `null` | Editable | Repository Actions secret containing a bearer token. Use null for anonymous access or a name matching SOURCE_[A-Z0-9_]+. |
| `adapter` | `"direct_jobs"` | Editable | Use generic for your mapping, remotive for the public feed, or direct_jobs for an authorized search response. See [the response contract](extraction.md#direct-job-responses). |
| `search_url` | `India skills search (see config.json)` | Editable | Array of Remotive search and numeric-ID job URLs. Search filters include optional location, lang, skills, skillsOperator, experience, employment-type and industry. A single URL string also works. The live search sends these filters in the POST body. The legacy public feed filters locally. |
| `attribution` | `"Source: Remotive"` | Editable | Public source credit shown on the site. |

## extraction

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `records_path` | `"result.results.*.hits"` | Editable | Path to the record container. Empty selects the root. Dotted paths and JSON Pointer are supported. |
| `record_structure` | `"array"` | Editable | auto, array, object or map. Use map to process each object member as a record. |
| `reverse_source_order` | `true` | Fixed | Process the last received candidate first. |
| `fields` | `{"title":"title","company":"company_name","location":"locations","skills":"skills","seniority":"seniority","job_type":"job_type","discovered_on":"discovered_on","url":"url"}` | Editable | Ordered map of public column names to source paths. These values become public. |
| `identity_fields` | `{"job_id":"id","application_url":"url"}` | Editable | Map of identity names to source paths. Include each mapped identifier in identifier_priority. |
| `required_fields` | `["title","company","url"]` | Editable | List of mandatory public column names. Missing required data makes a row invalid. |
| `missing_value` | `"N/A"` | Editable | Display placeholder for an absent optional value. Use a string or null. |
| `skip_invalid_records` | `true` | Editable | Allow a malformed record to be skipped while valid rows continue. |
| `discovered_on` | `2` | Editable | Saved and direct_jobs discovery window in calendar days. Two includes today and yesterday. Separate from the 48-hour first-scrape lifetime. |
| `previous_clear` | `false` | Editable | True reconciles a complete valid nonempty batch against its previous active set. False appends unique new rows. Identity history survives both modes. |

## deduplication

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Fixed | Check identities before assigning a serial. |
| `scope` | `"global"` | Fixed | Registry scope across runs, dates and expiry. |
| `identifier_priority` | `["job_id","application_url","fingerprint"]` | Editable | Ordered identity names. Source IDs first, application_url next if mapped, fingerprint last. |
| `fingerprint_fields` | `["title","company","location"]` | Editable | Ordered public columns for SHA-256 fallback. Use at least two distinct stable source fields. |
| `allow_expired_jobs_to_reappear` | `false` | Editable | Allow a new 48-hour listing on a fresh live match after expiry. False keeps lifetime suppression. Older configurations default to false. |
| `remember_expired_records` | `true` | Fixed | Keep identity evidence after a record expires. |
| `identifier_retention` | `"permanent"` | Fixed | Duration of identity retention. |
| `update_existing_records` | `true` | Editable | Permit public-field updates on an existing active identity. |
| `refresh_expiry_on_duplicate` | `false` | Fixed | Whether a duplicate can extend the original expiry. |
| `assign_serial_to_duplicates` | `false` | Fixed | Whether a duplicate can consume a daily serial. |

## retention

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Fixed | Apply backend and browser expiry. |
| `hours` | `48` | Fixed | Default lifetime from first acceptance when last_job_days is blank. |
| `type` | `"individual_rolling"` | Fixed | Expire each record independently. |
| `based_on` | `"first_scraped_at"` | Fixed | Timestamp used to calculate expiry. |
| `delete_expired_records` | `true` | Fixed | Remove expired entries from active storage. |
| `delete_empty_previous_date_files` | `true` | Fixed | Omit previous days without active rows from the next public snapshot. |
| `preserve_duplicate_identifiers` | `true` | Fixed | Keep minimal identity evidence after cleanup. |
| `cleanup_when_scraping_disabled` | `true` | Fixed | Continue expiry processing while source collection is paused. |

## serial_number

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `start` | `1` | Fixed | First assigned number for a new IST date. |
| `reset_daily` | `true` | Fixed | Begin a separate daily sequence. |
| `preserve_assigned_numbers` | `true` | Fixed | Keep the number assigned at first acceptance. |
| `reuse_deleted_serial_numbers` | `false` | Fixed | Allow an expired or removed serial to be assigned again. |
| `renumber_after_expiry` | `false` | Fixed | Compact or renumber the remaining rows after expiry. |

## pagination

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Fixed | Offer date navigation. |
| `type` | `"date"` | Fixed | Group pages by calendar date. |
| `default_page` | `"today"` | Fixed | Initial date on opening or reloading the dashboard. |
| `date_order` | `"descending"` | Editable | Order date buttons ascending or descending. |
| `show_today_when_empty` | `true` | Fixed | Keep the current date button even when empty. |
| `hide_empty_previous_dates` | `true` | Fixed | Remove historical dates once their final row expires. |
| `hide_future_dates` | `true` | Fixed | Exclude dates after today. |
| `auto_switch_at_midnight` | `true` | Fixed | Switch the open dashboard to the new IST day at midnight. |
| `fallback_on_date_removal` | `"today"` | Fixed | Destination when the selected historical date disappears. |

## display

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `show_total_records` | `true` | Editable | Show available record totals. |
| `show_date_wise_count` | `true` | Editable | Show each date's active count beside its button. |
| `count_only_unexpired_records` | `true` | Fixed | Count only rows that remain active. |
| `show_available_serial_range` | `true` | Editable | Show minimum and maximum available serial for the selected date. |
| `show_scraped_time` | `true` | Editable | Show first-scraped time in each row. |
| `show_expiry_time` | `false` | Editable | Show each row's expiry time. |
| `show_last_successful_update` | `true` | Editable | Show the last successful API scrape time. |
| `show_partial_update_status` | `true` | Editable | Show a partial-publication indicator when applicable. |
| `show_serial_number` | `true` | Editable | Show consecutive numbers starting at 1 for each filtered date. Database serials remain unchanged. |
| `row_order` | `"serial_ascending"` | Editable | Choose serial_ascending or serial_descending. |
| `auto_refresh_seconds` | `60` | Editable | Seconds between fetches of published Pages data. |
| `expiry_check_seconds` | `1` | Editable | Seconds between fallback expiry checks. The nearest expiry, IST midnight and Pages refresh are scheduled independently. |
| `mobile_responsive` | `true` | Fixed | Use the responsive dashboard layout. |

## copy

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Editable | Enable copying records from the dashboard. |
| `range_selection` | `true` | Editable | Show inclusive From/To controls. False selects the available date rows without boundaries. |
| `include_serial_number` | `true` | Fixed | Prefix each copied record with its original serial. |
| `include_column_names` | `true` | Fixed | Repeat public field names on every copied line. |
| `include_separate_header` | `false` | Fixed | Emit an additional column-heading line. |
| `include_date_heading` | `false` | Fixed | Add a date heading to copied text. |
| `include_extra_message` | `false` | Fixed | Append an extra message to the copied data. |
| `include_internal_metadata` | `false` | Fixed | Include internal operational metadata in copied text. |
| `layout` | `"details"` | Editable | Use details for one labeled field per line and a blank line between jobs, or compact for comma-separated rows. Both omit discovery and scrape timestamps. Older configurations default to compact. |
| `serial_separator` | `"."` | Fixed | Compact mode only. Text immediately after the serial. |
| `field_separator` | `","` | Fixed | Compact mode only. Text between consecutive fields. |
| `key_value_separator` | `":"` | Fixed | Compact separator. Details mode adds one space by default. |
| `record_separator` | `"\n"` | Fixed | Compact separator between copied rows. The JSON newline escape produces one line per record. |
| `preserve_original_serial_numbers` | `true` | Fixed | Preserve the on-screen S.No. in copied output, even when copying only part of the list. |
| `skip_expired_records` | `true` | Fixed | Exclude records expired at selection time. |
| `normalize_embedded_newlines` | `true` | Fixed | Replace embedded line breaks so each value occupies one line. |
| `clipboard_fallback` | `true` | Fixed | Offer selectable plain text when browser clipboard access fails. |
| `field_key_value_separators` | `{}` | Editable | Map a public column to a colon followed by zero to eight spaces, for example {"district":": "}. |

## safety

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `strict_config_validation` | `true` | Fixed | Check config keys, types and cross-setting constraints. |
| `record_error_isolation` | `true` | Fixed | Catch individual validation failures at record boundaries. |
| `batch_error_isolation` | `true` | Fixed | Roll back an incomplete batch while retaining consistent earlier batches. |
| `atomic_transactions` | `true` | Fixed | Commit identity, serial and active row together. |
| `validate_state_integrity` | `true` | Fixed | Verify checkpoint and ledger consistency. |
| `validate_before_publication` | `true` | Fixed | Check public snapshot contents before deployment. |
| `preserve_last_known_good_state` | `true` | Fixed | Retain the latest verified checkpoint on failure. |
| `graceful_shutdown` | `true` | Fixed | Attempt controlled stop and finalization on supported signals. |
| `tls_verification` | `true` | Fixed | Verify source TLS certificates. |
| `allow_automatic_redirects` | `false` | Fixed | Follow HTTP redirects automatically. |
| `source_request_retries` | `0` | Fixed | Number of automatic same-execution source retries. |
| `connection_timeout_seconds` | `15` | Editable | Maximum seconds for connection setup, bounded by overall timeout. |
| `read_timeout_seconds` | `60` | Editable | Maximum seconds for an individual read, bounded by overall timeout. |
| `overall_request_timeout_seconds` | `120` | Editable | Total source request deadline in seconds, at most 180. |
| `maximum_response_size_mb` | `64` | Editable | Maximum wire payload in MiB, up to 64. |
| `maximum_decompressed_size_mb` | `64` | Editable | Maximum inflated response in MiB, up to 64. |
| `maximum_json_depth` | `64` | Editable | Maximum permitted JSON nesting depth, up to 128. |

## optimization

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Fixed | Use the resource-bounded processing implementation. |
| `stream_response` | `true` | Fixed | Read the HTTP body in bounded chunks. |
| `use_disk_spooling` | `true` | Fixed | Spool response data to temporary disk. |
| `incremental_json_parsing` | `true` | Fixed | Parse the bounded JSON document incrementally. |
| `indexed_duplicate_detection` | `true` | Fixed | Use indexed duplicate registry lookups. |
| `indexed_retention_cleanup` | `true` | Fixed | Use an index to find expired rows. |
| `adaptive_batch_size` | `true` | Editable | Allow processing batch size to adapt within the configured bounds. |
| `default_batch_size` | `100` | Editable | Starting number of records in a processing batch. |
| `minimum_batch_size` | `25` | Editable | Lower bound for adaptive batch size. |
| `maximum_batch_size` | `1000` | Editable | Upper bound for adaptive batch size, at most 10,000. |
| `minimum_free_disk_mb` | `128` | Editable | Minimum free workspace and temporary disk in MiB, 128 to 4096. |
| `memory_safety_limit_mb` | `1024` | Editable | Worker memory budget in MiB, 256 to 2048. The watchdog stops at 90 percent. |
| `avoid_redundant_writes` | `true` | Fixed | Skip redundant state writes where possible. |
| `compact_json` | `true` | Fixed | Use compact published JSON. |
| `frontend_virtualization` | `true` | Editable | Window large tables in the browser. Range copying still covers the full date. |
| `frontend_virtualization_threshold` | `1000` | Editable | Row threshold for large-table windowing, 25 to 5000. |
| `prevent_overlapping_frontend_requests` | `true` | Fixed | Serialize background dashboard fetches. |

## recovery

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Fixed | Enable checkpoint-based recovery. |
| `allow_partial_success` | `true` | Fixed | Keep successfully committed batches on partial processing failure. |
| `publish_partial_results` | `true` | Fixed | Allow validated partial data into the published snapshot. |
| `remote_checkpointing` | `true` | Fixed | Persist confirmed checkpoints on the state branch. |
| `checkpoint_batch_size` | `100` | Editable | Record threshold for a checkpoint, at least 25. The time threshold can fire first. |
| `checkpoint_interval_seconds` | `30` | Editable | Seconds between checkpoints during processing, at least 10. The record threshold can fire first. |
| `flush_pending_records_on_error` | `true` | Fixed | Try to flush valid pending work during controlled failure. |
| `recover_from_last_checkpoint` | `true` | Fixed | Restore the last consistent durable checkpoint. |
| `independent_publication_recovery` | `true` | Fixed | Allow offline publication recovery. |
| `internal_operation_max_retries` | `3` | Fixed | Bounded retry count for eligible internal operations. |
| `publication_max_retries` | `3` | Editable | Ordinary retries per content digest, up to five. One final delayed recovery probe follows. |
| `retry_backoff_seconds` | `5` | Editable | Base delay in seconds for retryable operations, up to 30. |
| `exponential_backoff` | `true` | Fixed | Increase delay on subsequent retry attempts. |
| `retry_jitter` | `true` | Fixed | Vary delay slightly to spread retry timing. |
| `watchdog_enabled` | `true` | Fixed | Supervise progress and stop a stuck worker. |
| `maximum_stall_seconds` | `60` | Editable | Stall timeout in seconds, from five up to the processing deadline. |
| `maximum_processing_seconds` | `600` | Editable | Processing deadline in seconds, at most 900. |
| `publication_reserve_seconds` | `180` | Editable | Finalization budget in seconds, 180 to 480. Processing plus reserve cannot exceed 1080. |

## circuit_breaker

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Editable | Enable suspension after qualifying repeated source failures. |
| `consecutive_source_failure_threshold` | `3` | Editable | Consecutive qualifying failures needed to open the circuit. |
| `cooldown_minutes` | `60` | Editable | Minutes to suspend requests after opening. A longer Retry-After still applies. |

## publishing

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Editable | Permit Pages deployment. Keep enabled to publish cleanup while scraping is paused. |
| `publish_only_public_fields` | `true` | Fixed | Export only approved public fields and display metadata. |
| `deploy_on_public_data_change` | `true` | Fixed | Use changes in the public digest to decide routine deployment. |
| `generate_date_index` | `true` | Fixed | Generate the date navigation index with the snapshot. |
| `retry_pending_publication` | `true` | Fixed | Keep pending deployment available for later recovery. |

## logging

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | Fixed | Enable operational logging. |
| `level` | `"INFO"` | Fixed | Workflow log level. |
| `log_sensitive_values` | `false` | Fixed | Allow sensitive values in logs. |
| `log_full_api_response` | `false` | Fixed | Include the complete source payload in logs. |
| `workflow_summary` | `true` | Editable | Write operational summaries to the GitHub Actions run. |
| `performance_metrics` | `true` | Editable | Include measured performance metrics in the summary. |

## future_integrations

| Setting | Supplied value | Rule | Meaning |
| --- | --- | --- | --- |
| `collage_generation_enabled` | `false` | Fixed | Reserved collage integration. |
| `whatsapp_enabled` | `false` | Fixed | Reserved WhatsApp integration. |
| `telegram_enabled` | `false` | Fixed | Reserved Telegram integration. |
| `discord_enabled` | `false` | Fixed | Reserved Discord integration. |
