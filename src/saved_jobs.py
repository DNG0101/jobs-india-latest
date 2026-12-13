"""Rebuild the deployed list from direct-job snapshots on main's first-parent history."""
from .errors import ExtractionError, RecordValidationError
from .watchdog import progress as signal_progress
import json
import subprocess
from datetime import datetime
from .validation import public_fields, RecordFaults
from .identity import canonical_url



SOURCE = "website/url.txt"
SNAPSHOT = "website/search-response.json"
CONFIG = ".github/workflows/timer.yml"


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def replace_mode(blob):
    if not blob:
        return True
    # Only the legacy timer's top-level env block used this setting.
    # Never execute a historic workflow or depend on an external YAML runtime.
    in_env=False
    value=None
    for line in git("cat-file","blob",blob).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            in_env=line.partition("#")[0].strip()=="env:"
        elif in_env and line.lstrip().startswith("previous_clear:"):
            raw=line.split(":",1)[1].partition("#")[0].strip().lower()
            if value is not None or raw not in {"true","false",'"true"','"false"',"'true'","'false'"}:
                raise ExtractionError("Ambiguous legacy previous_clear setting")
            value="true" in raw
    return True if value is None else value


def direct_job(hit):
    """Project an authorized search hit without visiting the application URL."""
    if not isinstance(hit,dict) or type(hit.get("is_blurred")) is not bool:
        raise RecordValidationError.issue("Expected boolean is_blurred")
    if not hit["is_blurred"]:
        return None
    fields=hit.get("_formatted")
    if not isinstance(fields,dict):
        raise RecordValidationError.issue("Missing or invalid _formatted object")
    job={}
    for key in ("title","company_name","skills","seniority","job_type","locations","url"):
        if key not in fields:
            raise RecordValidationError.issue("Missing _formatted."+key)
        job[key]=fields[key]
    for key in ("title","company_name"):
        if not isinstance(job[key],str) or not job[key].strip():
            raise RecordValidationError.issue("Empty or invalid _formatted."+key)
    stamp=hit.get("discovered_on",fields.get("discovered_on"))
    try:
        datetime.strptime(stamp,"%Y-%m-%d %H:%M:%S")
    except (TypeError,ValueError):
        raise RecordValidationError.issue("Invalid discovered_on, expected YYYY-MM-DD HH:MM:SS") from None
    job["discovered_on"]=stamp
    job["_source_id"]=hit.get("id",fields.get("id"))
    if job["_source_id"] is not None and type(job["_source_id"]) not in (str,int):
        raise RecordValidationError.issue("Invalid job ID type")
    url=canonical_url(job["url"])
    if not url or any(ord(ch)<=32 or ch=="\\" for ch in url):
        raise RecordValidationError.issue("Invalid _formatted.url")
    public_fields(job)
    if "remotive.com" in url.lower():
        return None
    job["url"]=url
    return job


def matching_jobs(payload, faults=None):
    faults=faults or RecordFaults("saved")
    ordinal=0
    results=payload["result"]["results"]
    if not isinstance(results,list):
        raise ExtractionError()
    for result in results:
        if not isinstance(result["hits"],list):
            raise ExtractionError()
        for hit in result["hits"]:
            ordinal+=1
            try:
                job=direct_job(hit)
            except (TypeError,KeyError,ValueError) as exc:
                faults.reject(ordinal,getattr(exc,"safe_detail","Invalid saved job"))
                continue
            if job is not None:
                yield job


def read_saved_batch(faults=None):
    faults=faults or RecordFaults("saved")
    paths = [SOURCE, SNAPSHOT, CONFIG, "config.json"]
    previous_scope = None
    commits = git("rev-list", "--timestamp", "--first-parent", "--reverse", "HEAD", "--", *paths)
    jobs = {}
    first_seen = {}
    previous = {}
    active_snapshot = None
    replace = True
    for revision in commits.splitlines():
        signal_progress()
        timestamp, commit = revision.split()
        tree = {}
        for entry in git("ls-tree", "-r", commit, "--", *paths).splitlines():
            metadata, path = entry.split("\t", 1)
            tree[path] = metadata.split()[-1]
        previously_replacing = replace
        if "config.json" in tree:
            cfg = json.loads(git("cat-file", "blob", tree["config.json"]))
            scope = cfg["source"]["search_url"]
            replace = cfg["extraction"]["previous_clear"]
        else:
            scope = git("cat-file","blob",tree[SOURCE]).strip() if SOURCE in tree else None
        if "config.json" not in tree and tree.get(CONFIG) != previous.get(CONFIG):
            replace = replace_mode(tree.get(CONFIG))
        if scope != previous_scope or SNAPSHOT not in tree:
            jobs.clear()
            first_seen.clear()
            active_snapshot = None
        snapshot_changed = tree.get(SNAPSHOT) != previous.get(SNAPSHOT)
        if snapshot_changed and scope:
            active_snapshot = tree.get(SNAPSHOT)
        if active_snapshot and (snapshot_changed or (replace and not previously_replacing)):
            from .config import unique
            batch = json.loads(git("cat-file", "blob", active_snapshot),object_pairs_hook=unique)
            before=faults.count
            # Replay snapshots chronologically, processing the bottom hit first in each.
            newest = {}
            for job in reversed(list(matching_jobs(batch,faults))):
                key=("id",str(job["_source_id"])) if job["_source_id"] is not None else ("url",job["url"])
                newest.setdefault(key,job)
            if newest and replace and before==faults.count:
                jobs.clear()
            for key,job in newest.items():
                jobs[key]=job
                first_seen.setdefault(job["url"],int(timestamp))
        previous_scope = scope
        previous = tree
    return list(jobs.values()), first_seen
