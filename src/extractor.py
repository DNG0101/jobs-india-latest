import hashlib
import json

from .remotive import collect, search_settings


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def value_at(obj, path):
    for part in path.split(".") if path else ():
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def extract(payload, config):
    rows = value_at(payload, config["records_path"])
    if not isinstance(rows, list):
        raise ValueError("records_path must select an array")
    if config.get("count_path") and value_at(payload, config["count_path"]) != len(rows):
        raise ValueError("Feed count does not match response length")
    if config.get("adapter") == "remotive":
        rows = collect(payload, *search_settings())
    elif config.get("adapter", "generic") != "generic":
        raise ValueError("Unknown adapter")
    return project(rows, config)


def project(rows, config):
    projected = []
    keys = config["identity"]
    if not keys or any(k not in config["fields"] for k in keys):
        raise ValueError("identity must contain mapped fields")
    for row in reversed(rows):
        fields = {}
        for name, path in config["fields"].items():
            try:
                value = value_at(row, path)
            except KeyError:
                value = None
            fields[name] = value
        if any(fields[k] in (None, "", []) for k in keys):
            raise ValueError("Missing record identity")
        projected.append((digest([fields[k] for k in keys]), fields))
    return projected


def configured_rows(payload,c):
    e,d=c["extraction"],c["deduplication"]
    rows=value_at(payload,e["records_path"])
    if not isinstance(rows,list):
        raise ValueError("records_path must select an array")
    selected=[]
    filters=search_settings(c["source"]["search_url"]) if c["source"]["adapter"]=="remotive" else None
    invalid=0
    for raw in reversed(rows):
        try:
            if not isinstance(raw,dict):
                raise ValueError("Expected an object")
            row=raw
            if filters is not None:
                matches=collect({"jobs":[raw]},*filters)
                if not matches:
                    continue
                row={**raw,**matches[0]}
            def get(path):
                try:
                    return value_at(row,path)
                except (KeyError,TypeError,IndexError,ValueError):
                    return None
            f={name:get(path) for name,path in e["fields"].items()}
            if any(f[k] in (None,"",[]) for k in e["required_fields"]):
                raise ValueError("Missing required field")
            for key in d["identifier_priority"]:
                if key=="fingerprint":
                    values=[f[k] for k in d["fingerprint_fields"]]
                    if not any(v not in (None,"",[]) for v in values):
                        raise ValueError("Missing identity")
                    ident=digest(["fingerprint",*values])
                else:
                    v=get(e["identity_fields"][key])
                    if v in (None,"",[]):
                        continue
                    ident=digest([v]) if key=="application_url" else digest([key,v])
                break
            selected.append((ident,{k:e["missing_value"] if v in (None,"") else v for k,v in f.items()}))
        except (ValueError,TypeError,KeyError,IndexError,AttributeError):
            if not e["skip_invalid_records"]:
                raise
            invalid+=1
    if invalid and not selected:
        raise ValueError("All candidate records invalid")
    return selected,invalid
