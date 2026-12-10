"""Transactional identity aliases, shared daily sequences and individually expiring rows."""
from .errors import ResourceLimitError, StateCorruptionError
import json
import sqlite3
import time
from .metrics import emit
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from .identity import evidence
from .state import STATE, TTL, write_json

DB=Path("data/ledger.sqlite3")
IST=ZoneInfo("Asia/Kolkata")
SCHEMA="""
CREATE TABLE identities(uid INTEGER PRIMARY KEY, strong TEXT UNIQUE);
CREATE TABLE aliases(kind TEXT NOT NULL, hash TEXT NOT NULL, uid INTEGER NOT NULL REFERENCES identities, PRIMARY KEY(kind,hash,uid)) WITHOUT ROWID;
CREATE INDEX alias_owner ON aliases(uid,kind);
CREATE TABLE counters(date TEXT PRIMARY KEY, last INTEGER NOT NULL CHECK(last>=1)) WITHOUT ROWID;
CREATE TABLE active(uid INTEGER PRIMARY KEY REFERENCES identities, dataset TEXT NOT NULL, first_scraped_at INTEGER NOT NULL,
 expires_at INTEGER NOT NULL, date TEXT NOT NULL, serial_number INTEGER NOT NULL CHECK(serial_number>=1),
 fields TEXT NOT NULL, legacy_slot TEXT NOT NULL DEFAULT '', UNIQUE(date,serial_number,legacy_slot));
CREATE INDEX active_expiry ON active(expires_at);
CREATE INDEX active_view ON active(dataset,date,serial_number);
CREATE TABLE scopes(dataset TEXT PRIMARY KEY,scope TEXT NOT NULL);
"""


class Ledger:
    def __init__(self,path=DB):
        DB.parent.mkdir(exist_ok=True)
        self.sql=sqlite3.connect(path)
        self.sql.execute("PRAGMA foreign_keys=ON")
        self.sql.execute("PRAGMA secure_delete=ON")
        self.conflicts=0
        self.lookup_seconds=0.0
        try:
            version=self.sql.execute("PRAGMA user_version").fetchone()[0]
            if version==0:
                old=json.loads(STATE.read_text()) if path==DB and STATE.exists() else {"version":1,"sources":{}}
                if old["version"]!=1:
                    raise StateCorruptionError("Global ledger missing; restore the checkpoint")
                self.sql.executescript("BEGIN IMMEDIATE;"+SCHEMA)
                self.migrate(old)
                if path==DB and Path(".git").exists():
                    self.import_historical_hashes()
                self.sql.execute("PRAGMA user_version=1")
                self.sql.commit()
            elif version!=1:
                raise StateCorruptionError("Unsupported ledger version")
            if self.sql.execute("PRAGMA quick_check").fetchone()!=("ok",):
                raise StateCorruptionError("Invalid SQLite checkpoint")
        except BaseException:
            self.sql.rollback()
            self.sql.close()
            raise

    def migrate(self,old):
        for name,b in old["sources"].items():
            self.sql.execute("INSERT INTO scopes VALUES (?,?)",(name,b["scope"]))
            for day,n in b["counters"].items():
                self.sql.execute("INSERT INTO counters VALUES (?,?) ON CONFLICT(date) DO UPDATE SET last=max(last,excluded.last)",(day,n))
            for key,(first,day,serial) in b["seen"].items():
                r=b["records"].get(key)
                uid=self.sql.execute("INSERT INTO identities DEFAULT VALUES").lastrowid
                self.alias("legacy",key,uid)
                if r is None:
                    continue
                fields=r["fields"]
                try:
                    _,url,fp,_=evidence("",[("application_url",fields.get("url"))],fields,["title","company","location"])
                except ValueError:
                    url=fp=None
                self.alias("url",url,uid)
                self.alias("fp",fp,uid)
                if r["first_seen"]!=first or r["day"]!=day or r["serial"]!=serial or r["expires"]!=first+TTL:
                    raise StateCorruptionError("Inconsistent pre-migration record")
                duplicate=self.sql.execute("SELECT 1 FROM active WHERE date=? AND serial_number=?",(day,serial)).fetchone()
                if duplicate:
                    self.sql.execute("UPDATE active SET legacy_slot=dataset WHERE date=? AND serial_number=? AND legacy_slot=''",(day,serial))
                self.sql.execute("INSERT INTO active VALUES (?,?,?,?,?,?,?,?)",
                    (uid,name,first,r["expires"],day,serial,json.dumps(fields),name if duplicate else ""))

    def import_historical_hashes(self):
        """Recover fingerprints and high-water marks from retired version-one scopes."""
        revisions=subprocess.check_output(["git","rev-list","--objects","HEAD","--","data/state.json"],text=True)
        for entry in revisions.splitlines():
            blob,_,name=entry.partition(" ")
            if name!="data/state.json":
                continue
            old=json.loads(subprocess.check_output(["git","cat-file","blob",blob]))
            if old.get("version")!=1:
                continue
            for bucket in old["sources"].values():
                for day,n in bucket["counters"].items():
                    self.sql.execute("INSERT INTO counters VALUES (?,?) ON CONFLICT(date) DO UPDATE SET last=max(last,excluded.last)",(day,n))
                for key in bucket["seen"]:
                    if self.hits("legacy",key):
                        continue
                    fields=bucket["records"].get(key,{}).get("fields",{})
                    try:
                        _,url,fp,_=evidence("",[("application_url",fields.get("url"))],fields,["title","company","location"])
                    except ValueError:
                        url=fp=None
                    known=self.hits("url",url)
                    uid=known[0][0] if len(known)==1 else self.sql.execute("INSERT INTO identities DEFAULT VALUES").lastrowid
                    self.alias("legacy",key,uid)
                    self.alias("url",url,uid)
                    self.alias("fp",fp,uid)

    def alias(self,kind,key,uid):
        if key:
            self.sql.execute("INSERT OR IGNORE INTO aliases VALUES (?,?,?)",(kind,key,uid))

    def hits(self,kind,key):
        if not key:
            return []
        return self.sql.execute("SELECT i.uid,i.strong FROM aliases a JOIN identities i ON i.uid=a.uid WHERE kind=? AND hash=? LIMIT 2",(kind,key)).fetchall()

    def resolve(self,keys):
        strong,url,fp,legacy=keys
        if strong:
            hit=self.sql.execute("SELECT uid FROM identities WHERE strong=?",(strong,)).fetchone()
            if hit:
                return hit[0],False
        matches=self.hits("url",url) or self.hits("legacy",legacy)
        if strong:
            # A shared board URL cannot join two distinct reliable IDs.
            unclaimed=[uid for uid,other in matches if other is None]
            if len(matches)==1 and unclaimed:
                uid=unclaimed[0]
                self.sql.execute("UPDATE identities SET strong=? WHERE uid=?",(strong,uid))
                return uid,False
        elif matches:
            return (matches[0][0] if len(matches)==1 else None),False
        if not matches and fp:
            weak=self.hits("fp",fp)
            if not strong and not url and weak:
                return (weak[0][0] if len(weak)==1 else None),False
            # A prior fingerprint-only row cannot safely be promoted by similarity alone.
            for uid,other in weak:
                if not other and not self.sql.execute("SELECT 1 FROM aliases WHERE uid=? AND kind='url'",(uid,)).fetchone():
                    return None,False
        return self.sql.execute("INSERT INTO identities(strong) VALUES (?)",(strong,)).lastrowid,True

    def accept(self,name,keys,fields,first,now,update,seen):
        started=time.perf_counter()
        uid,new=self.resolve(keys)
        self.lookup_seconds+=time.perf_counter()-started
        if uid is None:
            self.conflicts+=1
            return "conflicts"
        _,url,fp,_=keys
        self.alias("url",url,uid)
        self.alias("fp",fp,uid)
        if uid in seen:
            return "duplicates"
        payload=json.dumps(fields,ensure_ascii=False,separators=(",",":"))
        if new:
            day=datetime.fromtimestamp(first,IST).date().isoformat()
            serial,=self.sql.execute("INSERT INTO counters VALUES (?,1) ON CONFLICT(date) DO UPDATE SET last=last+1 RETURNING last",(day,)).fetchone()
            if now<first+TTL:
                self.sql.execute("INSERT INTO active(uid,dataset,first_scraped_at,expires_at,date,serial_number,fields) VALUES(?,?,?,?,?,?,?)",
                                 (uid,name,first,first+TTL,day,serial,payload))
        elif update:
            changed=self.sql.execute("UPDATE active SET fields=? WHERE uid=? AND dataset=? AND expires_at>? AND fields<>?",
                             (payload,uid,name,now,payload))

        seen.add(uid)
        if new:
            return "accepted"
        return "updated" if update and changed.rowcount else "duplicates"

    def expire(self,now):
        start=time.perf_counter()
        removed=self.sql.execute("DELETE FROM active WHERE expires_at<=?",(now,)).rowcount
        emit(expired=removed,retention=time.perf_counter()-start)

    def rows(self,name):
        for first,expires,day,serial,fields,legacy in self.sql.execute(
                "SELECT first_scraped_at,expires_at,date,serial_number,fields,legacy_slot FROM active WHERE dataset=? ORDER BY date,serial_number",(name,)):
            yield dict(first_seen=first,expires=expires,day=day,serial=serial,fields=json.loads(fields),
                       first_scraped_at=first,expires_at=expires,date=day,serial_number=serial,legacy_slot=bool(legacy))

    def finish_batch(self,name,scope,seen,replace,complete):
        prev=self.sql.execute("SELECT scope FROM scopes WHERE dataset=?",(name,)).fetchone()
        if complete:
            if replace or (prev and prev[0]!=scope):
                obsolete=[(uid,) for uid, in self.sql.execute("SELECT uid FROM active WHERE dataset=?",(name,)) if uid not in seen]
                self.sql.executemany("DELETE FROM active WHERE uid=?",obsolete)
            self.sql.execute("INSERT INTO scopes VALUES (?,?) ON CONFLICT(dataset) DO UPDATE SET scope=excluded.scope WHERE scope<>excluded.scope",(name,scope))

    def save(self):
        pages=self.sql.execute("PRAGMA page_count").fetchone()[0]
        if pages*self.sql.execute("PRAGMA page_size").fetchone()[0]>16*1024**2:
            raise ResourceLimitError("Ledger exceeds 16 MiB repository budget")
        self.sql.commit()
        write_json(STATE,{"version":2,"database":"ledger.sqlite3"})
