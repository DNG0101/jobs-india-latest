"""Rebuild the deployed list from direct-job snapshots on main's first-parent history."""
from .errors import ExtractionError
from .watchdog import progress as signal_progress
import json
import subprocess
from datetime import datetime
from .identity import canonical_url



SOURCE = "website/url.txt"
SNAPSHOT = "website/search-response.json"
CONFIG = ".github/workflows/timer.yml"


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def replace_mode(blob):
    if not blob:
        return True
    settings = json.loads(subprocess.check_output(
        ["ruby", "-ryaml", "-rjson", "-e", 'puts JSON.generate(YAML.safe_load(STDIN.read).fetch("env", {}))'],
        input=git("cat-file", "blob", blob), text=True))
    value = str(settings.get("previous_clear", True)).lower()
    if value not in {"true", "false"}:
        raise ExtractionError("previous_clear must be true or false")
    return value == "true"


def matching_jobs(payload):
    for result in payload["result"]["results"]:
        for hit in result["hits"]:
            if hit["is_blurred"] is not True:
                continue
            fields = hit["_formatted"]
            job = {key: fields[key] for key in
                   ("title", "company_name", "skills", "seniority", "job_type", "locations", "url")}
            job["_source_id"]=hit.get("id",fields.get("id"))
            stamp = hit["discovered_on"]
            datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
            job["discovered_on"] = stamp
            url = canonical_url(job["url"])
            if url and "remotive.com" not in url.lower():
                job["url"]=url
                yield job


def read_saved_batch():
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
            batch = json.loads(git("cat-file", "blob", active_snapshot))
            if replace:
                jobs.clear()
            # Replay snapshots chronologically, processing the bottom hit first in each.
            newest = {}
            for job in reversed(list(matching_jobs(batch))):
                key=("id",str(job["_source_id"])) if job["_source_id"] is not None else ("url",job["url"])
                newest.setdefault(key,job)
            for key,job in newest.items():
                jobs[key]=job
                first_seen.setdefault(job["url"],int(timestamp))
        previous_scope = scope
        previous = tree
    return list(jobs.values()), first_seen
