"""Admission and acknowledgement for a single serialized heartbeat."""
from .errors import ConfigurationValidationError
import argparse
import hashlib
import subprocess
import json
import os
import time
from pathlib import Path
from .api_client import allow_request, provider_deadline
from .remotive import SEARCH_API
from .validation import scheduler_state
from .config import load_config
from .state import STATE, write_json

PATH = Path("data/scheduler.json")
MODES = ("normal","immediate","cleanup","publication","recovery","validate","test")


def load():
    return scheduler_state(json.loads(PATH.read_text())) if PATH.exists() else {
        "last_attempt": None, "last_success": None, "last_processed": None, "next_eligible": None,
        "consecutive_failures": 0, "circuit": "closed", "open_until": 0, "pending_publication": False,
        "published_digest": None, "pending_digest": None, "last_run": None, "publication_failures": 0,
        "publication_after": 0, "initial_enabled_at": None, "outstanding_request": False,
        "remotive_attempts": json.loads(STATE.read_text()).get("remotive_attempts",[]) if STATE.exists() else []}


def decide(c, s, mode, now, run):
    if mode not in MODES:
        raise ConfigurationValidationError("Unknown scheduler mode")
    if mode in ("validate","test"):
        return False
    cfg = c["scraping"]
    span = cfg["interval_minutes"] * 60
    if s["outstanding_request"] and s["last_run"] != run:
        finish(c,s,False,now)
    if not cfg["enabled"]:
        s["initial_enabled_at"] = None
        s["next_eligible"] = None
        return False
    if c["source"]["authentication_secret_name"] and os.getenv("HAS_SOURCE_CREDENTIAL")=="false":
        s["next_eligible"]=None
        return False
    if s["initial_enabled_at"] is None:
        s["initial_enabled_at"] = now
    maximum=cfg.get("maximum_automatic_per_day",4)
    cadence=cfg.get("eligibility_minutes",30)*60
    # Use heartbeat slots so a few seconds of runner jitter never skip a check.
    if mode=="normal" and os.getenv("GITHUB_EVENT_NAME")=="schedule":
        slot=(now//1800)*1800
        if slot < s.get("last_check",-cadence)+cadence:
            return False
        s["last_check"]=slot
    base = s["last_attempt"]
    due = base+span if base is not None else s["initial_enabled_at"]+(0 if cfg["run_on_initial_setup"] else span)
    url = c["source"]["api_url"]
    s["next_eligible"] = max(due,s["open_until"],s.get("source_retry_at",0),provider_deadline(s,url,maximum=maximum))
    if s["pending_publication"] and c["publishing"]["enabled"]:
        # Prioritize the original deployment, regular retries and one delayed
        # probe. After that, allow new data to advance the snapshot.
        if s["publication_failures"]<=c["recovery"]["publication_max_retries"]+1:
            return False
    if mode not in ("normal","immediate") or s["last_run"]==run or now<max(s["open_until"],s.get("source_retry_at",0)):
        return False
    manual = mode=="immediate" and (
        (c["source"]["method"]=="GET" and c["source"]["adapter"]=="remotive") or
        (url==SEARCH_API and c["source"]["adapter"]=="direct_jobs" and c["source"]["method"]=="POST"))
    if (mode=="normal" and now<due) or not allow_request(s,url,now,manual=manual,maximum=maximum):
        return False
    s.update(last_attempt=now,next_eligible=max(now+span,provider_deadline(s,url,maximum=maximum)),last_run=run,outstanding_request=True)
    if url==SEARCH_API:
        from .search_status import checks
        # An interrupted attempt must never inherit the last successful badges.
        s["search_checks"]=checks(c["source"]["search_url"],now,failure="interrupted")
    if s["circuit"]=="open":
        s["circuit"]="half_open"
    return True


def finish(c,s,success,now, *, retry_at=0, qualifying=True):
    s["outstanding_request"]=False
    if retry_at:
        s["source_retry_at"]=max(retry_at,s.get("source_retry_at",0))
        s["next_eligible"]=max(s["next_eligible"] or 0,s["source_retry_at"])
    if success:
        s.update(source_retry_at=0,last_success=now, consecutive_failures=0,circuit="closed",open_until=0)
    elif qualifying:
        s["consecutive_failures"]+=1
        cb=c["circuit_breaker"]
        if cb["enabled"] and s["consecutive_failures"]>=cb["consecutive_source_failure_threshold"]:
            s["open_until"]=now+cb["cooldown_minutes"]*60
            s["next_eligible"]=max(s["next_eligible"] or 0,s["open_until"])
            s["circuit"]="open"


def output(key,value):
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as out:
            print(f"{key}={value}",file=out)


def input_digest(state):
    """Bind an acknowledged site to the exact checkout, database and public status."""
    head=subprocess.check_output(["git","rev-parse","HEAD"],timeout=10).strip()
    with Path("data/ledger.sqlite3").open("rb") as source:
        ledger=hashlib.file_digest(source,"sha256").digest()
    status={k:state.get(k) for k in ("partial","consecutive_failures","last_success",
            "last_run","search_checks","outstanding_request","ingestion_progress","pending_digest")}
    return hashlib.sha256(head+ledger+json.dumps(status,sort_keys=True).encode()).hexdigest()


def idle_heartbeat(c,state,mode,now):
    """Never omit cleanup, a request, a retry, or a changed build."""
    if (mode!="normal" or os.getenv("GITHUB_EVENT_NAME")!="schedule" or
            c["source"]["adapter"]!="direct_jobs" or state["pending_publication"] or
            state["outstanding_request"] or not state["published_digest"] or
            state["pending_digest"]!=state["published_digest"] or not state.get("staged_inputs")):
        return False
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect("file:data/ledger.sqlite3?mode=ro",uri=True)) as db:
        if db.execute("SELECT 1 FROM active WHERE expires_at<=? LIMIT 1",(now+1200,)).fetchone():
            return False
    return state["staged_inputs"]==input_digest(state)


def site_digest():
    h=hashlib.sha256()
    for p in sorted(Path("dist").rglob("*")):
        if p.is_file():
            h.update(p.as_posix().encode()+b"\0"+hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def probe_at(c,s):
    return s["publication_after"]+max(3600,c["scraping"]["interval_minutes"]*60)


def publication(c,s,mode,now):
    digest=site_digest()
    if digest!=s["pending_digest"]:
        s.update(pending_digest=digest,publication_failures=0,publication_after=0)
    s["pending_publication"]=digest!=s["published_digest"]
    manual = mode=="publication" or (mode=="recovery" and os.getenv("GITHUB_EVENT_NAME")=="workflow_dispatch")
    limit=c["recovery"]["publication_max_retries"]
    failures=s["publication_failures"]
    due=s["publication_after"]
    if failures==limit+1:
        due=probe_at(c,s)
    automatic=failures<=limit+1 and now>=due
    return c["publishing"]["enabled"] and s["pending_publication"] and (manual or automatic)



def verify_dashboard(state, mode):
    """Bind a passed browser check to the exact frontend and publisher inputs."""
    import sys
    from .errors import PublicationError
    root=Path(__file__).resolve().parents[1]
    stamp=hashlib.sha256(subprocess.check_output([
        "git","-C",str(root),"rev-parse","HEAD:frontend","HEAD:src/publisher.py",
        "HEAD:tests/frontend/browser_check.py","HEAD:tests/fixtures/remotive-config.json",
        "HEAD:tests/fixtures/industry-url.txt"],timeout=10)).hexdigest()
    if state.get("verified_dashboard")==stamp:
        return
    # The normal push job already ran this check on the same checkout.
    if os.getenv("GITHUB_EVENT_NAME")!="push" or mode=="recovery":
        print("Checking changed dashboard before deployment.")
        env={k:os.environ[k] for k in ("PATH","HOME","LANG","TMPDIR","XDG_RUNTIME_DIR") if k in os.environ}
        try:
            subprocess.run([sys.executable,"tests/frontend/browser_check.py"],
                           cwd=root,env=env,check=True,timeout=110)
        except (OSError,subprocess.SubprocessError):
            raise PublicationError.issue("Dashboard check failed. Keep the previous deployment and inspect the browser test.") from None
    state["verified_dashboard"]=stamp


def cli():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=("plan","stage","ack","nack"))
    parser.add_argument("mode",choices=MODES,default="normal",nargs="?")
    args=parser.parse_args()
    c=load_config()
    s=load()
    now=int(time.time())
    if args.action=="plan":
        ok=decide(c,s,args.mode,now,os.environ["GITHUB_RUN_ID"])
        from .metrics import emit
        emit(enabled=c["scraping"]["enabled"],due=ok or bool(c["scraping"]["enabled"] and s["next_eligible"] and now>=s["next_eligible"]))
        if not ok and args.mode in ("normal","immediate"):
            if not c["scraping"]["enabled"]:
                reason="Scraping is disabled in config.json"
            elif c["source"]["authentication_secret_name"] and os.getenv("HAS_SOURCE_CREDENTIAL")=="false":
                reason="Missing source credential. Set the Actions secret named by source.authentication_secret_name"
                print("::warning::"+reason)
            elif s["last_run"]==os.environ["GITHUB_RUN_ID"]:
                reason="This run already reserved a request. Start a new workflow run"
            elif s["pending_publication"] and c["publishing"]["enabled"] and s["publication_failures"]<=c["recovery"]["publication_max_retries"]+1:
                reason="Pending publication takes priority"
            elif now < max(s["open_until"],s.get("source_retry_at",0)):
                reason="Source cooldown or Retry-After is active"
            elif args.mode=="immediate":
                reason="Source request spacing or provider limit is active"
            else:
                reason="Automatic check interval, scrape interval or daily budget is active"
            print(reason)
            if os.getenv("GITHUB_STEP_SUMMARY") and c["logging"]["workflow_summary"]:
                with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as summary:
                    print(f"**Collection skipped** — {reason}.\n",file=summary)
        idle=not ok and idle_heartbeat(c,s,args.mode,now)
        if idle:
            print("Verified unchanged publication. No processing or rebuild required.")
        output("idle",str(idle).lower())
        output("fetch",str(ok).lower())
        output("secret",c["source"]["authentication_secret_name"] or "UNCONFIGURED_SOURCE_SECRET")
        print("Source request "+("reserved" if ok else "skipped")+f" ({args.mode}).")
    elif args.action=="stage":
        deploy=publication(c,s,args.mode,now)
        if deploy and os.getenv("GITHUB_ACTIONS")=="true":
            verify_dashboard(s,args.mode)
        output("deploy",str(deploy).lower())
        if os.getenv("GITHUB_ACTIONS")=="true" and c["source"]["adapter"]=="direct_jobs":
            s["staged_inputs"]=input_digest(s)
    elif args.action=="ack":
        from .metrics import emit
        dates=json.loads(Path("dist/data/dates.json").read_bytes())["dates"]
        if "published_dates" in s:
            emit(removed_dates=len(set(s["published_dates"])-set(dates)))
        s["published_dates"]=dates
        s.update(published_digest=s["pending_digest"],pending_publication=False,publication_failures=0,publication_after=0)
    else:
        import random
        s["pending_publication"]=True
        s["publication_failures"]+=1
        cfg=c["recovery"]
        delay=cfg["retry_backoff_seconds"]*2**min(s["publication_failures"]-1,cfg["publication_max_retries"])
        if s["publication_failures"] >= cfg["publication_max_retries"]:
            delay=max(delay, c["scraping"]["interval_minutes"]*60)
        s["publication_after"]=now+delay+random.randint(0,cfg["retry_backoff_seconds"])
    write_json(PATH,s)


if __name__=="__main__":
    cli()
