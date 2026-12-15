from .errors import PlatformError, ExtractionError, RecordValidationError
from urllib.parse import urlsplit
from .validation import public_fields, RecordFaults
from .identity import evidence
import hashlib
import json

from .json_input import parts, visit_records
from .remotive import SEARCH_API, collect, search_settings, search_plan, job_id, hit_job_id
from .saved_jobs import direct_job


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def value_at(obj, path):
    for part in parts(path):
        if isinstance(obj,list):
            if not part.isascii() or not part.isdecimal():
                raise KeyError(part)
            obj=obj[int(part)]
        else:
            obj=obj[part]
    return obj


def extract(payload, config):
    rows = value_at(payload, config["records_path"])
    if not isinstance(rows, list):
        raise ExtractionError("records_path must select an array")
    if config.get("count_path") and value_at(payload, config["count_path"]) != len(rows):
        raise ExtractionError("Feed count does not match response length")
    if config.get("adapter") == "remotive":
        rows = collect(payload, *search_settings())
    elif config.get("adapter", "generic") != "generic":
        raise ExtractionError("Unknown adapter")
    return project(rows, config)


def project(rows, config, *, reverse=True):
    projected = []
    keys = config["identity"]
    if not keys or any(k not in config["fields"] for k in keys):
        raise ExtractionError("identity must contain mapped fields")
    for row in (reversed(rows) if reverse else rows):
        fields = {}
        for name, path in config["fields"].items():
            try:
                value = value_at(row, path)
            except KeyError:
                value = None
            fields[name] = value
        if any(fields[k] in (None, "", []) for k in keys):
            raise RecordValidationError("Missing record identity")
        projected.append((digest([fields[k] for k in keys]), fields))
    return projected


def project_response(file, c, batch, faults=None):
    """Stage validated public records; ingestion starts only after full validation."""
    e,d=c["extraction"],c["deduplication"]
    discovery_start=c["scraping"].get("discovered_from")
    if discovery_start:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        today=datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    filters=search_settings(c["source"]["search_url"]) if c["source"]["adapter"]=="remotive" else None
    faults = faults or RecordFaults("live")
    ordinal=0

    import time
    from .metrics import emit
    extraction=0.0

    def visit(member,raw):
        nonlocal extraction
        start=time.perf_counter()
        try:
            project(member,raw)
        finally:
            extraction+=time.perf_counter()-start

    def project(member, raw):
        nonlocal ordinal
        ordinal+=1
        try:
            row=raw
            if c["source"]["adapter"]=="direct_jobs":
                row=direct_job(raw)
                if row is None:
                    return
                if discovery_start and not discovery_start<=row["discovered_on"][:10]<=today:
                    return
                row["id"]=row.pop("_source_id")
            elif filters is not None:
                matches=collect({"jobs":[raw]},*filters)
                if not matches:
                    return
                row={**raw,**matches[0]}

            def get(path):
                if path=="$key":
                    return member
                if path=="$value":
                    return row
                try:
                    return value_at(row,path)
                except (KeyError,TypeError,IndexError,ValueError):
                    return None

            fields={name:get(path) for name,path in e["fields"].items()}
            for index,key in enumerate(e["required_fields"]):
                value=fields[key]
                if value in (None,"",[],{}) or isinstance(value,str) and not value.strip():
                    raise RecordValidationError.issue(f"missing field mapped by extraction.required_fields[{index}]")
            namespace=[c["source"]["source_id"],urlsplit(c["source"]["api_url"]).hostname]
            if c["source"]["adapter"]=="direct_jobs" and urlsplit(c["source"]["api_url"]).hostname=="remotive.com":
                namespace=["saved-jobs","remotive.com"]
            identifiers=[(key,get(e["identity_fields"][key])) for key in d["identifier_priority"] if key!="fingerprint"]
            ident=evidence(namespace,identifiers,fields,d["fingerprint_fields"])
            projected={k:e["missing_value"] if v is None or v=="" else v for k,v in fields.items()}
            public_fields(projected)
        except (ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
            if isinstance(exc,PlatformError) and not isinstance(exc,(RecordValidationError,ExtractionError)):
                raise
            if not e["skip_invalid_records"]:
                raise
            faults.reject(ordinal,getattr(exc,"safe_detail","record shape or identity invalid"))
            return
        batch.append((ident,projected))

    start=time.perf_counter()
    if c["source"]["api_url"]==SEARCH_API:
        plan=search_plan(c["source"]["search_url"])
        expected=len(plan)
        from .search_status import url_id
        targets=[]
        for _,urls in plan:
            mapping={}
            for url in urls:
                mapping.setdefault(job_id(url),[]).append(url_id(url))
            targets.append({k:tuple(v) for k,v in mapping.items()})
        # Aligned with valid projections only. Share hashes across hits.
        origins=[]
        individual={}
        def search_hit(member,raw):
            nonlocal ordinal
            ids=targets[len(stats)]
            identifier=None if len(ids)==1 and None in ids else hit_job_id(raw)
            if identifier not in ids and None not in ids:
                ordinal+=1
                return
            before=(len(batch),faults.count)
            visit(member,raw)
            if len(batch)>before[0]:
                origins.append(ids.get(None,())+(ids.get(identifier,()) if identifier else ()))
            if identifier and identifier in ids:
                count=individual.setdefault(identifier,dict(hits=0,valid=0,invalid=0))
                count["hits"]+=1
                count["valid"]+=len(batch)-before[0]
                count["invalid"]+=faults.count-before[1]
        stats=[]
        previous=(0,len(batch),faults.count)

        def group_done(ok):
            nonlocal previous
            current=(ordinal,len(batch),faults.count)
            hits,valid,invalid=(x-y for x,y in zip(current,previous))
            previous=current
            stats.append(dict(ok=ok,hits=hits,valid=valid,invalid=invalid,filtered=hits-valid-invalid))
            if individual:
                stats[-1]["individual"]=individual.copy()
                individual.clear()

        groups=visit_records(file,e,c["safety"]["maximum_json_depth"],search_hit,
                             group_done=group_done,expected=expected)
        print(f"Search result groups received {groups} of {expected}")
        faults.search_groups=stats
        emit(search_groups=[{k:v for k,v in g.items() if k!="individual"} for g in stats],search_expected=expected,incomplete=groups!=expected)
        if len(stats)==expected:
            faults.origins=origins
        elif any(set(ids)!={None} for ids in targets):
            # A missing slot could route an unrelated title match to a general search.
            raise ExtractionError.issue("Incomplete job page batch. Cannot verify result positions")
        if not groups:
            raise ExtractionError.issue("No usable search result groups")
        if groups<expected:
            print("::warning::Incomplete search response. Preserving previously matched jobs.")
            faults.incomplete=True
    else:
        visit_records(file,e,c["safety"]["maximum_json_depth"],visit)
    emit(total=ordinal,valid=len(batch),invalid=faults.count,parsing=time.perf_counter()-start-extraction,
         extraction=extraction)
    if faults.count and not len(batch):
        raise ExtractionError("All candidate records invalid")
    return faults.count
