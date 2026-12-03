"""Synchronize one approved JSON endpoint and the repository's saved job batch."""
import argparse
import hashlib
import http.client
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from collect_india import collect, search_settings

TTL = 48 * 3600
LIMIT = 64 * 1024 * 1024
STATE = Path("data/state.json")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def value_at(obj, path):
    for part in path.split(".") if path else ():
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def extract(payload, config):
    rows = value_at(payload, config["records_path"])
    if not isinstance(rows, list):
        raise ValueError("records_path must select an array")
    if config.get("count_path") and value_at(payload, config["count_path"]) != len(rows):
        raise ValueError("Feed count does not match response length")
    if config.get("adapter") == "remotive":
        rows = collect(payload, *search_settings())
    elif config.get("adapter", "generic") != "generic":
        raise ValueError("Unknown adapter")
    return project(rows, config)


def project(rows, config):
    projected = []
    keys = config["identity"]
    if not keys or any(k not in config["fields"] for k in keys):
        raise ValueError("identity must contain mapped fields")
    for row in reversed(rows):
        fields = {}
        for name, path in config["fields"].items():
            try:
                value = value_at(row, path)
            except KeyError:
                value = None
            fields[name] = value
        if any(fields[k] in (None, "", []) for k in keys):
            raise ValueError("Missing record identity")
        projected.append((digest([fields[k] for k in keys]), fields))
    return projected


def ingest(bucket, projected, now, zone, replace=False, timestamps=None):

    incoming = set()
    for key, values in projected:
        if key in incoming:
            continue
        incoming.add(key)
        if key not in bucket["seen"]:
            first = min(now, timestamps.get(values.get("url"), now)) if timestamps else now
            day = datetime.fromtimestamp(first, zone).date().isoformat()
            serial = bucket["counters"].get(day, 0) + 1
            bucket["counters"][day] = serial
            bucket["seen"][key] = [first, day, serial]
        first, date, serial = bucket["seen"][key]
        if now < first + TTL:
            bucket["records"][key] = dict(first_seen=first, expires=first + TTL, day=date,
                                          serial=serial, fields=values)
    for key, record in list(bucket["records"].items()):
        if now >= record["expires"] or (replace and key not in incoming):
            del bucket["records"][key]


class SingleRequest(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def allow_request(state, url, now):
    host = urlsplit(url).hostname
    if host not in {"www.remotive.com", "remotive.com"}:
        return True
    attempts = state.setdefault("remotive_attempts", [])
    attempts[:] = [stamp for stamp in attempts if now - stamp < 86400]
    if len(attempts) >= 4 or (attempts and now - attempts[-1] < 60):
        return False
    attempts.append(now)
    return True


def download(url):
    if urlsplit(url).scheme != "https":
        raise ValueError("Configure an HTTPS source")
    headers = {"Accept": "application/json", "User-Agent":
               "jobs-india-latest/1.0 (+https://github.com/DNG0101/jobs-india-latest; GitHub Actions)"}
    if os.getenv("SOURCE_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["SOURCE_TOKEN"]
    with build_opener(SingleRequest()).open(Request(url, headers=headers), timeout=45) as res:
        if res.headers.get("cf-mitigated") == "challenge":
            raise ValueError("Source requires verification")
        body = res.read(LIMIT + 1)
        if len(body) > LIMIT:
            raise ValueError("Response exceeds the 64 MiB limit")
        if res.headers.get("Content-Length") and int(res.headers["Content-Length"]) != len(body):
            raise ValueError("Incomplete response")
        return body


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    draft.replace(path)


def main(live):
    config = json.loads(Path("website/platform.json").read_text())
    for name in ("saved", "live"):
        spec = config[name]
        if not spec.get("name") or not isinstance(spec.get("fields"), dict):
            raise ValueError("Dataset needs a name and field mapping")
        if not spec.get("identity") or not set(spec["identity"]) <= spec["fields"].keys():
            raise ValueError("Identity must reference mapped fields")
        placeholders = set(re.findall(r"\{(\w+)\}", spec["copy_template"]))
        if placeholders - {"serial"} - spec["fields"].keys():
            raise ValueError("Unknown field in copy template")
    zone = ZoneInfo(config["timezone"])
    now = int(time.time())
    state = json.loads(STATE.read_text()) if STATE.exists() else {"version": 1, "sources": {}}
    if state["version"] != 1:
        raise ValueError("Unsupported state version")
    scope = Path("website/url.txt").read_text().strip()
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
            saved = json.loads(Path("site/direct-jobs.json").read_text())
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
            write_json("site/direct-jobs.json", rows)
        else:
            rows = [dict(r["fields"], company_name=r["fields"].get("company"), candidate_required_location=r["fields"].get("location")) for r in records]
            write_json("site/jobs.json", rows)
        print(f"{name}: {len(records)} unexpired records")
    output["default_dataset"] = "saved" if config["live"].get("adapter") == "remotive" else "live"
    output["timezone"] = config["timezone"]
    write_json("site/records.json", output)
    write_json(STATE, state)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"source_failed={str(failed).lower()}", file=out)
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    main(parser.parse_args().live)
