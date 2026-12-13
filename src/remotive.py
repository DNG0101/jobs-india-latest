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


# Only direct search supports these extra facets. The legacy public feed
# cannot apply them and continues to reject unsupported parameters.
# Emit the browser's facet order independently of the URL query order.
FACETS={
    "employment-type":"job_type",
    "experience":"seniority",
    "location":"location_filters",
    "industry":"industry",
    "lang":"lang",
    "skills":"skills",
}
SEARCH_FILTERS={"skillsOperator",*FACETS}


def search_urls(value):
    return list(dict.fromkeys(value if isinstance(value,list) else [value]))


def search_body(value):
    """Batch unique filters in browser URL order, without additional HTTP requests."""
    requests = {}
    for i, url in enumerate(search_urls(value)):
        try:
            entry = search_entry(url)
        except ValueError:
            raise ExtractionError.issue(f"source.search_url[{i}] requires a valid Remotive search with location, lang and supported filters") from None
        requests.setdefault(json.dumps(entry),entry)
    return dict(requests=list(requests.values()),paywallProfile="custom")


def search_entry(url):
    if (not isinstance(url,str) or not url.startswith("https://remotive.com/remote-jobs?")
            or re.search(r"[\s#\\]|%(?![0-9a-fA-F]{2})",url)):
        raise ExtractionError("Invalid search URL")
    query=parse_qs(urlsplit(url).query,keep_blank_values=True,errors="strict",strict_parsing=True)
    if query.keys()-SEARCH_FILTERS or not {"location","lang"}<=query.keys():
        raise ExtractionError("Missing location or lang, or unsupported search filters")
    for values in query.values():
        if len(values)!=1 or not values[0].strip() or any(ord(c)<32 for c in values[0]):
            raise ExtractionError("Repeated or empty search parameter")
    operator=query.get("skillsOperator",["or"])[0].lower()
    if operator not in ("and","or") or ("skillsOperator" in query and "skills" not in query):
        raise ExtractionError("Invalid skills operator")
    facets=[]
    for param,facet in FACETS.items():
        if param not in query:
            continue
        if param in ("location","lang"):
            facets.append([facet+":"+query[param][0].strip()])
            continue
        values=list(dict.fromkeys(item.strip() for item in query[param][0].split(",")))
        if not all(values):
            raise ExtractionError("Empty search filter value")
        tags=[facet+":"+item for item in values]
        if param=="skills" and operator=="and":
            facets.extend([tag] for tag in tags)
        else:
            facets.append(tags)
    params = dict(facetFilters=facets, hitsPerPage=35, page=0, query="", tagFilters="",
                  skillsOperator=operator, locationMode="open")
    return dict(indexName="remotive_unlimited", params=params)
