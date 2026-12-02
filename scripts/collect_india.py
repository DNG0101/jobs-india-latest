"""Publish an India-filtered, paginated Remotive feed supplied for syndication."""
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen


SEARCH_FILE = Path(__file__).resolve().parents[1] / "website" / "url.txt"


def search_settings(endpoint):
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
    if "{search_url}" in endpoint:
        endpoint = endpoint.replace("{search_url}", quote(url, safe=""))
    elif (query.get("location") != ["India"] or query.get("lang") != ["en"]
          or query.keys() - {"location", "lang", "skills", "skillsOperator"}):
        raise ValueError("Configure an export supporting {search_url} for this search scope")
    return endpoint, skills, operator


def collect(payload, selected_skills, operator):
    jobs = {}
    for result in payload["result"]["results"]:
        for hit in result["hits"]:
            if type(hit.get("is_blurred")) is not bool:
                raise ValueError("Missing boolean is_blurred flag")
            if not hit["is_blurred"]:
                continue
            fields = hit["_formatted"]
            skills = fields["skills"]
            if not isinstance(skills, list):
                raise ValueError("Expected a list of skill tags")
            tags = {skill.strip().casefold() for skill in skills}
            if selected_skills and (selected_skills.isdisjoint(tags) if operator == "or" else not selected_skills <= tags):
                continue
            job = {key: fields[key] for key in
                   ("title", "skills", "company_name", "seniority", "job_type", "url")}
            url = urlsplit(job["url"])
            if url.scheme not in ("https", "http") or not url.hostname:
                raise ValueError("Invalid application URL")
            jobs.setdefault(job["url"], job)
    return list(jobs.values())


def fetch(endpoint):
    try:
        with urlopen(Request(endpoint, headers={"Accept": "application/json"}), timeout=45) as response:
            if response.headers.get("cf-mitigated") == "challenge":
                raise SystemExit("Cloudflare verification required. Keeping previous deployment.")
            if response.headers.get_content_type() == "text/html":
                raise SystemExit("Feed returned HTML. Keeping previous deployment.")
            return json.load(response)
    except HTTPError as error:
        raise SystemExit(f"Feed returned HTTP {error.code}. Keeping previous deployment.") from None
    except URLError:
        raise SystemExit("Feed unavailable. Keeping previous deployment.") from None


def collect_all(endpoint, selected_skills, operator, read=fetch):
    jobs = {}
    seen = set()
    page = 0
    while True:
        payload = read(endpoint.replace("{page}", str(page)))
        results = payload["result"]["results"]
        if not results:
            raise ValueError("Missing result set")
        if page == 0:
            groups = [(r.get("nbPages", 1), r.get("nbHits", len(r["hits"]))) for r in results]
            if len(groups) > 1 and any(pages > 1 for pages, _ in groups):
                raise ValueError("Configure the export for a single paginated India search")
            pages = max(count for count, _ in groups)
            total = sum(count for _, count in groups)
            if pages > 1 and "{page}" not in endpoint:
                raise ValueError("Include {page} in the paginated export URL")
        if [(r.get("nbPages", 1), r.get("nbHits", len(r["hits"]))) for r in results] != groups:
            raise ValueError("Search totals changed during collection. Retry the run.")
        for result in results:
            if result.get("page", 0) != page:
                raise ValueError("Export returned an unexpected page")
            for hit in result["hits"]:
                seen.add(str(hit["id"]))
        for job in collect(payload, selected_skills, operator):
            jobs.setdefault(job["url"], job)
        page += 1
        if page >= pages:
            break
    if len(seen) != total:
        raise ValueError("Unique source IDs do not match the reported total. Keeping previous deployment.")
    return list(jobs.values()), total


def main():
    endpoint = os.environ.get("REMOTIVE_INDIA_EXPORT_URL", "")
    if urlsplit(endpoint).scheme != "https":
        raise SystemExit("Configure REMOTIVE_INDIA_EXPORT_URL with the authorized HTTPS export URL.")
    endpoint, skills, operator = search_settings(endpoint)
    jobs, total = collect_all(endpoint, skills, operator)
    Path("site/jobs.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=2) + "\n")
    print(f"Checked {total} source listings. Publishing {len(jobs)} unique matching jobs.")


if __name__ == "__main__":
    main()
