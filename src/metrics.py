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
        try:
            with open(path, "a") as stream:
                stream.write(json.dumps(values,allow_nan=False)+"\n")
        except OSError:
            print("::warning::Execution metrics unavailable. Check runner storage.")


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
    if not path:
        return totals
    try:
        with Path(path).open("rb") as stream:
            for line in stream:
                try:
                    entry=json.loads(line)
                    if not isinstance(entry,dict):
                        raise ValueError()
                except ValueError:
                    totals["metrics_incomplete"]=True
                    continue
                for key,value in entry.items():
                    if key=="rss":
                        totals[key]=max(totals.get(key,0),value)
                    elif key in ("requests","expired","checkpoints","persistence","retention"):
                        totals[key]=totals.get(key,0)+value
                    else:
                        totals[key]=value
    except OSError:
        totals["metrics_incomplete"]=True
    if totals.get("metrics_incomplete"):
        print("::warning::Some execution metrics could not be read. Counts may be incomplete.")
    return totals
