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
