"""Restore and publish verified snapshots on the serialized scraper-state branch."""
import argparse
import json
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

BRANCH = "scraper-state"
CHECKOUT = Path(".runtime-state")
FILES = ("ledger.sqlite3", "state.json", "scheduler.json")


def git(*args):
    return subprocess.check_output(["git", "-C", str(CHECKOUT), *args], text=True, timeout=30).strip()


def verify(db):
    if db.execute("PRAGMA user_version").fetchone() != (1,):
        raise ValueError("Unsupported ledger version")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Inconsistent ledger")


def validate_metadata(directory):
    for name in FILES:
        p = directory / name
        if not p.is_file() or p.resolve() != directory.resolve() / name:
            raise ValueError(f"Missing or linked state file: {name}")
    if json.loads((directory / "state.json").read_bytes()) != {"version": 2, "database": "ledger.sqlite3"}:
        raise ValueError("Unsupported checkpoint manifest")
    state = json.loads((directory / "scheduler.json").read_bytes())
    if type(state.get("pending_publication")) is not bool:
        raise ValueError("Invalid scheduler checkpoint")


def restore():
    if Path("data").exists() and any(Path("data").iterdir()):
        raise ValueError("Restore requires a clean runtime directory")
    source = CHECKOUT / "data"
    validate_metadata(source)
    with closing(sqlite3.connect((source / FILES[0]).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        verify(db)
    Path("data").mkdir(exist_ok=True)
    for name in FILES:
        shutil.copyfile(source / name, Path("data") / name)


def checkpoint():
    source = Path("data")
    validate_metadata(source)
    destination = CHECKOUT / "data"
    with TemporaryDirectory(dir=CHECKOUT) as tmp:
        snapshot = Path(tmp) / FILES[0]
        with closing(sqlite3.connect((source / FILES[0]).resolve().as_uri()+"?mode=rw", uri=True)) as db:
            if db.execute("PRAGMA wal_checkpoint(FULL)").fetchone()[0]:
                raise RuntimeError("Unable to flush database journal")
            with closing(sqlite3.connect(snapshot)) as backup:
                db.backup(backup)
                backup.execute("PRAGMA journal_mode=DELETE")
                verify(backup)
        snapshot.replace(destination / FILES[0])
    for name in FILES[1:]:
        shutil.copyfile(source / name, destination / name)
    git("add", "--", *("data/"+name for name in FILES))
    if git("diff", "--cached", "--name-only"):
        git("-c","user.name=github-actions[bot]","-c","user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit","-m","Checkpoint scraper runtime state")
    revision = git("rev-parse","HEAD")
    ref = "refs/heads/"+BRANCH
    # Also retries a locally committed but unacknowledged push. Never force or rebase.
    tracking = git("rev-parse","origin/"+BRANCH)
    if revision != tracking:
        git("push","origin","HEAD:"+ref)
    advertised = git("ls-remote","--exit-code","origin",ref).split()[0]
    if advertised != revision:
        raise RuntimeError("Remote state changed; refusing to acknowledge this checkpoint")
    print(f"Confirmed remote checkpoint {revision}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", action="store_true")
    if parser.parse_args().restore:
        restore()
    else:
        checkpoint()
