"""Process a reserved source attempt or rebuild from durable records."""
from .watchdog import progress as signal_progress
from .errors import (CheckpointError, ConcurrencyError, DuplicateIdentityError, ExtractionError,
                     PersistenceError, RecordValidationError, SourceResponseError, StateCorruptionError, classify, report)
from .validation import RecordFaults
import sqlite3
import argparse
import json
import os
import subprocess
import time
from . import batches, scheduler
from .checkpoint import checkpoint
from .api_client import fetch_configured
from .config import load_config
from .reverse_batch import ReverseBatch
from .extractor import project_response, digest
from .saved_jobs import SNAPSHOT, git, read_saved_batch
from .state import write_json
from .identity import evidence
from .ledger import Ledger
from .remotive import SEARCH_API, search_urls

SAVED_FIELDS={"title":"title","company":"company_name","location":"locations","skills":"skills","seniority":"seniority","job_type":"job_type","discovered_on":"discovered_on","url":"url"}


def main(live=False, *, check_saved=False):
    ledger=Ledger()
    try:
        return process(ledger,live,check_saved)
    finally:
        ledger.sql.close()


def process(ledger,live,check_saved):
    started=time.monotonic()
    c=load_config()
    now=int(time.time())
    ledger.maintain(now,c)
    s=scheduler.load()
    if live and (not c["scraping"]["enabled"] or not s["outstanding_request"] or
                 s["last_run"] != os.getenv("GITHUB_RUN_ID")):
        raise ValueError("An eligible durable request reservation is required")
    src,e=c["source"],c["extraction"]
    window=e["discovered_on"]
    write_json("build/date-window.json",{"discovered_on":window})
    output={}
    saved_failed=False
    failed=False
    for name in ("saved","live"):
        signal_progress()
        saved=name=="saved"
        faults=RecordFaults(name)
        scope=src["search_url"] if saved or src["adapter"]=="remotive" else ""
        legacy=digest([scope,None if saved else src["api_url"],["url"],SAVED_FIELDS if saved else e["fields"],None if saved else e["records_path"]])
        key=legacy if saved else digest([legacy,src["source_id"],src["method"],src["query_parameters"],src["request_body"],e["identity_fields"],c["deduplication"]["identifier_priority"]])
        if not saved and e["record_structure"] not in ("auto","array"):
            key=digest([key,e["record_structure"]])
        if not saved and src["adapter"]=="direct_jobs":
            urls=sorted(search_urls(src["search_url"]))
            # A singleton keeps its pre-list scope. Reordering never clears the ledger.
            members={digest([key,src["adapter"],url]) for url in urls}
            key=next(iter(members)) if len(members)==1 else digest(sorted(members))
        if saved and src["adapter"]!="remotive":
            key=digest(["inactive",src["adapter"]])
        if src["api_url"]:
            if not saved and src["api_url"]==SEARCH_API:
                prior=ledger.sql.execute("SELECT scope FROM scopes WHERE dataset='live'").fetchone()
                previous=set(s.get("search_members",[]))
                # Preserve all matching rows when the new set strictly adds searches.
                expanded=prior and (prior[0] in members or
                    (previous and previous < members and digest(sorted(previous))==prior[0]))
                if prior!=(key,) and expanded:
                    ledger.sql.execute("UPDATE scopes SET scope=? WHERE dataset='live'",(key,))
                elif prior!=(key,):
                    # Removed searches must not leak rows into the new scope.
                    s["last_success"]=None
                    s.get("ingestion_progress",{}).pop("live",None)
                s["search_members"]=sorted(members)
            ledger.select_scope(name,key)
        import_saved = live
        revision = None
        if saved and check_saved and c["scraping"]["enabled"] and src["adapter"] == "remotive":
            revision = git("rev-list", "-1", "HEAD", "--", SNAPSHOT, "config.json").strip()
            import_saved = bool(revision and revision != s.get("saved_input_revision"))
        def start_progress():
            s["pending_publication"]=True
            progress=dict(run_id=os.getenv("GITHUB_RUN_ID"), attempt=os.getenv("GITHUB_RUN_ATTEMPT","1"))
            s.setdefault("ingestion_progress",{})[name]=progress
            return progress

        def persist_partial():
            ledger.save()
            s.update(partial=True,pending_publication=True,last_processed=int(time.time()))
            write_json(scheduler.PATH,s)
            if os.environ.get("GITHUB_ACTIONS")=="true":
                try:
                    checkpoint()
                except Exception as exc:
                    report(classify(exc, CheckpointError))
                    raise
        if saved and import_saved and src["adapter"] == "remotive":
            try:
                rows,_=read_saved_batch(faults)
                projected=[]
                for row in rows:
                    public={k:row[path] for k,path in SAVED_FIELDS.items()}
                    keys=evidence(["saved-jobs","remotive.com"],[("job_id",row.get("_source_id")),("application_url",public["url"])],
                                  public,["title","company","location"])
                    projected.append((keys,public))
            except (OSError,ValueError,TypeError,KeyError,subprocess.CalledProcessError) as exc:
                saved_failed=True
                s["partial"]=True
                report(classify(exc, ExtractionError))
            else:
                prior_partial=s.get("partial",False)
                batches.apply(ledger,name,key,projected,now,c,True,True,persist_partial,start_progress(),faults)
                s.setdefault("invalid_records",{})[name]=faults.count
                s["partial"]=prior_partial or bool(faults.count)
                if revision:
                    s["saved_input_revision"] = revision
        elif not saved and live:
            retry_at=0
            processing=False
            search_failure='failed'
            try:
                with ReverseBatch() as batch:
                    request=src.copy()
                    cache={}
                    scope_hash=digest([src,e,c["deduplication"]])
                    # A 304 has no rows to evaluate after an individual expiry.
                    if (src["method"]=="GET" and not src["authentication_secret_name"]
                            and not c["deduplication"]["allow_expired_jobs_to_reappear"]):
                        if s.get("validator_scope")==scope_hash:
                            cache["previous"]=s.get("validator_tag")
                        request["_conditional"]=cache
                    invalid=fetch_configured(request,c["safety"],lambda file: project_response(file,c,batch,faults))
                    s.pop("validator_tag",None)
                    processing=True
                    batches.apply(ledger,name,key,batch,now,c,e["previous_clear"],not invalid and not faults.incomplete,persist_partial,start_progress(),faults)
                    if not faults.count and not ledger.conflicts and cache.get("received"):
                        s.update(validator_scope=scope_hash,validator_tag=cache["received"])
                    invalid=faults.count
                    s["partial"]=bool(faults.incomplete or saved_failed or invalid or s.get("invalid_records",{}).get("saved") or ledger.conflicts)
                    if invalid:
                        report(RecordValidationError())
                    print(f"Matched {len(batch)} records; isolated {invalid} invalid records.")
            except (sqlite3.DatabaseError, StateCorruptionError, ConcurrencyError, CheckpointError):
                raise
            except Exception as exc:
                # The active record and replacement cleanup have individual savepoints.
                # Complete preceding records may safely be published on this attempt.
                if processing:
                    ledger.save()
                    s.update(partial=True,pending_publication=True)
                retry_at=getattr(exc,"retry_at",0)
                failed=True
                error=classify(exc, PersistenceError if processing else SourceResponseError)
                search_failure={"SOURCE_AUTH":"denied","SOURCE_RATE":"limited","SOURCE_TIMEOUT":"timeout"}.get(error.code,"failed")
                report(error)
            if src["api_url"]==SEARCH_API:
                from .search_status import checks
                s["search_checks"]=checks(src["search_url"],now,faults.search_groups,search_failure)
            s.setdefault("invalid_records",{})[name]=faults.count
            scheduler.finish(c,s,not failed,int(time.time()),retry_at=retry_at,qualifying=not processing)
    ledger.expire(int(time.time()))
    if ledger.conflicts:
        report(DuplicateIdentityError())
        print(f"Skipped {ledger.conflicts} ambiguous identities.")
    if os.getenv("SCRAPER_LEDGER_ONLY")=="true":
        for name,count in ledger.sql.execute("SELECT dataset,count(*) FROM published_rows GROUP BY dataset"):
            print(f"{name}: {count} unexpired records")
    else:
        for name in ("saved","live"):
            signal_progress()
            saved=name=="saved"
            records=list(ledger.rows(name))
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
        write_json("build/records.json",output)
    if live or ledger.sql.total_changes or s["last_processed"] is None:
        s["last_processed"]=int(time.time())
    ledger.save()
    write_json(scheduler.PATH,s)
    if c["logging"]["performance_metrics"]:
        print(f"Processing time: {time.monotonic()-started:.3f} seconds")
    return failed or saved_failed


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    import resource
    memory=load_config()["optimization"]["memory_safety_limit_mb"]*1024**2
    resource.setrlimit(resource.RLIMIT_AS,(memory,memory))
    parser.add_argument("--check-saved", action="store_true")
    parser.add_argument("--recover-interruption", action="store_true")
    args = parser.parse_args()
    if args.recover_interruption:
        if args.live or args.check_saved:
            parser.error("Recovery must run offline")
        cfg=load_config()
        state=scheduler.load()
        if state["outstanding_request"]:
            scheduler.finish(cfg,state,False,int(time.time()))
        state.update(partial=True,pending_publication=True)
        write_json(scheduler.PATH,state)
    # A handled failure has already finalized local state, including source backoff.
    if main(args.live, check_saved=args.check_saved):
        raise SystemExit(42)
