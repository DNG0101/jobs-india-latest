"""Checkpoint validated records without clearing a previous batch mid-update."""
import time
from .errors import RecordValidationError
from .validation import RecordFaults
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


class RecordSeen:
    """Expose a record's identity to the batch only after its savepoint succeeds."""
    def __init__(self, committed):
        self.committed=committed
        self.pending=set()

    def __contains__(self,uid):
        return uid in self.committed or uid in self.pending

    def add(self,uid):
        self.pending.add(uid)


def apply(ledger, name, scope, records, first, cfg, replace, complete, persist, progress=None, faults=None):
    ledger.select_scope(name,scope)
    faults=faults or RecordFaults(name)
    tuning=cfg["optimization"]
    recovery=cfg["recovery"]
    size=tuning["default_batch_size"]
    fixed_date=name=="live" and cfg["scraping"].get("discovered_from") is not None
    if fixed_date:
        ledger.sql.execute("""CREATE TABLE IF NOT EXISTS fixed_discovery(
            uid INTEGER PRIMARY KEY REFERENCES active(uid) ON DELETE CASCADE)""")
    allow_return=cfg["deduplication"].get("allow_expired_jobs_to_reappear",False)
    columns=None
    if name=="live" and cfg["source"]["adapter"]=="direct_jobs" and not allow_return:
        if cfg["extraction"]["fields"].get("url")=="url":
            columns=cfg["extraction"]["fields"]
            ledger.index_listings(columns)
    if faults.origins:
        if len(faults.origins)!=len(records):
            from .errors import StateCorruptionError
            raise StateCorruptionError.issue("URL attribution does not match projected records")
        ledger.sql.execute("""CREATE TABLE IF NOT EXISTS job_origins(
            uid INTEGER NOT NULL REFERENCES active(uid) ON DELETE CASCADE,
            origin BLOB NOT NULL CHECK(length(origin)=32),
            PRIMARY KEY(uid,origin)) WITHOUT ROWID""")
    seen=set()
    iterator=iter(records)
    offset=0
    since_save=0
    last=time.monotonic()
    initial_conflicts=ledger.conflicts
    started=time.perf_counter()
    prior_lookup=ledger.lookup_seconds
    if progress is not None:
        progress.update(accepted=0,returned=0,updated=0,duplicates=0,conflicts=0,invalid=faults.count)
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
            record_seen=RecordSeen(seen)
            try:
                with atomic_record(ledger):
                    outcome=ledger.accept(name,keys,fields,first,now,cfg["deduplication"]["update_existing_records"],
                                          record_seen,allow_return,columns)
                    if faults.origins and record_seen.pending:
                        uid,=record_seen.pending
                        # ReverseBatch yields the last valid projection first.
                        ledger.sql.executemany("""INSERT INTO job_origins(uid,origin)
                            SELECT uid,? FROM active WHERE uid=? AND dataset='live' AND expires_at>?
                            ON CONFLICT(uid,origin) DO NOTHING""",
                            ((bytes.fromhex(key),uid,now) for key in faults.origins[-1-offset]))
                    if fixed_date and outcome in ("accepted","returned"):
                        uid,=record_seen.pending
                        ledger.sql.execute("INSERT INTO fixed_discovery VALUES (?)",(uid,))
            except RecordValidationError:
                if not cfg["extraction"]["skip_invalid_records"]:
                    raise
                faults.reject(offset+1,"record transaction rolled back")
            else:
                seen.update(record_seen.pending)
                if progress is not None and outcome:
                    progress[outcome]+=1
            offset+=1
            since_save+=1
            if progress is not None:
                progress.update(processed=offset,invalid=faults.count,lookup=ledger.lookup_seconds-prior_lookup,
                                elapsed=time.perf_counter()-started)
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
            # Duplicate-only batches still advance durable processing progress.
            persist()
            since_save=0
            last=time.monotonic()
    with atomic_record(ledger):
        ledger.finish_batch(name,scope,seen,replace,complete and bool(len(records)) and not faults.count and ledger.conflicts==initial_conflicts)
