"""Process a reserved source attempt or rebuild from durable records."""
import argparse
import http.client
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.error import URLError
from zoneinfo import ZoneInfo
from . import batches, scheduler
from .checkpoint import checkpoint
from .api_client import fetch_configured
from .config import load_config
from .reverse_batch import ReverseBatch
from .extractor import project_response, digest, project
from .saved_jobs import read_saved_batch
from .state import STATE, TTL, ingest, write_json

SAVED_FIELDS={"title":"title","company":"company_name","location":"locations","skills":"skills","seniority":"seniority","job_type":"job_type","discovered_on":"discovered_on","url":"url"}


def integrity(state):
    if state["version"]!=1:raise ValueError("Unsupported checkpoint")
    for bucket in state["sources"].values():
        serials=set()
        for key,(first,day,serial) in bucket["seen"].items():
            if (day,serial) in serials or not 1<=serial<=bucket["counters"][day]:
                raise ValueError("Invalid serial checkpoint")
            serials.add((day,serial))
            if key in bucket["records"]:
                r=bucket["records"][key]
                if [r["first_seen"],r["day"],r["serial"]]!=[first,day,serial] or r["expires"]!=first+TTL:
                    raise ValueError("Invalid expiry checkpoint")
        if bucket["records"].keys()-bucket["seen"].keys():
            raise ValueError("Unindexed active record")


def main(live=False):
    started=time.monotonic()
    c=load_config()
    zone=ZoneInfo(c["application"]["timezone"])
    now=int(time.time())
    state=json.loads(STATE.read_text()) if STATE.exists() else {"version":1,"sources":{}}
    integrity(state)
    s=scheduler.load()
    if live and (not c["scraping"]["enabled"] or not s["outstanding_request"] or
                 s["last_run"] != os.getenv("GITHUB_RUN_ID")):
        raise ValueError("An eligible durable request reservation is required")
    src,e=c["source"],c["extraction"]
    window=e["discovered_on"]
    write_json("build/date-window.json",{"discovered_on":window})
    output={}
    failed=False
    for name in ("saved","live"):
        saved=name=="saved"
        scope=src["search_url"] if saved or src["adapter"]=="remotive" else ""
        legacy=digest([scope,None if saved else src["api_url"],["url"],SAVED_FIELDS if saved else e["fields"],None if saved else e["records_path"]])
        key=legacy if saved else digest([legacy,src["source_id"],src["method"],src["query_parameters"],src["request_body"],e["identity_fields"],c["deduplication"]["identifier_priority"]])
        if not saved and e["record_structure"] not in ("auto","array"):
            key=digest([key,e["record_structure"]])
        bucket=state["sources"].get(name)
        if live and bucket and bucket["scope"]==legacy:
            bucket["scope"]=key
        if bucket is None:
            bucket=state["sources"][name]={"scope":key,"seen":{},"counters":{},"records":{}}
        ingest(bucket,[],now,zone)
        # Switch scopes only after the replacement input passes structural validation.
        target=bucket if bucket["scope"]==key else {"scope":key,"seen":{},"counters":{},"records":{}}
        options={"start":c["serial_number"]["start"],"update":c["deduplication"]["update_existing_records"]}
        if saved and live:
            try:
                rows,timestamps=read_saved_batch()
                projected=project(rows,{"identity":["url"],"fields":SAVED_FIELDS},reverse=False)
            except (OSError,ValueError,TypeError,KeyError,subprocess.CalledProcessError) as exc:
                print(f"::warning::Saved snapshot unavailable ({type(exc).__name__}); keeping its checkpoint.")
            else:
                bucket=state["sources"][name]=target
                ingest(bucket,projected,now,zone,replace=True,timestamps=timestamps,**options)
        elif live:
            try:
                def persist_partial():
                    integrity(state)
                    s.update(partial=True,pending_publication=True,last_processed=int(time.time()))
                    write_json(STATE,state)
                    write_json(scheduler.PATH,s)
                    if os.environ.get("GITHUB_ACTIONS")=="true":
                        checkpoint()
                with ReverseBatch() as batch:
                    invalid=fetch_configured(src,c["safety"],lambda file: project_response(file,c,batch))
                    bucket=state["sources"][name]=target
                    batches.apply(bucket,batch,int(time.time()),zone,options,c,
                                  e["previous_clear"] and not invalid,persist_partial)
                    s["partial"]=bool(invalid)
                    print(f"Matched {len(batch)} records; isolated {invalid} invalid records.")
            except (ValueError,KeyError,IndexError,TypeError,OSError,URLError,http.client.HTTPException,RecursionError) as exc:
                failed=True
                print(f"::warning::Source attempt failed ({type(exc).__name__}); keeping unexpired records.")
            scheduler.finish(c,s,not failed,int(time.time()))
        records=sorted(bucket["records"].values(),key=lambda r:(r["day"],r["serial"]))
        output[name]={"name":"Saved direct jobs" if saved else c["application"]["name"],"attribution":"Remotive" if saved else src["attribution"],"records":records,
                      "columns":list(SAVED_FIELDS if saved else e["fields"]),
                      "dates":sorted({r["day"] for r in records})}
        rows=[dict(r["fields"],company_name=r["fields"].get("company"),**{("locations" if saved else "candidate_required_location"):r["fields"].get("location")}) for r in records]
        if not saved and src["adapter"]=="generic":
            rows=[r["fields"] for r in records]
        write_json("build/"+("direct-jobs.json" if saved else "jobs.json"),rows)
        print(f"{name}: {len(records)} unexpired records")
    output.update(default_dataset="saved" if src["adapter"]=="remotive" else "live",timezone=c["application"]["timezone"],
                  last_success=s["last_success"],partial=s.get("partial",False),**{k:c[k] for k in ("application","display","pagination","copy")})
    integrity(state)
    write_json("build/records.json",output)
    if live or not STATE.exists() or json.loads(STATE.read_text())!=state or s["last_processed"] is None:
        s["last_processed"]=int(time.time())
    write_json(STATE,state)
    write_json(scheduler.PATH,s)
    if c["logging"]["performance_metrics"]:
        print(f"Processing time: {time.monotonic()-started:.3f} seconds")
    return failed


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    import resource
    memory=load_config()["optimization"]["memory_safety_limit_mb"]*1024**2
    resource.setrlimit(resource.RLIMIT_AS,(memory,memory))
    main(parser.parse_args().live)
