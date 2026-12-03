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
