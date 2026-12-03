"""Publish matching jobs from Remotive’s public API."""
import json
from datetime import datetime
import os
import re
import ssl
import sys
import time
from http.client import IncompleteRead, RemoteDisconnected
from tempfile import NamedTemporaryFile, TemporaryDirectory
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen


SEARCH_FILE = Path(__file__).resolve().parents[1] / "website" / "url.txt"


def search_settings():
    url = SEARCH_FILE.read_text(encoding="utf-8").strip()
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc, parsed.path.rstrip("/")) != ("https", "remotive.com", "/remote-jobs"):
        raise ValueError("website/url.txt must contain one Remotive remote-jobs search URL")
    query = parse_qs(parsed.query)
    operator = query.get("skillsOperator", ["or"])[0].lower()
    if operator not in {"or", "and"}:
        raise ValueError("skillsOperator must be or or and")
    skills = {tag.strip().casefold() for value in query.get("skills", [])
              for tag in value.split(",") if tag.strip()}
    location = query.get("location", ["India"])[0].strip().casefold()
    if query.keys() - {"location", "lang", "skills", "skillsOperator"}:
        raise ValueError("Unsupported search URL filters")
    return location, skills, operator


def collect(payload, location, skills, operator):
    rows = payload["jobs"]
    if not isinstance(rows, list) or payload.get("job-count", len(rows)) != len(rows):
        raise ValueError("Incomplete public API response")
    eligible = {location, "worldwide", "anywhere"}
    if location == "india":
        eligible.update({"asia", "south asia", "apac", "asia pacific", "asia-pacific"})
    jobs = {}
    for row in rows:
        regions = {v.strip().casefold() for v in re.split(r"[,;/|]", row["candidate_required_location"])}
        if eligible.isdisjoint(regions):
            continue
        tags = row.get("tags") or []
        if not isinstance(tags, list):
            raise ValueError("Invalid job tags")
        available = {tag.strip().casefold() for tag in tags}
        if skills and (skills.isdisjoint(available) if operator == "or" else not skills <= available):
            continue
        url = urlsplit(row["url"])
        if url.scheme != "https" or url.hostname not in {"remotive.com", "www.remotive.com"}:
            raise ValueError("Invalid Remotive listing link")
        job = {key: row[key] for key in ("title", "company_name", "url", "job_type", "candidate_required_location")}
        job["skills"] = tags
        jobs.setdefault(row["url"], job)
    return list(jobs.values())


class FeedAccessBlocked(Exception):
    """The upstream service declined this run."""


def fetch(endpoint):
    for attempt in range(3):
        try:
            return read_feed(endpoint)
        except HTTPError as error:
            status = error.code
            defer = error.headers.get("Retry-After") is not None
            challenge = error.headers.get("cf-mitigated") == "challenge"
            trace_id = error.headers.get("cf-ray", "")
            error.close()
            if challenge or status == 403:
                reason = "Verification requested" if challenge else "Access denied"
                trace = f" Request ID: {trace_id}." if re.fullmatch(r"[a-zA-Z0-9-]{1,64}", trace_id) else ""
                raise FeedAccessBlocked(f"{reason} by the public feed (HTTP {status}).{trace}") from None
            if defer or status not in {408, 429, 500, 502, 503, 504} or attempt == 2:
                raise SystemExit(f"Feed returned HTTP {status}. Try again on a later run.") from None
        except (URLError, TimeoutError, IncompleteRead, RemoteDisconnected) as error:
            if isinstance(getattr(error, "reason", None), ssl.SSLError):
                raise SystemExit("Feed TLS verification failed.") from None
            if attempt == 2:
                raise SystemExit("Feed connection failed after three attempts.") from None
        time.sleep(2 ** (attempt + 1))


def read_feed(endpoint):
    headers = {
        "Accept": "application/json",
        "User-Agent": "jobs-india-latest/1.0 (+https://github.com/DNG0101/jobs-india-latest; GitHub Actions)",
    }
    with urlopen(Request(endpoint, headers=headers), timeout=45) as response:
        if response.headers.get("cf-mitigated") == "challenge":
            raise FeedAccessBlocked("Remotive requested verification.")
        if response.headers.get_content_type() == "text/html":
            raise SystemExit("Feed returned a web page instead of job data.")
        return response.read()


def extract_snapshot(path, settings):
    with path.open("rb") as saved:
        payload = json.load(saved)
    jobs = collect(payload, *settings)
    if payload.get("total-job-count", len(payload["jobs"])) != len(payload["jobs"]):
        raise ValueError("Saved response contains fewer rows than the unfiltered feed reports")
    return jobs, len(payload["jobs"])


def direct_batch(payload, matches):
    matched = {job["url"]: job for job in matches}
    batch = {}
    for row in payload["jobs"]:
        job = matched.get(row["url"])
        link = row.get("application_url")
        stamp = row.get("discovered_on")
        if not job or not link or not stamp:
            continue
        parsed = urlsplit(link)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or "remotive.com" in link.lower():
            continue
        datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
        batch[link] = dict(job, url=link, discovered_on=stamp,
                           locations=job["candidate_required_location"], seniority=row.get("seniority"))
    return list(batch.values())


def main():
    settings = search_settings()
    with TemporaryDirectory() as scratch:
        snapshot = Path(os.environ.get("REMOTIVE_RESPONSE_PATH", Path(scratch) / "response.json"))
        body = fetch("https://remotive.com/api/remote-jobs")
        snapshot.write_bytes(body)
        print(f"Saved {len(body)} bytes from the public API before filtering.")
        jobs, total = extract_snapshot(snapshot, settings)
    direct = direct_batch(json.loads(body), jobs)
    Path("site/direct-jobs.json").write_text(json.dumps(direct, ensure_ascii=False, indent=2) + "\n")
    print(f"Fresh direct-link batch: {len(direct)} eligible jobs.")
    destination = Path("site/jobs.json")
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as draft:
        temporary = Path(draft.name)
    try:
        temporary.write_text(json.dumps(jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Checked {total} source listings. Publishing {len(jobs)} unique matching jobs.")


if __name__ == "__main__":
    try:
        main()
    except FeedAccessBlocked as error:
        print(str(error), file=sys.stderr)
        sys.exit(75)
    except (KeyError, AttributeError, TypeError):
        sys.exit("Unexpected job feed structure. Previous deployment retained.")
    except OSError:
        sys.exit("Could not read configuration or save the complete listings.")
    except ValueError as error:
        sys.exit(f"Invalid configuration or feed: {error}")
