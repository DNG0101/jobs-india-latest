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
from .identity import evidence, listing_key
from .state import STATE, TTL, write_json
from .retention import expiry, stored_days, deadline_sql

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


def public_counts(db, cfg, cutoff=0):
    """Audit the unique public projection without merging distinct source identities."""
    counts={}
    seen=set()
    direct=cfg["source"]["adapter"]=="direct_jobs"
    for dataset,day,payload in db.execute(
            "SELECT dataset,date,fields FROM published_rows WHERE expires_at>? ORDER BY date,serial_number",
            (cutoff,)):
        if direct and dataset=="live":
            key=listing_key(json.loads(payload),cfg["extraction"]["fields"])
            if key in seen:
                continue
            seen.add(key)
        counts[day]=counts.get(day,0)+1
    return counts


def packed(key):
    """Use the same digest bytes for every indexed lookup and every insert."""
    if isinstance(key,str) and len(key)==64:
        return bytes.fromhex(key)
    return key


def registry_digest(db, binary):
    """One-time migration check over ordered ownership, keys and aliases."""
    import hashlib
    result=hashlib.sha256()
    for table,cols in (("identities",("strong",)),("aliases",("kind","hash")),("source_ids",("kind","hash"))):
        names=[f"CASE WHEN {c} IS NULL THEN NULL ELSE lower(hex({c})) END" if binary and not (table=="aliases" and c=="kind") else c for c in cols]
        result.update(table.encode())
        query="SELECT uid,"+",".join(names)+f" FROM {table} ORDER BY uid,"+",".join(cols)
        for row in db.execute(query):
            result.update(json.dumps(row).encode()+b"\n")
    return result.digest()


def compact_registry(db):
    """Atomically convert validated v2 SHA-256 hex strings, preserving every key."""
    from .checkpoint import verify
    db.execute("BEGIN IMMEDIATE")
    try:
        verify(db)
        before=registry_digest(db,False)
        db.create_function("pack_sha",1,packed,deterministic=True)
        for table,columns in (("identities",("strong",)),("aliases",("hash",)),("source_ids",("kind","hash"))):
            updates=",".join(f"{col}=pack_sha({col})" for col in columns)
            db.execute(f"UPDATE {table} SET {updates}")
        db.execute("PRAGMA user_version=3")
        verify(db)
        if registry_digest(db,True)!=before:
            raise StateCorruptionError.issue("Identity migration changed a registry key or owner")
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.create_function("pack_sha",1,None)


class Ledger:
    def __init__(self,path=DB):
        DB.parent.mkdir(exist_ok=True)
        self.sql=sqlite3.connect(path)
        self.sql.execute("PRAGMA foreign_keys=ON")
        self.sql.execute("PRAGMA secure_delete=ON")
        self.legacy_import=False
        self.conflicts=0
        self.lookup_seconds=0.0
        try:
            version=self.sql.execute("PRAGMA user_version").fetchone()[0]
            if version==0:
                old=json.loads(STATE.read_text()) if path==DB and STATE.exists() else {"version":1,"sources":{}}
                if old["version"]!=1:
                    raise StateCorruptionError("Global ledger missing; restore the checkpoint")
                self.sql.executescript("BEGIN IMMEDIATE;"+SCHEMA)
                self.legacy_import=True
                self.migrate(old)
                if path==DB and Path(".git").exists():
                    self.import_historical_hashes()
                self.sql.execute("PRAGMA user_version=1")
                self.sql.commit()
                self.legacy_import=False
                version=1
            elif version not in (1,2,3):
                raise StateCorruptionError("Unsupported ledger version")
            if version==1:
                self.upgrade_visibility()
            if version<3:
                compact_registry(self.sql)
            self.calendar_days=stored_days(self.sql)
            if self.sql.execute("PRAGMA quick_check").fetchone()!=("ok",):
                raise StateCorruptionError("Invalid SQLite checkpoint")
        except BaseException:
            self.sql.rollback()
            self.sql.close()
            raise

    def upgrade_visibility(self):
        # Bootstrap guard values only from the verified v1 checkpoint.
        self.sql.executescript("""
            BEGIN IMMEDIATE;
            ALTER TABLE active ADD COLUMN visible INTEGER NOT NULL DEFAULT 1 CHECK(visible IN (0,1));
            CREATE VIEW published_rows AS SELECT * FROM active WHERE visible=1;
            CREATE TABLE serial_guard(date TEXT PRIMARY KEY, last INTEGER NOT NULL) WITHOUT ROWID;
            INSERT INTO serial_guard SELECT date,last FROM counters;
            CREATE TABLE source_ids(
                hash TEXT PRIMARY KEY, kind TEXT NOT NULL,
                uid INTEGER NOT NULL REFERENCES identities,
                UNIQUE(uid,kind)
            ) WITHOUT ROWID;
            PRAGMA user_version=2;
            COMMIT;
        """)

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
            self.sql.execute("INSERT OR IGNORE INTO aliases VALUES (?,?,?)",(kind,key if self.legacy_import else packed(key),uid))

    def hits(self,kind,key):
        if not key:
            return []
        return self.sql.execute("SELECT i.uid,i.strong FROM aliases a JOIN identities i ON i.uid=a.uid WHERE kind=? AND hash=? LIMIT 2",(kind,key if self.legacy_import else packed(key))).fetchall()

    def resolve(self,keys):
        identifiers,url,fp,legacy=keys
        # Older projections use a single hash. New projections include each
        # identifier type so a weaker match cannot replace a different primary ID.
        typed={packed(k):packed(v) for k,v in identifiers.items()} if isinstance(identifiers,dict) else {}
        if not typed:
            return self.resolve_primary(packed(identifiers),url,fp,legacy)
        # The unique typed index proves the common single-ID replay in one lookup.
        if len(typed)==1:
            kind,value=next(iter(typed.items()))
            match=self.sql.execute("SELECT uid FROM source_ids WHERE hash=? AND kind=?",(value,kind)).fetchone()
            if match:
                return match[0],False
        owners=set()
        for value in typed.values():
            owners.update(row[0] for row in self.sql.execute(
                "SELECT uid FROM identities WHERE strong=? UNION ALL SELECT uid FROM source_ids WHERE hash=?",
                (value,value)))
        if len(owners)>1:
            return None,False
        if owners:
            uid=owners.pop()
            known=dict(self.sql.execute("SELECT kind,hash FROM source_ids WHERE uid=?",(uid,)))
            if any(kind in known and known[kind]!=value for kind,value in typed.items()):
                return None,False
            new=False
        else:
            uid,new=self.resolve_primary(next(iter(typed.values())),url,fp,legacy,checked=True)
        if uid is not None:
            self.sql.executemany("INSERT INTO source_ids VALUES (?,?,?) ON CONFLICT(hash) DO NOTHING",
                                 ((value,kind,uid) for kind,value in typed.items()))
        return uid,new

    def resolve_primary(self,strong,url,fp,legacy,checked=False):
        if strong and not checked:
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

    def index_listings(self,columns):
        """Backfill public fingerprints for direct listings imported before date isolation."""
        for uid,payload in self.sql.execute(
                "SELECT uid,fields FROM active a WHERE dataset='live' AND NOT EXISTS (SELECT 1 FROM aliases x WHERE x.uid=a.uid AND x.kind='listing') ORDER BY date,serial_number"):
            fields=json.loads(payload)
            if fields.get("url"):
                key=listing_key(fields,columns)
                if not self.hits("listing",key):
                    self.alias("listing",key,uid)

    def accept(self,name,keys,fields,first,now,update,seen,allow_return=False,columns=None):
        started=time.perf_counter()
        uid,new=self.resolve(keys)
        self.lookup_seconds+=time.perf_counter()-started
        if uid is None:
            self.conflicts+=1
            return "conflicts"
        # A byte-identical visible replay can skip redundant updates only
        # when every required alias already belongs to the same active row.
        payload=None
        key=listing_key(fields,columns) if columns and fields.get("url") else None
        if not new and key and keys[1] and keys[2]:
            payload=json.dumps(fields,ensure_ascii=False,separators=(",",":"))
            if self.sql.execute("""SELECT 1 FROM active a
                    WHERE uid=? AND dataset=? AND visible=1 AND expires_at>? AND fields=?
                    AND EXISTS(SELECT 1 FROM aliases WHERE uid=a.uid AND kind='url' AND hash=?)
                    AND EXISTS(SELECT 1 FROM aliases WHERE uid=a.uid AND kind='fp' AND hash=?)
                    AND EXISTS(SELECT 1 FROM aliases WHERE uid=a.uid AND kind='listing' AND hash=?)""",
                    (uid,name,now,payload,packed(keys[1]),packed(keys[2]),packed(key))).fetchone():
                seen.add(uid)
                return "duplicates"
        # Search indexes can assign a second ID to exactly the same public job.
        # Suppress that copy before allocating a serial, without merging source IDs.
        matches=self.hits("listing",key)
        if matches and matches[0][0]!=uid and (new or not self.sql.execute(
                "SELECT 1 FROM active WHERE uid=?",(uid,)).fetchone()):
            original=matches[0][0]
            active=self.sql.execute("SELECT fields FROM active WHERE uid=? AND dataset='live' AND expires_at>?",
                                    (original,now)).fetchone()
            if not active or listing_key(json.loads(active[0]),columns)==key:
                if active:
                    self.sql.execute("UPDATE active SET visible=1 WHERE uid=? AND visible=0",(original,))
                    seen.add(original)
                return "duplicates"
        _,url,fp,_=keys
        self.alias("url",url,uid)
        self.alias("fp",fp,uid)
        if uid in seen:
            seen.add(uid)  # RecordSeen also tracks the current hit for URL attribution.
            return "duplicates"
        if payload is None:
            payload=json.dumps(fields,ensure_ascii=False,separators=(",",":"))
        # Cleanup removes expired payloads before the request. A hidden row
        # still owns its original lifetime. Never renew it or replay saved files.
        returning=(not new and allow_return and name=="live" and
                   not self.sql.execute("SELECT 1 FROM active WHERE uid=?",(uid,)).fetchone())
        if new or returning:
            day=datetime.fromtimestamp(first,IST).date().isoformat()
            last,guard=self.sql.execute("SELECT (SELECT last FROM counters WHERE date=?1),(SELECT last FROM serial_guard WHERE date=?1)",(day,)).fetchone()
            if last!=guard:
                raise StateCorruptionError.issue("Daily counter disagrees with its saved high-water mark")
            serial,=self.sql.execute("INSERT INTO counters VALUES (?,1) ON CONFLICT(date) DO UPDATE SET last=last+1 RETURNING last",(day,)).fetchone()
            self.sql.execute("INSERT INTO serial_guard VALUES (?,?) ON CONFLICT(date) DO UPDATE SET last=excluded.last",
                             (day,serial))
            deadline=expiry(first,self.calendar_days)
            if now<deadline:
                self.sql.execute("INSERT INTO active(uid,dataset,first_scraped_at,expires_at,date,serial_number,fields) VALUES(?,?,?,?,?,?,?)",
                                 (uid,name,first,deadline,day,serial,payload))
        else:
            # A hidden row may switch between an imported and live feed. Never
            # transfer an active row or expose another dataset's field mapping.
            self.sql.execute("""UPDATE active SET visible=1, dataset=?,
                              fields=CASE WHEN dataset<>? THEN ? ELSE fields END
                              WHERE uid=? AND visible=0 AND expires_at>?""",
                             (name,name,payload,uid,now))
        if not new and not returning and update:
            changed=self.sql.execute("UPDATE active SET fields=? WHERE uid=? AND dataset=? AND expires_at>? AND fields<>?",
                             (payload,uid,name,now,payload))

        if key and not matches and (new or update):
            self.alias("listing",key,uid)
        seen.add(uid)
        if returning:
            return "returned"
        if new:
            return "accepted"
        return "updated" if update and changed.rowcount else "duplicates"

    def maintain(self,now,cfg):
        """Never revive expired rows when a longer window is selected."""
        days=cfg["scraping"].get("last_job_days")
        self.expire(now)
        if days==self.calendar_days:
            return
        formula=deadline_sql(days)
        # The initial DELETE starts the transaction. Policy and deadlines commit together.
        if days is None:
            self.sql.execute("DROP TABLE calendar_retention")
        else:
            self.sql.execute("CREATE TABLE IF NOT EXISTS calendar_retention(days INTEGER NOT NULL CHECK(days BETWEEN 1 AND 30))")
            self.sql.execute("DELETE FROM calendar_retention")
            self.sql.execute("INSERT INTO calendar_retention VALUES(?)",(days,))
        self.sql.execute("UPDATE active SET expires_at="+formula)
        self.calendar_days=days
        self.expire(now)

    def expire(self,now):
        start=time.perf_counter()
        removed=self.sql.execute("DELETE FROM active WHERE expires_at<=?",(now,)).rowcount
        emit(expired=removed,retention=time.perf_counter()-start)

    def rows(self,name):
        fixed=name=="live" and self.sql.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fixed_discovery'").fetchone()
        marker="uid IN (SELECT uid FROM fixed_discovery)" if fixed else "0"
        tracked=name=="live" and self.sql.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_origins'").fetchone()
        origins=("(SELECT group_concat(hex(origin)) FROM job_origins WHERE uid=published_rows.uid)"
                 if tracked else "NULL")
        for first,expires,day,serial,fields,legacy,selected,links in self.sql.execute(
                "SELECT first_scraped_at,expires_at,date,serial_number,fields,legacy_slot,"+marker+","+origins+
                " FROM published_rows WHERE dataset=? ORDER BY date,serial_number",(name,)):
            record=dict(first_seen=first,expires=expires,day=day,serial=serial,fields=json.loads(fields),
                        first_scraped_at=first,expires_at=expires,date=day,serial_number=serial,legacy_slot=bool(legacy))
            if selected:
                record["fixed_discovery"]=True
            if links:
                record["origins"]=sorted(links.lower().split(","))
            yield record

    def select_scope(self,name,scope):
        previous=self.sql.execute("SELECT scope FROM scopes WHERE dataset=?",(name,)).fetchone()
        if previous and previous[0]!=scope:
            self.sql.execute("UPDATE active SET visible=0 WHERE dataset=? AND visible=1",(name,))
        if previous!=(scope,):
            self.sql.execute("INSERT INTO scopes VALUES (?,?) ON CONFLICT(dataset) DO UPDATE SET scope=excluded.scope",
                             (name,scope))

    def finish_batch(self,name,scope,seen,replace,complete):
        if complete and replace:
            obsolete=[(uid,) for uid, in self.sql.execute(
                "SELECT uid FROM published_rows WHERE dataset=?",(name,)) if uid not in seen]
            self.sql.executemany("UPDATE active SET visible=0 WHERE uid=?",obsolete)

    def save(self):
        pages=self.sql.execute("PRAGMA page_count").fetchone()[0]
        if pages*self.sql.execute("PRAGMA page_size").fetchone()[0]>16*1024**2:
            raise ResourceLimitError("Ledger exceeds 16 MiB repository budget")
        self.sql.commit()
        write_json(STATE,{"version":2,"database":"ledger.sqlite3"})
