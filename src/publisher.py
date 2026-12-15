"""Build and verify the complete, allowlisted public snapshot."""
from .errors import PublicationError, RetentionError, SerialNumberError
import hashlib
import json
import os
import time
from collections import Counter
from contextlib import closing
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .config import load_config
from .ledger import IST, Ledger, public_counts
from .identity import listing_key
from .main import SAVED_FIELDS
from .scheduler import load as scheduler_state
from .retention import expiry
from .validation import CREDENTIAL, PRIVATE_KEY

ASSETS = ("index.html", "app.js", "parse.js", "style.css", "favicon.svg", "404.html", "site/index.html")
DATA = {"date-window.json": dict, "records.json": dict, "jobs.json": list, "direct-jobs.json": list}


def encoded(value):
    return (json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n").encode()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def iso(seconds):
    if type(seconds) is not int:
        raise PublicationError("Expected UTC Unix seconds")
    return datetime.fromtimestamp(seconds,timezone.utc).isoformat().replace("+00:00","Z")


def checked_file(root,name):
    path=root/name
    if not path.is_file() or path.resolve()!=root.resolve()/name:
        raise PublicationError(f"Missing or linked publication input: {name}")
    return path


def publish(frontend=Path("frontend"), build=Path("build"), destination=Path("dist"), *, config=None, runtime=None, source=None, now=None):
    cfg=load_config() if config is None else config
    runtime=scheduler_state() if runtime is None else runtime
    if source is None:
        source=json.loads(checked_file(build,"records.json").read_bytes())
    cutoff=int(time.time()) if now is None else now
    serials=set()
    counts=Counter()
    groups={}
    public={k:cfg[k] for k in ("application","display","copy","pagination")}
    opt=cfg["optimization"]
    public["virtualize_after"]=opt["frontend_virtualization_threshold"] if opt["frontend_virtualization"] else None
    public.update(default_dataset=source["default_dataset"],datasets={},discovery_days=cfg["extraction"]["discovered_on"])
    days=cfg["scraping"].get("last_job_days")
    if days is not None:
        public["last_job_days"]=days
    public["live_discovery_filter"]=cfg["source"]["adapter"]=="direct_jobs"
    public["public_feed"]=cfg["source"]["adapter"]=="remotive"
    from .remotive import SEARCH_API, SEARCH_FILTERS, search_urls, search_query, job_id
    if (public["public_feed"] and cfg["source"]["api_url"]) or cfg["source"]["api_url"]==SEARCH_API:
        # Publish only the approved public website filters, never API settings.
        from urllib.parse import parse_qsl, urlencode, urlsplit
        filters=[(k,v) for k,v in parse_qsl(urlsplit(search_urls(cfg["source"]["search_url"])[0]).query)
                 if k in SEARCH_FILTERS]
        if cfg["source"]["api_url"]==SEARCH_API:
            filters=[(key,values[0]) for key,values in search_query(search_urls(cfg["source"]["search_url"])[0]).items()]
        first_url=search_urls(cfg["source"]["search_url"])[0]
        path=urlsplit(first_url).path if job_id(first_url) else "/remote-jobs"
        public["browse_link"]="https://remotive.com"+path+("?" + urlencode(filters) if filters and not job_id(first_url) else "")
    if public["default_dataset"] not in ("live","saved"):
        raise PublicationError("Invalid default dataset")
    if public["public_feed"]:
        # The public feed has no blur flag. Never substitute it for direct results.
        public["default_dataset"]="saved"
    status=dict(publication="published",scraping_enabled=cfg["scraping"]["enabled"],
                partial=bool(source["partial"]),source_failures=runtime["consecutive_failures"],
                last_successful_scrape=iso(source["last_success"]) if source["last_success"] is not None else None,
                interval_minutes=cfg["scraping"]["interval_minutes"])
    if cfg["source"]["api_url"]==SEARCH_API:
        from .search_status import public_checks,url_id
        allowed_origins={url_id(u) for u in search_urls(cfg["source"]["search_url"])}
        verified=public_checks(cfg["source"]["search_url"],runtime)
        if verified:
            status["search_checks"]=verified
    if cfg["source"]["api_url"]==SEARCH_API and not status["last_successful_scrape"]:
        status["awaiting_search"]=True
    progress=runtime.get("ingestion_progress",{}).get("live",{})
    # Publish only the aggregate count when the latest completed run was all repeats.
    if (runtime.get("last_run") and progress.get("run_id")==runtime["last_run"]
            and not runtime.get("outstanding_request") and not status["partial"]
            and not status["source_failures"] and status["last_successful_scrape"]
            and progress.get("total",0)>0 and progress["total"]==progress.get("duplicates")):
        status["repeated_matches"]=progress["total"]
    compat=dict(timezone="Asia/Kolkata",default_dataset=public["default_dataset"],last_success=source["last_success"],
                partial=status["partial"],**{k:public[k] for k in ("application","display","copy","pagination")})
    aliases={}
    for dataset in ("saved","live"):
        section=source[dataset]
        cols=list(SAVED_FIELDS if dataset=="saved" else cfg["extraction"]["fields"])
        label="Direct employer links" if dataset=="saved" else (
            "Remotive public feed" if public["public_feed"] else cfg["application"]["name"])
        credit="Remotive" if dataset=="saved" else cfg["source"]["attribution"]
        meta=dict(name=label,attribution=credit,columns=cols)
        public["datasets"][dataset]=meta
        legacy=[]
        exports=[]
        keys=set()
        records=section["records"]
        direct=dataset=="live" and public["live_discovery_filter"]
        if direct:
            seen=set()
            records=sorted(records,key=lambda r:(r["date"],r["serial_number"]))
        for row in records:
            day,serial,first,end=(row[k] for k in ("date","serial_number","first_scraped_at","expires_at"))
            if type(first) is not int or type(end) is not int or end!=expiry(first,days) or datetime.fromtimestamp(first,IST).date().isoformat()!=day:
                raise RetentionError()
            if end<=cutoff:
                continue
            if first>cutoff:
                raise RetentionError()
            if (day,serial) in serials:
                raise SerialNumberError()
            serials.add((day,serial))
            if type(serial) is not int or serial<1 or (day,serial) in keys:
                raise SerialNumberError()
            if not isinstance(row["fields"],dict):
                raise PublicationError()
            if direct:
                key=listing_key(row["fields"],cols)
                if key in seen:
                    continue
                seen.add(key)
            counts[day]+=1
            keys.add((day,serial))
            fields={k:row["fields"][k] for k in cols if k in row["fields"]}
            item=dict(dataset=dataset,serial_number=serial,date=day,first_scraped_at=iso(first),
                      expires_at=iso(end),fields=fields,legacy_slot=bool(row.get("legacy_slot")))
            if direct and row.get("fixed_discovery") is True:
                item["fixed_discovery"]=True
            if dataset=="live" and cfg["source"]["api_url"]==SEARCH_API:
                origins=sorted(allowed_origins.intersection(row.get("origins",())))
                if origins:
                    item["origins"]=origins
            groups.setdefault(day,[]).append(item)
            legacy.append(dict(item,first_scraped_at=first,expires_at=end,first_seen=first,expires=end,day=day,serial=serial))
            flat=fields.copy()
            if dataset=="saved" or cfg["source"]["adapter"]=="remotive":
                flat.update(company_name=fields.get("company"))
                flat["locations" if dataset=="saved" else "candidate_required_location"]=fields.get("location")
            exports.append(flat)
        compat[dataset]=dict(meta,records=legacy,dates=sorted({d for d,_ in keys}))
        aliases["direct-jobs.json" if dataset=="saved" else "jobs.json"]=exports
        if dataset=="live" and public["live_discovery_filter"]:
            aliases["direct-jobs.json"]=exports
    parts={"public_config":public,"status":status}
    dates=sorted(groups,reverse=True)
    for day in dates:
        parts[day]={"date":day,"records":sorted(groups[day],key=lambda r:(r["serial_number"],r["dataset"]))}
    # Encode large date partitions once. The envelope must remain byte-identical.
    parts={k:encoded(v) for k,v in parts.items()}
    version=sha(encoded({"counts":dict(counts),"parts":{k:sha(v) for k,v in parts.items()}}))
    prefix=encoded(dict(schema_version=1,snapshot=version))[:-2]+b","
    files={}
    hashes={}
    for name in list(parts):
        blob=prefix+parts.pop(name)[1:]
        hashes[name]=sha(blob)
        files["data/"+name+".json"]=blob
    files["data/dates.json"]=encoded(dict(schema_version=1,snapshot=version,dates=dates,counts=dict(counts),hashes=hashes))
    files["jobs.json"]=encoded(aliases["jobs.json"])
    files["direct-jobs.json"]=(files["jobs.json"] if aliases["direct-jobs.json"] is aliases["jobs.json"]
                               else encoded(aliases["direct-jobs.json"]))
    files["records.json"]=encoded(compat)
    files["date-window.json"]=encoded({"discovered_on":public["discovery_days"]})
    for day in dates:
        partition=json.loads(files["data/"+day+".json"])
        if len(partition["records"])!=counts[day] or any(row["date"]!=day for row in partition["records"]):
            raise PublicationError.issue("Date partition count or assignment mismatch")
    destination.mkdir(exist_ok=False)
    for name in ASSETS:
        target=destination/name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(checked_file(frontend,name),target)
    # Each HTML release references exactly the script and styles it was built with.
    index = destination / "index.html"
    html = index.read_text(encoding="utf-8")
    for asset in ("app.js", "style.css"):
        path = destination / asset
        versioned = path.with_stem(f"{path.stem}.{sha(path.read_bytes())[:20]}")
        path.rename(versioned)
        html = html.replace(f'"./{asset}"', f'"./{versioned.name}"')
    index.write_text(html, encoding="utf-8")
    (destination/"data").mkdir()
    for name,blob in files.items():
        (destination/name).write_bytes(blob)
    for name,blob in files.items():
        actual=checked_file(destination,name).read_bytes()
        if actual!=blob or not isinstance(json.loads(actual),DATA.get(name,dict)):
            raise PublicationError(f"Invalid public output: {name}")


def scan_public_files(root):
    secrets=[os.environ[key] for key in ("SOURCE_TOKEN","PUBLICATION_GITHUB_TOKEN") if os.environ.get(key)]
    needles={value.encode() for value in secrets}
    needles.update(json.dumps(value,ensure_ascii=False)[1:-1].encode() for value in secrets)
    for path in root.rglob("*"):
        if path.is_dir():
            continue
        blob=path.read_bytes()
        if CREDENTIAL.search(blob) or any(value in blob for value in needles):
            raise PublicationError.issue("Credential-like value in public output")
        if path.suffix==".json":
            def check_keys(pairs):
                result={}
                for key,value in pairs:
                    if key in result or PRIVATE_KEY.fullmatch(key.replace("-","_")):
                        raise PublicationError.issue("Repeated or credential-bearing public JSON key")
                    result[key]=value
                return result
            json.loads(blob,object_pairs_hook=check_keys)


def publish_checkpoint():
    from .checkpoint import verify
    cfg=load_config()
    runtime=scheduler_state()
    cutoff=int(time.time())
    source={"default_dataset":"live","partial":runtime.get("partial",False),"last_success":runtime["last_success"]}
    ledger=Ledger()
    with closing(ledger.sql) as db:
        verify(db)
        ledger.maintain(cutoff,cfg)
        ledger.save()
        ledger_counts=public_counts(db,cfg)
        if cfg["logging"]["performance_metrics"]:
            identities=db.execute("SELECT count(*) FROM identities").fetchone()[0]
            pages=db.execute("PRAGMA page_count").fetchone()[0]
            size=pages*db.execute("PRAGMA page_size").fetchone()[0]
            line=f"Identity registry: {identities} entries. Ledger: {size} bytes of 16 MiB."
            print(line)
            if cfg["logging"]["workflow_summary"] and os.getenv("GITHUB_STEP_SUMMARY"):
                with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as summary:
                    print(line,file=summary)
        for dataset in ("saved","live"):
            source[dataset]={"records":list(ledger.rows(dataset))}
    publish(config=cfg,runtime=runtime,source=source,now=cutoff)
    if json.loads(Path("dist/data/dates.json").read_bytes())["counts"]!=ledger_counts:
        raise PublicationError.issue("Public date counts differ from the verified ledger")
    scan_public_files(Path("dist"))


if __name__=="__main__":
    publish_checkpoint()
