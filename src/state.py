from .errors import PersistenceError
import json
import os
from tempfile import NamedTemporaryFile
from datetime import datetime
from pathlib import Path

TTL = 48 * 3600
STATE = Path("data/state.json")


def ingest(bucket, projected, now, zone, replace=False, timestamps=None, start=1, update=True):

    incoming = set()
    for key, values in projected:
        if key in incoming:
            continue
        incoming.add(key)
        if key not in bucket["seen"]:
            first = min(now, timestamps.get(values.get("url"), now)) if timestamps else now
            day = datetime.fromtimestamp(first, zone).date().isoformat()
            serial = bucket["counters"].get(day, start - 1) + 1
            bucket["counters"][day] = serial
            bucket["seen"][key] = [first, day, serial]
        first, date, serial = bucket["seen"][key]
        if now < first + TTL and (update or key not in bucket["records"]):
            bucket["records"][key] = dict(first_seen=first, expires=first + TTL, day=date,
                                          serial=serial, fields=values)
    for key, record in list(bucket["records"].items()):
        if now >= record["expires"] or (replace and key not in incoming):
            del bucket["records"][key]


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    blob=(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if path == STATE and len(blob)>16*1024*1024:
        raise PersistenceError("Checkpoint exceeds repository budget")
    if path.exists() and path.read_bytes()==blob:
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        draft = Path(file.name)
        try:
            file.write(blob)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            draft.replace(path)
        finally:
            draft.unlink(missing_ok=True)
