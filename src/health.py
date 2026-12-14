"""Offline maintenance gates for runner resources, checkpoints and Pages content."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from . import checkpoint, scheduler
from .config import load_config
from .errors import ConcurrencyError, PublicationError, ResourceLimitError, StateCorruptionError
from .ledger import Ledger, public_counts
from .state import write_json
from .validation import scheduler_state


def migrate(state):
    scheduler_state(state)
    # Unversioned scheduler metadata used exactly the same ledger and time format.
    return dict(state,schema_version=1)


def check(post):
    cfg=load_config()
    directory=checkpoint.CHECKOUT/"data"
    for path in (Path("data"),directory,Path(tempfile.gettempdir())):
        if not os.access(path,os.R_OK|os.W_OK|os.X_OK):
            raise ResourceLimitError.issue("Runner cannot access its state or temporary directory")
        if shutil.disk_usage(path).free < cfg["optimization"]["minimum_free_disk_mb"]*1024**2:
            raise ResourceLimitError.issue("Runner disk reserve unavailable")
    memory=next(int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()
                if line.startswith("MemAvailable:"))
    if memory<cfg["optimization"]["memory_safety_limit_mb"]*1024:
        raise ResourceLimitError.issue("Configured worker memory reserve unavailable")
    if checkpoint.git("ls-remote","--exit-code","origin","refs/heads/"+checkpoint.BRANCH).split()[0]!=checkpoint.git("rev-parse","HEAD"):
        raise ConcurrencyError()
    checkpoint.validate_metadata(directory)
    state=migrate(json.loads((directory/"scheduler.json").read_bytes()))
    if not state["pending_publication"] and state["pending_digest"]!=state["published_digest"]:
        raise StateCorruptionError.issue("Pending digest and deployment acknowledgement disagree")
    from .budget import MAX_STATE
    size=(directory/"ledger.sqlite3").stat().st_size
    if size>MAX_STATE:
        raise ResourceLimitError.issue("Checkpoint exceeds the ledger budget")
    if size>=MAX_STATE*0.8:
        print("::warning::Ledger at or above 80% capacity. Review registry growth before the next scrape.")
    if not post:
        # checkpoint --restore has already verified all three blobs and the ledger.
        ledger=Ledger()
        with closing(ledger.sql):
            ledger.maintain(int(time.time()),cfg)
            ledger.save()
        write_json(scheduler.PATH,state)
        print("Preflight passed. State revision, registry, counters and runner reserves verified.")
        return
    for name in checkpoint.FILES:
        if checkpoint.git("rev-parse","HEAD:data/"+name)!=checkpoint.git("hash-object","--no-filters","--","data/"+name):
            raise StateCorruptionError.issue("Final checkpoint differs from the confirmed revision")
    uri=(directory/"ledger.sqlite3").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True)) as db:
        checkpoint.verify(db)
        if os.getenv("STAGE")=="success":
            counts=public_counts(db,cfg)
    if os.getenv("STAGE")=="success":
        index=json.loads(Path("dist/data/dates.json").read_bytes())
        if counts!=index["counts"] or scheduler.site_digest()!=state["pending_digest"]:
            raise PublicationError.issue("Staged site differs from final checkpoint")
        if os.getenv("DEPLOY")=="success" and state["pending_publication"]:
            raise PublicationError.issue("Deployment acknowledgement pending")
    print("Postflight passed. Remote state and publication status verified.")


if __name__=="__main__":
    check(sys.argv[1]=="post")
