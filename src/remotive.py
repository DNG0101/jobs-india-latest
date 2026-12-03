"""Compatibility filter for Remotive location and skill settings."""
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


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
    jobs = []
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
        jobs.append(job)
    return jobs
