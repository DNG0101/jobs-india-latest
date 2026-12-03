"""Run the collector from the repository root with python -m src.main."""
import argparse
import http.client
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

from .api_client import allow_request, download
from .config import load_config
from .extractor import digest, extract, project
from .state import STATE, ingest, write_json


def main(live):
    config = load_config()
    zone = ZoneInfo(config["timezone"])
    now = int(time.time())
    state = json.loads(STATE.read_text()) if STATE.exists() else {"version": 1, "sources": {}}
    if state["version"] != 1:
        raise ValueError("Unsupported state version")
    scope = Path("webbuild/url.txt").read_text().strip()
    output = {}
    failed = False
    run_id = os.getenv("GITHUB_RUN_ID", "")
    for name in ("saved", "live"):
        spec = config[name]
        scope_key = digest([scope if name == "saved" or spec.get("adapter") == "remotive" else "", spec.get("url"), spec["identity"], spec["fields"], spec.get("records_path")])
        bucket = state["sources"].get(name)
        if bucket is None or bucket["scope"] != scope_key:
            bucket = {"scope": scope_key, "seen": {}, "counters": {}, "records": {}}
            state["sources"][name] = bucket
        ingest(bucket, [], now, zone)
        if name == "saved":
            saved = json.loads(Path("build/direct-jobs.json").read_text())
            times_path = os.getenv("SAVED_TIMES")
            timestamps = json.loads(Path(times_path).read_text()) if times_path else {}
            ingest(bucket, project(saved, spec), now, zone, replace=True, timestamps=timestamps)
        elif live and (not run_id or bucket.get("last_run") != run_id):
            if not allow_request(state, spec["url"], now):
                print("Remotive request allowance reached. Publishing the current checkpoint.")
            else:
                try:
                    body = download(spec["url"])
                    batch = extract(json.loads(body), spec)
                    now_live = int(time.time())
                    ingest(bucket, batch, now_live, zone, os.getenv("PREVIOUS_CLEAR") == "true")
                    bucket["last_run"] = run_id
                    if os.getenv("REMOTIVE_RESPONSE_PATH"):
                        Path(os.environ["REMOTIVE_RESPONSE_PATH"]).write_bytes(body)
                    print(f"Fetched one response. Matched {len(batch)} rows.")
                except (HTTPError, URLError, TimeoutError, http.client.HTTPException, OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    failed = True
                    reason = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
                    print(f"::warning::Source update failed ({reason}). Retaining unexpired records.")
        records = sorted(bucket["records"].values(), key=lambda r: (r["day"], r["serial"]))
        output[name] = {"name": spec["name"], "template": spec["copy_template"], "attribution": spec.get("attribution", ""), "records": records}
        if name == "saved":
            # Keep the historical public data file usable by existing readers.
            rows = [dict(r["fields"], company_name=r["fields"].get("company"), locations=r["fields"].get("location")) for r in records]
            write_json("build/direct-jobs.json", rows)
        else:
            rows = [dict(r["fields"], company_name=r["fields"].get("company"), candidate_required_location=r["fields"].get("location")) for r in records]
            write_json("build/jobs.json", rows)
        print(f"{name}: {len(records)} unexpired records")
    output["default_dataset"] = "saved" if config["live"].get("adapter") == "remotive" else "live"
    output["timezone"] = config["timezone"]
    write_json("build/records.json", output)
    write_json(STATE, state)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"source_failed={str(failed).lower()}", file=out)
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    main(parser.parse_args().live)
