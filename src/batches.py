"""Checkpoint validated records without clearing a previous batch mid-update."""
import time
from itertools import islice
from .state import ingest


def apply(bucket, records, now, zone, options, cfg, replace, persist):
    tuning=cfg["optimization"]
    recovery=cfg["recovery"]
    size=tuning["default_batch_size"]
    seen=set()
    iterator=iter(records)
    offset=0
    since_save=0
    last=time.monotonic()
    while offset<len(records):
        begin=time.monotonic()
        chunk=[]
        for identity,fields in islice(iterator,size):
            if identity not in seen:
                seen.add(identity)
                chunk.append((identity,fields))
        offset+=size
        ingest(bucket,chunk,now,zone,**options)
        since_save+=len(chunk)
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
    if replace:
        for key in bucket["records"].keys()-seen:
            del bucket["records"][key]
