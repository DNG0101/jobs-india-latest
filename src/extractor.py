from .errors import ExtractionError, RecordValidationError
from urllib.parse import urlsplit
from .identity import evidence
import hashlib
import json

from .json_input import parts, visit_records
from .remotive import collect, search_settings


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


def project_response(file, c, batch):
    """Stage validated public records; ingestion starts only after full validation."""
    e,d=c["extraction"],c["deduplication"]
    filters=search_settings(c["source"]["search_url"]) if c["source"]["adapter"]=="remotive" else None
    invalid=0

    def visit(member, raw):
        nonlocal invalid
        try:
            row=raw
            if filters is not None:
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
            if any(fields[k] in (None,"",[]) for k in e["required_fields"]):
                raise RecordValidationError("Missing required field")
            namespace=[c["source"]["source_id"],urlsplit(c["source"]["api_url"]).hostname]
            identifiers=[(key,get(e["identity_fields"][key])) for key in d["identifier_priority"] if key!="fingerprint"]
            ident=evidence(namespace,identifiers,fields,d["fingerprint_fields"])
            projected={k:e["missing_value"] if v is None or v=="" else v for k,v in fields.items()}
        except (ValueError,TypeError,KeyError,IndexError,AttributeError):
            if not e["skip_invalid_records"]:
                raise
            invalid+=1
            return
        batch.append((ident,projected))

    visit_records(file,e,c["safety"]["maximum_json_depth"],visit)
    if invalid and not len(batch):
        raise ExtractionError("All candidate records invalid")
    return invalid
