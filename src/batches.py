"""Checkpoint validated records without clearing a previous batch mid-update."""
import time
from itertools import islice



def apply(ledger, name, scope, records, first, cfg, replace, complete, persist):
    tuning=cfg["optimization"]
    recovery=cfg["recovery"]
    size=tuning["default_batch_size"]
    seen=set()
    iterator=iter(records)
    offset=0
    since_save=0
    last=time.monotonic()
    initial_conflicts=ledger.conflicts
    while offset<len(records):
        begin=time.monotonic()
        now=int(time.time())
        for keys,fields in islice(iterator,size):
            ledger.accept(name,keys,fields,first,now,cfg["deduplication"]["update_existing_records"],seen)
            offset+=1
            since_save+=1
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
    ledger.finish_batch(name,scope,seen,replace,complete and ledger.conflicts==initial_conflicts)
