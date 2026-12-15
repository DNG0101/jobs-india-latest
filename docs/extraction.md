# JSON extraction and serial order

For a new dataset, select the generic adapter in config.json. Keep scraping paused while editing, then run configuration validation. The collector checks the actual shape of each received document before it accepts records.

| Response shape | records_path | record_structure | Candidate records |
| --- | --- | --- | --- |
| Root array of jobs | empty string | array | Each array element |
| One root job object | empty string | object | The root object |
| Nested job list | data.jobs | array | Each element of the selected list |
| One nested job | data.job | object | The selected object |
| Object keyed by district | data.prices | map | One member per district |
| Groups under dynamic keys | groups.*.jobs | array | All jobs across the selected groups, in receive order |

The default auto mode treats an array as a list and an object as one record. Choose map explicitly when the object's members are the records. A numeric path component selects an array position. Dotted record paths accept a whole-component wildcard; field and identity paths select individual values. A path starting with a slash uses literal JSON Pointer components, including numeric array indexes. For example, /place.name selects a key containing a period. Escape a slash as ~1 and a tilde as ~0.

## Jobs example

For a response containing data.jobs and a source row with id, title, company.name and location, set these values inside the existing extraction section:

```json
{
  "records_path": "data.jobs",
  "record_structure": "array",
  "fields": {
    "Job title": "title",
    "Company": "company.name",
    "Location": "location",
    "Experience": "experience"
  },
  "identity_fields": {"job_id": "id"},
  "required_fields": ["Job title", "Company"],
  "missing_value": null,
  "skip_invalid_records": true
}
```

In deduplication, set identifier_priority to ["job_id", "fingerprint"] and fingerprint_fields to ["Job title", "Company", "Location"]. The fields mapping controls the output names and their display and copy order. For the Java Developer example, the first three values are Java Developer, Example Company and Hyderabad. Experience remains null. A configured string placeholder can be used for missing optional values. A missing required value is rejected before applying any placeholder. Numeric zero and boolean false are preserved.

## District prices example

For {"prices":{"Hyderabad":8200,"Warangal":8150}}, use records_path prices, record_structure map, fields {"District":"$key","Price":"$value"} and identity_fields {"district":"$key"}. Set the identifier priority and fingerprint fields to match these names. With object-valued prices, map a field such as rate.22k relative to the member value. $key selects the enclosing map's member name. $value selects the complete current value. For a changing price series, include a business date in the identity when each day should produce another record.

## Order, validation and limits

The collector traverses array elements and object members in the order they occur in the received JSON. It writes projected candidates to a temporary file and then reads them backward, including across wildcard groups. JSON object member order may differ across responses depending on the source. Missing paths and container mismatches reject the response. An empty valid container is accepted; a batch containing only invalid candidates is rejected. With skip_invalid_records enabled, valid rows in a mixed batch can be accepted. A partial batch cannot remove previously accepted rows through replacement.

On an empty day, A, B, C, D, E gives serials 1–5 to E, D, C, B, A. If a subsequent response is F, B, G, G, serial 6 goes to G and serial 7 to F. The duplicate B keeps serial 4. Existing records keep their serial, scrape date and original expiry.

The source response is limited to 64 MiB and the projected reverse spool to 128 MiB. The parser validates the complete document before ingestion and materializes one selected record at a time. Each individual record and the bounded checkpoint must fit the runner's memory budget. Spooling requires no additional source requests or external storage.

## Direct job responses

The default public Remotive adapter retains attribution and the listing links supplied by its public API. To process an authorized JSON feed that already provides direct employer URLs, pause scraping, set the documented HTTPS endpoint, method, body, attribution and stable source ID in the existing source section, then merge these settings into config.json. Retain the remaining settings. GET requires a null body. For POST use the provider's documented query payload and any required Actions secret.

```json
{
  "source": {"adapter":"direct_jobs"},
  "extraction": {
    "records_path":"result.results.*.hits",
    "record_structure":"array",
    "fields":{
      "title":"title","company":"company_name","location":"locations","skills":"skills",
      "seniority":"seniority","job_type":"job_type","discovered_on":"discovered_on","url":"url"
    },
    "identity_fields":{"job_id":"id","application_url":"url"},
    "required_fields":["title","company","url"],
    "discovered_on":2
  },
  "deduplication":{"identifier_priority":["job_id","application_url","fingerprint"],"fingerprint_fields":["title","company","location"]}
}
```

The adapter reads the hits in a single complete response. Each eligible hit has a boolean is_blurred value of true, a discovered_on timestamp formatted as YYYY-MM-DD HH:MM:SS, and public fields in _formatted including the direct URL. The adapter extracts supplied fields and skips missing or invalid required data. The browser uses the discovery calendar day for visibility. The ledger still assigns expiry from first collection. An ID can be at the hit level or in _formatted. The adapter does not visit job links.

Use **Jobs scraper timer → validate** before enabling collection. The browser search URL alone supplies neither a POST body nor permission to redistribute job details. Keep the public adapter when only the public API is available. [Remotive public API and attribution requirements](https://remotive.com/remote-jobs/api)

## Live search setup

The live source is POST https://remotive.com/api/v2/jobs/search/. Leave request_body null. The client derives location, language, skills and the operator from source.search_url. Use an array of browser URLs in source.search_url. A single string still works. Location is optional. Search keywords accept one of q, query or search. Extra simple filter names are inferred as facets with hyphens converted to underscores. The dashboard flags these as unverified. An individual /remote/jobs/ or /remote-jobs/ link ending in a slug and numeric ID uses the slug as a title query. The public Remotive link in a hit takes precedence over fallback numeric IDs. Only the requested ID qualifies for that job link. Links sharing the same query share a result group. A short batch containing individual links stops ingestion when ambiguous positions could admit unrelated jobs. Existing records in the same scope are retained. Status marks describe API results before deduplication and dashboard date filters, independently of whether the web page itself is online. The lang filter is optional. Omitting it sends no language restriction. Optional comma-separated lists include skills, experience, employment-type and industry. Values within an experience, employment type or industry group are alternatives. Different groups must match together. Copy the encoded browser address so ampersands in industry names stay encoded as %26. The optional skillsOperator accepts or (default) or and. Each unique query goes into the same requests array, asking for page zero with up to 35 hits per query. No fixed URL count is imposed by the client. Server batch limits, timeouts and response size limits still apply.

The scraper processes all hits in reverse response order across groups. The same job found in multiple searches receives one serial number. Adding or reordering searches preserves eligible jobs. Removing or replacing URLs hides the old collection until the new set returns matches. The empty dashboard links to the first search. A short response with fewer nonzero groups than requested marks the batch partial and prevents replacement cleanup. An empty hits array is a valid group. Missing, malformed or error-bearing groups mark the run partial when other groups are valid. Replacement cleanup stays off for that batch. Unreadable JSON, extra groups and responses with no usable groups stop ingestion. The Actions summary shows each group’s received, valid, filtered and invalid records before deduplication. Positions follow distinct requests in configuration order when all groups arrive. Short responses cannot reliably identify the omitted URL. Reduce the list if the server rejects the batch. Results from other pages are never implied. It does not substitute the generic public feed or import saved files in direct_jobs mode.

With authentication_secret_name set to null, the workflow sends neither cookies nor an Authorization header. It needs no GitHub secret for search. Only configure a secret for a source that explicitly requires bearer authentication. Browser access can differ from runner access. A login page, verification response, redirect or HTTP denial is a failed attempt. Never copy session cookies into the repository.

Run Jobs scraper timer → immediate. Check Source API requests, HTTP response status, Valid extracted records, Returning records after expiry and Publication status. Only when a credential is explicitly configured, a missing credential skips the request without using the allowance. A denial stops collection without retries or verification workarounds. No requests are sent to individual job URLs.

Only supplied hits with a boolean true is_blurred and an external _formatted.url qualify. The discovery window on Pages is separate from the 48-hour lifetime. A hit outside the configured calendar window does not appear in the table. The root dashboard, jobs.json and direct-jobs.json now use the same live search dataset. A successful deployment alone does not prove a successful search.
