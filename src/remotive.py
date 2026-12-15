"""Compatibility filter for Remotive location and skill settings."""
from .errors import ExtractionError
import re
import json
from urllib.parse import unquote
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
SEARCH_FILTERS={"skillsOperator","query","search","q",*FACETS}
PRIVATE_PARAM=re.compile(r"token|secret|passw|auth|cookie|session|signature|credential|api[-_]?key|^key$|^sig$",re.I)
TRACKING_PARAM=re.compile(r"utm_.*|gclid|fbclid|msclkid",re.I)
KEYWORDS=("search","query","q")



def search_urls(value):
    return list(dict.fromkeys(value if isinstance(value,list) else [value]))


def search_plan(value):
    """One entry per distinct API query, retaining every originating URL."""
    requests={}
    for i,url in enumerate(search_urls(value)):
        try:
            entry=search_entry(url)
        except ValueError:
            raise ExtractionError.issue(f"source.search_url[{i}] requires a public Remotive search or job page") from None
        requests.setdefault(json.dumps(entry),(entry,[]))[1].append(url)
    return list(requests.values())


def search_body(value):
    return dict(requests=[entry for entry,_ in search_plan(value)],paywallProfile="custom")


JOB_PATH=re.compile(r"/(?:remote/jobs|remote-jobs)/(?:[a-zA-Z0-9._%~-]+/)*([a-zA-Z0-9._%~-]+?)-([1-9][0-9]{0,19})/?")


def job_id(url):
    if not isinstance(url,str):
        return None
    try:
        parsed=urlsplit(url)
    except ValueError:
        return None
    if parsed.netloc.lower() not in {"remotive.com","www.remotive.com"} or parsed.scheme!="https":
        return None
    match=JOB_PATH.fullmatch(parsed.path)
    return match[2] if match else None


def hit_job_id(hit):
    if not isinstance(hit,dict):
        return None
    sources=[hit]
    if isinstance(hit.get("_formatted"),dict):
        sources.append(hit["_formatted"])
    # A public page ID can differ from an internal search index ID.
    for source in sources:
        for key in ("remotive_com_url","remotive_url","url"):
            identifier=job_id(source.get(key))
            if identifier:
                return identifier
    for source in sources:
        for key in ("remotive_id","id","objectID"):
            value=source.get(key)
            if type(value) in (int,str) and re.fullmatch(r"[1-9][0-9]{0,19}",str(value)):
                return str(value)
    return None


def search_query(url):
    from .validation import CREDENTIAL
    if not isinstance(url,str) or re.search(r"[\s#\\]|%(?![0-9a-fA-F]{2})",url):
        raise ExtractionError("Invalid search URL")
    parsed=urlsplit(url)
    if (parsed.scheme!="https" or parsed.netloc.lower() not in {"remotive.com","www.remotive.com"}
            or (parsed.path not in {"/remote-jobs","/remote-jobs/"} and not job_id(url))):
        raise ExtractionError("Expected a public Remotive search page")
    path=unquote(parsed.path,errors="strict")
    if CREDENTIAL.search(path.encode()) or any(ord(c)<32 for c in path) or set(path.split("/")) & {".",".."}:
        raise ExtractionError("Invalid public path")
    query=parse_qs(parsed.query,keep_blank_values=True,errors="strict",strict_parsing=True)
    for key,values in list(query.items()):
        if (not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}",key) or PRIVATE_PARAM.search(key)
                or any(CREDENTIAL.search(v.encode()) for v in values)):
            raise ExtractionError("Unsafe search parameter")
        if TRACKING_PARAM.fullmatch(key):
            del query[key]
            continue
        if (len(values)!=1 or not values[0].strip() or any(ord(c)<32 for c in values[0])):
            raise ExtractionError("Repeated or empty search parameter")
    if job_id(url):
        if query.keys()-{"ref","source","via"}:
            raise ExtractionError("Use the public job page without extra parameters")
        slug=JOB_PATH.fullmatch(parsed.path)[1]
        title=unquote(slug,errors="strict").replace("-"," ").strip()
        if not title or any(ord(c)<32 for c in title) or CREDENTIAL.search(title.encode()):
            raise ExtractionError("Invalid job title")
        return {"query":[title]}
    if sum(k in query for k in KEYWORDS)>1:
        raise ExtractionError("Ambiguous search keywords")
    return query


def search_entry(url):
    query=search_query(url)
    operator=query.get("skillsOperator",["or"])[0].lower()
    if operator not in ("and","or"):
        raise ExtractionError("Invalid skills operator")
    facets=[]
    # New simple filters use their field name. Report these as inferred in the UI.
    extra={key:key.replace("-","_") for key in sorted(query.keys()-SEARCH_FILTERS)}
    for param,facet in {**FACETS,**extra}.items():
        if param not in query:
            continue
        values=list(dict.fromkeys(item.strip() for item in query[param][0].split(",")))
        if not all(values):
            raise ExtractionError("Empty search filter value")
        tags=[facet+":"+item for item in values]
        if param=="skills" and operator=="and":
            facets.extend([tag] for tag in tags)
        else:
            facets.append(tags)
    keywords=next((query[k][0].strip() for k in KEYWORDS if k in query),"")
    params = dict(facetFilters=facets, hitsPerPage=35, page=0, query=keywords, tagFilters="",
                  skillsOperator=operator, locationMode="open")
    return dict(indexName="remotive_unlimited", params=params)
