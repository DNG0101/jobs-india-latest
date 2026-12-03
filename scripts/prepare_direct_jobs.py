"""Rebuild the deployed list from direct-job snapshots on main's first-parent history."""
import json
import subprocess
from pathlib import Path

import yaml

SOURCE = "website/url.txt"
SNAPSHOT = "site/direct-jobs.json"
CONFIG = ".github/workflows/timer.yml"


def git(*args):
    return subprocess.check_output(["git", *args], text=True)


def replace_mode(blob):
    if not blob:
        return True
    settings = yaml.safe_load(git("cat-file", "blob", blob)).get("env", {})
    value = str(settings.get("previous_clear", True)).lower()
    if value not in {"true", "false"}:
        raise ValueError("previous_clear must be true or false")
    return value == "true"


def main():
    paths = [SOURCE, SNAPSHOT, CONFIG]
    commits = git("rev-list", "--first-parent", "--reverse", "HEAD", "--", *paths)
    jobs = {}
    previous = {}
    active_snapshot = None
    replace = True
    for commit in commits.splitlines():
        tree = {}
        for entry in git("ls-tree", "-r", commit, "--", *paths).splitlines():
            metadata, path = entry.split("\t", 1)
            tree[path] = metadata.split()[-1]
        previously_replacing = replace
        if tree.get(CONFIG) != previous.get(CONFIG):
            replace = replace_mode(tree.get(CONFIG))
        if tree.get(SOURCE) != previous.get(SOURCE) or SNAPSHOT not in tree:
            jobs.clear()
            active_snapshot = None
        snapshot_changed = tree.get(SNAPSHOT) != previous.get(SNAPSHOT)
        if snapshot_changed and SOURCE in tree:
            active_snapshot = tree.get(SNAPSHOT)
        if active_snapshot and (snapshot_changed or (replace and not previously_replacing)):
            batch = json.loads(git("cat-file", "blob", active_snapshot))
            if not isinstance(batch, list):
                raise ValueError("Expected a list of jobs")
            if replace:
                jobs.clear()
            for job in batch:
                jobs[job["url"]] = job
        previous = tree
    Path(SNAPSHOT).write_text(json.dumps(list(jobs.values()), ensure_ascii=False, indent=2) + "\n")
    print(f"Prepared {len(jobs)} jobs. previous_clear={str(replace).lower()}")


if __name__ == "__main__":
    main()
