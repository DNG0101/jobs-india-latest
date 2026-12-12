"""Compatibility filter for Remotive location and skill settings."""
from .errors import ExtractionError
import re
import json
from urllib.parse import parse_qs, urlsplit


def search_settings(url):
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc, parsed.path.rstrip("/")) != ("https", "remotive.com", "/remote-jobs"):
        raise ExtractionError("source.search_url must contain one Remotive remote-jobs search URL")
    query = parse_qs(parsed.query)
    operator = query.get("skillsOperator", ["or"])[0].lower()
    if operator not in {"or", "and"}:
        raise ExtractionError("skillsOperator must be or or and")
    skills = {tag.strip().casefold() for value in query.get("skills", [])
              for tag in value.split(",") if tag.strip()}
    location = query.get("location", ["India"])[0].strip().casefold()
    if query.keys() - {"location", "lang", "skills", "skillsOperator"}:
        raise ExtractionError("Unsupported search URL filters")
    return location, skills, operator


def collect(payload, location, skills, operator):
    rows = payload["jobs"]
    if not isinstance(rows, list) or payload.get("job-count", len(rows)) != len(rows):
        raise ExtractionError("Incomplete public API response")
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
            raise ExtractionError("Invalid job tags")
        available = {tag.strip().casefold() for tag in tags}
        if skills and (skills.isdisjoint(available) if operator == "or" else not skills <= available):
            continue
        url = urlsplit(row["url"])
        if url.scheme != "https" or url.hostname not in {"remotive.com", "www.remotive.com"}:
            raise ExtractionError("Invalid Remotive listing link")
        job = {key: row[key] for key in ("title", "company_name", "url", "job_type", "candidate_required_location")}
        job["skills"] = tags
        jobs.append(job)
    return jobs


SEARCH_API = "https://remotive.com/api/v2/jobs/search/"


def search_urls(value):
    return list(dict.fromkeys(value if isinstance(value,list) else [value]))


def search_body(value):
    """Batch unique filters in browser URL order, without additional HTTP requests."""
    requests = {}
    for i, url in enumerate(search_urls(value)):
        try:
            entry = search_entry(url)
        except ValueError:
            raise ExtractionError.issue(f"source.search_url[{i}] requires a valid Remotive URL with location, lang and skills") from None
        requests.setdefault(json.dumps(entry),entry)
    return dict(requests=list(requests.values()),paywallProfile="custom")


def search_entry(url):
    if urlsplit(url).fragment or any(ord(c)<32 for c in url):
        raise ExtractionError("Invalid search URL")
    _, _, operator = search_settings(url)
    query = parse_qs(urlsplit(url).query, keep_blank_values=True)
    if any(len(values) != 1 for values in query.values()):
        raise ExtractionError("Repeated search parameters are ambiguous")
    location = query.get("location", [""])[0].strip()
    language = query.get("lang", [""])[0].strip()
    skills = list(dict.fromkeys(item.strip() for item in query.get("skills", [""])[0].split(",")
                                if item.strip()))
    if not location or not language or not skills:
        raise ExtractionError("Expected location, lang and skills in source.search_url")
    facets = [["location_filters:" + location], ["lang:" + language]]
    tags = ["skills:" + skill for skill in skills]
    facets.extend([tags] if operator == "or" else [[tag] for tag in tags])
    params = dict(facetFilters=facets, hitsPerPage=35, page=0, query="", tagFilters="",
                  skillsOperator=operator, locationMode="open")
    return dict(indexName="remotive_unlimited", params=params)
