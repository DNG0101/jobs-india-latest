"""Rebuild the deployed list from direct-job snapshots on main's first-parent history."""
import json
import subprocess
import os
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit
from pathlib import Path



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
        raise ValueError("previous_clear must be true or false")
    return value == "true"


def matching_jobs(payload):
    for result in payload["result"]["results"]:
        for hit in result["hits"]:
            if hit["is_blurred"] is not True:
                continue
            fields = hit["_formatted"]
            job = {key: fields[key] for key in
                   ("title", "company_name", "skills", "seniority", "job_type", "locations", "url")}
            stamp = hit["discovered_on"]
            datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
            job["discovered_on"] = stamp
            url = urlsplit(job["url"])
            params = parse_qsl(url.query, keep_blank_values=True)
            clean = [(k, v) for k, v in params if not (k in {"utm_source", "ref"} and v == "remotive.com")]
            if clean != params:
                job["url"] = url._replace(query=urlencode(clean)).geturl()
            if url.scheme in {"http", "https"} and url.hostname and "remotive.com" not in job["url"].lower():
                yield job


def main():
    paths = [SOURCE, SNAPSHOT, CONFIG, "config.json"]
    previous_scope = None
    commits = git("rev-list", "--timestamp", "--first-parent", "--reverse", "HEAD", "--", *paths)
    jobs = {}
    first_seen = {}
    previous = {}
    active_snapshot = None
    replace = True
    for revision in commits.splitlines():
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
            for job in matching_jobs(batch):
                jobs[job["url"]] = job
                first_seen.setdefault(job["url"], int(timestamp))
        previous_scope = scope
        previous = tree
    Path("build").mkdir(exist_ok=True)
    Path("build/direct-jobs.json").write_text(json.dumps(list(jobs.values()), ensure_ascii=False, indent=2) + "\n")
    if os.getenv("SAVED_TIMES"):
        Path(os.environ["SAVED_TIMES"]).write_text(json.dumps(first_seen))
    print(f"Prepared {len(jobs)} jobs. previous_clear={str(replace).lower()}")


if __name__ == "__main__":
    main()
