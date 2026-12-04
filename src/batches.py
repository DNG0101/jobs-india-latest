"""Checkpoint validated records without clearing a previous batch mid-update."""
import time
from .watchdog import progress as signal_progress, StopRequested
from itertools import islice
from contextlib import contextmanager



@contextmanager
def atomic_record(ledger):
    db = ledger.sql
    if not db.in_transaction:
        db.execute("BEGIN")
    db.execute("SAVEPOINT ingestion")
    try:
        yield
    except Exception:
        db.execute("ROLLBACK TO ingestion")
        raise
    finally:
        db.execute("RELEASE ingestion")


def apply(ledger, name, scope, records, first, cfg, replace, complete, persist, progress=None):
    tuning=cfg["optimization"]
    recovery=cfg["recovery"]
    size=tuning["default_batch_size"]
    seen=set()
    iterator=iter(records)
    offset=0
    since_save=0
    last=time.monotonic()
    initial_conflicts=ledger.conflicts
    if progress is not None:
        progress.update(dataset=name, processed=0, total=len(records), first_scraped_at=first)
    while offset<len(records):
        begin=time.monotonic()
        now=int(time.time())
        limit=min(size,recovery["checkpoint_batch_size"]-since_save)
        for keys,fields in islice(iterator,limit):
            try:
                signal_progress()
            except StopRequested:
                persist()
                raise
            with atomic_record(ledger):
                ledger.accept(name,keys,fields,first,now,cfg["deduplication"]["update_existing_records"],seen)
            offset+=1
            since_save+=1
            if progress is not None:
                progress["processed"]=offset
            if time.monotonic()-last>=recovery["checkpoint_interval_seconds"]:
                break
        elapsed=time.monotonic()-begin
        if tuning["adaptive_batch_size"]:
            if elapsed>0.5:
                size=max(tuning["minimum_batch_size"],size//2)
            elif elapsed<0.1:
                size=min(tuning["maximum_batch_size"],size*2)
        if offset<len(records) and (since_save>=recovery["checkpoint_batch_size"] or
                                    time.monotonic()-last>=recovery["checkpoint_interval_seconds"]):
            persist()
            since_save=0
            last=time.monotonic()
    with atomic_record(ledger):
        ledger.finish_batch(name,scope,seen,replace,complete and ledger.conflicts==initial_conflicts)
