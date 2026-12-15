"""Restore and publish verified snapshots on the serialized scraper-state branch."""
from .errors import StateCorruptionError, CheckpointError, ConcurrencyError
from .validation import scheduler_state
import filecmp
from .metrics import emit, timed
import random
import time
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


def git_once(*args):
    try:
        return subprocess.check_output(["git","-C",str(CHECKOUT),*args],text=True,stderr=subprocess.PIPE,timeout=30).strip()
    except subprocess.CalledProcessError as exc:
        if args[0]=="push" and any(token in exc.stderr for token in ("non-fast-forward","fetch first","[rejected]")):
            raise ConcurrencyError() from None
        if args[0] in ("push","ls-remote") and any(message in exc.stderr.lower() for message in
                ("could not resolve", "connection timed out", "connection reset", "error: 502", "error: 503", "error: 504")):
            raise TimeoutError() from None
        raise CheckpointError() from None
    except subprocess.TimeoutExpired:
        if args[0] in ("push","ls-remote"):
            raise TimeoutError() from None
        raise CheckpointError() from None


def git(*args):
    from .config import load_config
    attempt = 0
    while True:
        try:
            return git_once(*args)
        except TimeoutError:
            if args[0]=="push":
                ref="refs/heads/"+BRANCH
                remote=git("ls-remote","--exit-code","origin",ref).split()[0]
                if remote==git_once("rev-parse","HEAD"):
                    return remote
                if remote!=git_once("rev-parse","origin/"+BRANCH):
                    raise ConcurrencyError() from None
            config = load_config()["recovery"]
            if attempt >= config["internal_operation_max_retries"]:
                raise CheckpointError() from None
            delay = config["retry_backoff_seconds"] * (2**attempt if config["exponential_backoff"] else 1)
            time.sleep(delay + (random.random() if config["retry_jitter"] else 0))
            attempt += 1


def verify(db):
    version=db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (1,2,3):
        raise StateCorruptionError("Unsupported ledger version")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise StateCorruptionError("Inconsistent ledger")

    def invalid(col):
        if version==3:
            return f"(typeof({col})!='blob' OR length({col})!=32)"
        return f"(typeof({col})!='text' OR length({col})!=64 OR {col} GLOB '*[^0-9a-f]*')"

    from .retention import stored_days, deadline_sql
    deadline=deadline_sql(stored_days(db))
    checks = [
        ("invalid active dataset or fields", "SELECT 1 FROM active WHERE dataset NOT IN ('saved','live') OR CASE WHEN json_valid(fields) THEN json_type(fields)!='object' ELSE 1 END"),
        ("invalid active time or serial", "SELECT 1 FROM active WHERE first_scraped_at<0 OR serial_number<1 OR date IS NULL OR date(first_scraped_at,'unixepoch','+330 minutes') IS NULL"),
        ("active serial exceeds daily counter", "SELECT 1 FROM active a LEFT JOIN counters c ON c.date=a.date WHERE c.last IS NULL OR a.serial_number>c.last OR typeof(a.serial_number)!='integer'"),
        ("invalid active expiry or IST date", f"SELECT 1 FROM active WHERE expires_at!={deadline} OR date IS NOT date(first_scraped_at,'unixepoch','+330 minutes') OR typeof(first_scraped_at)!='integer' OR typeof(expires_at)!='integer'"),
        ("invalid daily counter", "SELECT 1 FROM counters WHERE typeof(last)!='integer' OR last<1 OR date IS NOT date(date,'+0 days')"),
        ("duplicate daily serial", "SELECT 1 FROM active GROUP BY date,serial_number HAVING count(*)>1 AND (count(DISTINCT dataset)!=count(*) OR min(legacy_slot=dataset)=0)"),
        ("invalid identity alias", "SELECT 1 FROM aliases WHERE kind NOT IN ('url','fp','legacy','listing') OR "+invalid("hash")),
        ("identity has no lookup key", "SELECT 1 FROM identities i WHERE strong IS NULL AND NOT EXISTS (SELECT 1 FROM aliases a WHERE a.uid=i.uid)"),
        ("invalid strong identity hash", "SELECT 1 FROM identities WHERE strong IS NOT NULL AND "+invalid("strong")),
    ]
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_origins'").fetchone():
        checks.append(("invalid origin hash","SELECT 1 FROM job_origins WHERE typeof(origin)!='blob' OR length(origin)!=32"))
    if version>=2:
        checks.extend([
            ("missing or changed historical counter", "SELECT date,last FROM serial_guard EXCEPT SELECT date,last FROM counters"),
            ("counter missing its independent guard", "SELECT date,last FROM counters EXCEPT SELECT date,last FROM serial_guard"),
            ("conflicting source identifier", "SELECT 1 FROM source_ids s JOIN identities i ON i.strong=s.hash WHERE s.uid!=i.uid"),
            ("invalid source identifier", "SELECT 1 FROM source_ids WHERE "+invalid("hash")+" OR "+invalid("kind")),
        ])
    for issue,query in checks:
        if db.execute(query+" LIMIT 1").fetchone():
            raise StateCorruptionError.issue(issue)


def unique_metadata(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise StateCorruptionError.issue("Repeated checkpoint metadata key")
    return obj


def validate_metadata(directory):
    for name in FILES:
        p = directory / name
        if not p.is_file() or p.resolve() != directory.resolve() / name:
            raise StateCorruptionError(f"Missing or linked state file: {name}")
    if json.loads((directory / "state.json").read_bytes(),object_pairs_hook=unique_metadata) != {"version": 2, "database": "ledger.sqlite3"}:
        raise StateCorruptionError("Unsupported checkpoint manifest")
    state = json.loads((directory / "scheduler.json").read_bytes(),object_pairs_hook=unique_metadata)
    scheduler_state(state)


def restore():
    if Path("data").exists() and any(Path("data").iterdir()):
        raise StateCorruptionError("Restore requires a clean runtime directory")
    source = CHECKOUT / "data"
    for name in FILES:
        if git("rev-parse", "HEAD:data/"+name) != git("hash-object", "--no-filters", "--", "data/"+name):
            raise StateCorruptionError.issue("Checkpoint differs from committed snapshot")
    for suffix in ("-wal", "-shm", "-journal"):
        if (source / (FILES[0]+suffix)).exists():
            raise StateCorruptionError.issue("Unexpected database sidecar in restored snapshot")
    validate_metadata(source)
    with closing(sqlite3.connect((source / FILES[0]).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        verify(db)
    Path("data").mkdir(exist_ok=True)
    for name in FILES:
        shutil.copyfile(source / name, Path("data") / name)


@timed("persistence")
def checkpoint():
    source = Path("data")
    validate_metadata(source)
    destination = CHECKOUT / "data"
    unchanged = (not any(source.glob("ledger.sqlite3-*")) and
                 filecmp.cmp(source/FILES[0],destination/FILES[0],shallow=False))
    if not unchanged:
        backup_ledger(source,destination)
    for name in FILES[1:]:
        target=destination/name
        if not target.exists() or not filecmp.cmp(source/name,target,shallow=False):
            shutil.copyfile(source/name,target)
    confirm_checkpoint()


def backup_ledger(source,destination):
    with TemporaryDirectory(dir=CHECKOUT) as tmp:
        snapshot = Path(tmp) / FILES[0]
        with closing(sqlite3.connect((source / FILES[0]).resolve().as_uri()+"?mode=rw", uri=True)) as db:
            if db.execute("PRAGMA wal_checkpoint(FULL)").fetchone()[0]:
                raise CheckpointError()
            with closing(sqlite3.connect(snapshot)) as backup:
                db.backup(backup)
                backup.execute("PRAGMA journal_mode=DELETE")
                verify(backup)
        snapshot.replace(destination / FILES[0])


def confirm_checkpoint():
    paths = ["data/"+name for name in FILES]
    git("ls-files", "--error-unmatch", "--", *paths)
    git("add", "--update", "--", *paths)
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
        raise ConcurrencyError()
    emit(checkpoints=int(revision!=tracking))
    print(f"Confirmed remote checkpoint {revision}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", action="store_true")
    if parser.parse_args().restore:
        restore()
    else:
        checkpoint()
