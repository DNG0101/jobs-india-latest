"""Numeric measurements exchanged only within this Actions attempt."""
import json
import os
import resource
import time
from contextlib import contextmanager
from pathlib import Path


def emit(**values):
    path = os.getenv("SCRAPER_METRICS")
    if path:
        values["rss"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        with open(path, "a") as stream:
            print(json.dumps(values,allow_nan=False),file=stream)


@contextmanager
def timed(name):
    start=time.perf_counter()
    try:
        yield
    finally:
        emit(**{name:time.perf_counter()-start})


def observations():
    path=os.getenv("SCRAPER_METRICS")
    totals={}
    if path and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            for key,value in json.loads(line).items():
                if key=="rss":
                    totals[key]=max(totals.get(key,0),value)
                elif key in ("requests","expired","checkpoints","persistence","retention"):
                    totals[key]=totals.get(key,0)+value
                else:
                    totals[key]=value
    return totals
