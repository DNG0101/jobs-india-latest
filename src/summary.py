"""Summarize one run attempt using sanitized, independently verified observations."""
import json
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .checkpoint import CHECKOUT
from .config import load_config
from .ledger import IST, public_counts
from .metrics import observations
from .validation import scheduler_state


def stamp(value):
    return datetime.fromtimestamp(value,IST).strftime("%Y-%m-%d %H:%M:%S IST") if value else "—"


def outcomes(env,metrics,progress,state):
    process=env.get("PROCESS")
    if env.get("OUTCOME")=="cancelled" or metrics.get("cancelled"):
        scrape="CANCELLED"
    elif metrics.get("timed_out"):
        scrape="TIMED_OUT"
    elif process and process!="0":
        scrape="PARTIAL_SUCCESS" if progress.get("accepted") or progress.get("returned") or progress.get("updated") else "FAILED"
    elif metrics.get("incomplete"):
        scrape="PARTIAL_SUCCESS"
    elif progress.get("invalid") or progress.get("conflicts") or metrics.get("invalid"):
        scrape="PARTIAL_SUCCESS" if progress.get("processed") else "FAILED"
    elif metrics.get("metrics_incomplete") and env.get("FETCH")=="true":
        scrape="PARTIAL_SUCCESS" if progress.get("processed") else "UNKNOWN"
    elif metrics.get("requests"):
        scrape="SUCCESS" if process=="0" else "FAILED"
    elif env.get("FETCH")=="true" or env.get("PLAN")=="failure":
        scrape="FAILED"
    else:
        scrape="SKIPPED"
    if env.get("DEPLOY")=="success":
        pub="SUCCESS" if env.get("ACK")=="success" else "PUBLICATION_PENDING"
    elif env.get("STAGE")=="failure" or env.get("DEPLOY_DUE")=="true":
        pub="PUBLICATION_FAILED"
    else:
        pub="PUBLICATION_PENDING" if state.get("pending_publication") else "SKIPPED"
    overall=scrape
    if env.get("OUTCOME")=="cancelled":
        overall="CANCELLED"
    elif env.get("OUTCOME")=="failure" or pub=="PUBLICATION_FAILED":
        overall="FAILED"
    elif env.get("MODE")=="recovery" and env.get("POST")=="success" and not state.get("pending_publication"):
        overall="RECOVERED"
    elif scrape=="SKIPPED" and pub!="SKIPPED":
        overall=pub
    return overall,scrape,pub


def report():
    env=os.environ
    end=time.time()
    start=int(env.get("EXEC_STARTED",end))
    metrics=observations()
    state={}
    active=today=storage=None
    if env.get("POST")=="success":
        directory=CHECKOUT/"data"
        state=scheduler_state(json.loads((directory/"scheduler.json").read_bytes()))
        storage=(directory/"ledger.sqlite3").stat().st_size
        uri=(directory/"ledger.sqlite3").resolve().as_uri()+"?mode=ro"
        with closing(sqlite3.connect(uri,uri=True)) as db:
            counts=public_counts(db,load_config(),int(end))
            active=sum(counts.values())
            today=counts.get(datetime.fromtimestamp(end,IST).date().isoformat(),0)
    execution=env["GITHUB_RUN_ID"]+"."+env["GITHUB_RUN_ATTEMPT"]
    progress=state.get("ingestion_progress",{}).get("live",{})
    if (progress.get("run_id"),progress.get("attempt"))!=(env["GITHUB_RUN_ID"],env["GITHUB_RUN_ATTEMPT"]):
        progress={}
    overall,scrape,pub=outcomes(env,metrics,progress,state)
    default=None if metrics.get("requests") and not progress else 0
    valid=metrics.get("valid",progress.get("total"))
    processed=progress.get("processed",0)
    elapsed=progress.get("elapsed")
    rows={
        "Execution ID":execution,"Execution started":stamp(start),"Execution completed":stamp(end),
        "Execution status":overall,"Scraping status":scrape,"Publication status":pub,
        "Preflight and reservation":env.get("PLAN"),"Postflight":env.get("POST"),
        "Scraping enabled":metrics.get("enabled"),"Scraping due":metrics.get("due"),
        "Source API requests":metrics.get("requests",None if metrics.get("metrics_incomplete") else 0),"HTTP response status":metrics.get("http"),
        "Response size (wire bytes)":metrics.get("response_bytes"),"Total source records":metrics.get("total"),
        "Valid extracted records":valid,"Invalid records":progress.get("invalid",metrics.get("invalid",default)),
        "Duplicate records (including updates)":progress.get("duplicates",0)+progress.get("updated",0) if progress else default,
        "Returning records after expiry":progress.get("returned",default),
        "New accepted records":progress.get("accepted",default),"Updated existing records":progress.get("updated",default),
        "Committed checkpoints":metrics.get("checkpoints",0),
        "Unprocessed valid candidates":valid-processed if valid is not None and (progress or not valid) else default,
        "Expired records removed":metrics.get("expired"),"Empty date files removed":metrics.get("removed_dates",0 if pub=="SKIPPED" else None),
        "Unchanged heartbeat":env.get("IDLE")=="true",
        "Ledger capacity used (%)":round(storage*100/(16*1024**2),2) if storage else None,
        "Current active records":active,"Today’s active records":today,
        "Last successful scraping time":stamp(state.get("last_success")),"Next automatic scrape eligible":stamp(state.get("next_eligible")),
        "Run mode":env.get("MODE"),
        "Circuit breaker":state.get("circuit"),"Pending publication":state.get("pending_publication"),
        "Execution duration (s)":end-start,
    }
    logging=load_config()["logging"] if env.get("CONFIG_OK")=="success" else {"performance_metrics":False,"workflow_summary":True}
    if logging["performance_metrics"]:
        rows.update({"Download duration (s)":metrics.get("download"),"Parsing duration (s)":metrics.get("parsing"),
                     "Extraction duration (s)":metrics.get("extraction"),"Records processed/s":processed/elapsed if elapsed else None,
                     "Duplicate lookup (s)":progress.get("lookup"),"Persistence (s)":metrics.get("persistence"),
                     "Retention (s)":metrics.get("retention"),"Peak Python process RSS (KiB)":metrics.get("rss"),
                     "Deployment preparation (s)":metrics.get("preparation"),"Deployment (s)":metrics.get("deployment")})
    lines=["## Execution "+execution,"","| Metric | Result |","|---|---|"]
    for name,value in rows.items():
        if isinstance(value,float):
            value=round(value,6)
        lines.append(f"| {name} | {value if value is not None else '—'} |")
    if metrics.get("metrics_incomplete"):
        lines.extend(["","**Warning** Some execution measurements are unavailable."])
    if "search_groups" in metrics and "search_expected" in metrics:
        groups=metrics["search_groups"]
        expected=metrics["search_expected"]
        lines.extend(["","### Search results before deduplication",
                      f"Usable groups {sum(g['ok'] for g in groups)} of {expected} requested.",
                      "Numbers follow unique browser URL order." if len(groups)==expected else
                      "Response positions only. A short response cannot identify which URL was omitted.",
                      "", "| Position | Status | Hits | Valid | Filtered | Invalid |",
                      "|---|---|---|---|---|---|"])
        for i,g in enumerate(groups,1):
            if g["ok"]:
                lines.append(f"| {i} | OK | {g['hits']} | {g['valid']} | {g['filtered']} | {g['invalid']} |")
            else:
                lines.append(f"| {i} | Invalid group | — | — | — | — |")
    result="\n".join(lines)
    print(result)
    if logging["workflow_summary"]:
        with open(env["GITHUB_STEP_SUMMARY"],"a") as file:
            print(result,file=file)


if __name__=="__main__":
    report()
