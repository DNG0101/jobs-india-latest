"""Read one local, published v1 date partition. This module has no network client."""
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path


def records(public_directory, day, dataset="live", *, now=None):
    """Return approved, unexpired rows in stored serial order from one snapshot."""
    if date.fromisoformat(day).isoformat()!=day or dataset not in {"live","saved"}:
        raise ValueError("Expected an ISO date and a public dataset")
    now=now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise ValueError("Expected a timezone-aware cutoff")
    root=Path(public_directory).resolve()
    def read(name):
        path=root/"data"/(name+".json")
        if path.resolve()!=path or path.stat().st_size>8*1024**2:
            raise ValueError("Invalid public file")
        return path.read_bytes()
    index=json.loads(read("dates"))
    version=index["snapshot"]
    if index["schema_version"]!=1 or not re.fullmatch("[a-f0-9]{64}",version):
        raise ValueError("Unsupported public snapshot")
    def part(name):
        blob=read(name)
        if hashlib.sha256(blob).hexdigest()!=index["hashes"][name]:
            raise ValueError("Snapshot checksum mismatch")
        obj=json.loads(blob)
        if obj["schema_version"]!=1 or obj["snapshot"]!=version:
            raise ValueError("Mixed snapshot versions")
        return obj
    if day not in index["dates"]:
        return []
    columns=part("public_config")["datasets"][dataset]["columns"]
    page=part(day)
    if page["date"]!=day or len(page["records"])!=index["counts"][day]:
        raise ValueError("Invalid date partition")
    result=[]
    last=0
    for row in page["records"]:
        serial=row["serial_number"]
        if row["date"]!=day or type(serial) is not int or serial<=last:
            raise ValueError("Invalid date or serial sequence")
        last=serial
        if row["dataset"]==dataset and datetime.fromisoformat(row["expires_at"])>now:
            result.append({"date":day,"serial_number":serial,"first_scraped_at":row["first_scraped_at"],
                           "expires_at":row["expires_at"],"fields":{k:row["fields"][k] for k in columns if k in row["fields"]}})
    return result
