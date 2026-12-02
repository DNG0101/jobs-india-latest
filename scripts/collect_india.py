"""Publish an India-filtered, single-export Remotive feed supplied for syndication."""
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def collect(payload):
    jobs = {}
    for result in payload["result"]["results"]:
        if result.get("nbPages", 1) > 1:
            raise ValueError("Feed returned a paginated search. Supply a complete India export.")
        for hit in result["hits"]:
            if type(hit.get("is_blurred")) is not bool:
                raise ValueError("Missing boolean is_blurred flag")
            if not hit["is_blurred"]:
                continue
            fields = hit["_formatted"]
            job = {key: fields[key] for key in
                   ("title", "skills", "company_name", "seniority", "job_type", "url")}
            url = urlsplit(job["url"])
            if url.scheme not in ("https", "http") or not url.hostname:
                raise ValueError("Invalid application URL")
            jobs.setdefault(job["url"], job)
    return list(jobs.values())


def main():
    endpoint = os.environ.get("REMOTIVE_INDIA_EXPORT_URL", "")
    if urlsplit(endpoint).scheme != "https":
        raise SystemExit("Configure REMOTIVE_INDIA_EXPORT_URL with the authorized HTTPS export URL.")
    try:
        with urlopen(Request(endpoint, headers={"Accept": "application/json"}), timeout=45) as response:
            if response.headers.get("cf-mitigated") == "challenge":
                raise SystemExit("Cloudflare verification required. Keeping previous deployment.")
            if response.headers.get_content_type() == "text/html":
                raise SystemExit("Feed returned HTML. Keeping previous deployment.")
            jobs = collect(json.load(response))
    except HTTPError as error:
        raise SystemExit(f"Feed returned HTTP {error.code}. Keeping previous deployment.") from None
    except URLError:
        raise SystemExit("Feed unavailable. Keeping previous deployment.") from None
    Path("site/jobs.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=2) + "\n")
    print(f"Collected {len(jobs)} unique matching jobs.")


if __name__ == "__main__":
    main()
