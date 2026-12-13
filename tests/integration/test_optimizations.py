from pathlib import Path
from contextlib import chdir, closing
import hashlib
import tempfile
import unittest
from unittest.mock import patch
from src import checkpoint, scheduler, batches
from src.config import load_config
from src.identity import evidence
from src.ledger import Ledger
from src.publisher import publish


def sample(i):
    fields=dict(title="Engineer "+str(i),company="Example",location="India",url="https://example.org/"+str(i),
                discovered_on="2026-12-12 00:00:00",skills="Python, SQL",job_type="full-time",seniority="Junior")
    return evidence("test",[("job_id",i),("application_url",fields["url"])],fields,["title","company","location"]),fields


def snapshot_digest():
    # Frozen fixture independent of the operator's current configuration.
    cfg=load_config("tests/fixtures/remotive-config.json")
    cfg["source"]["adapter"]="direct_jobs"
    cfg["extraction"]["fields"]={key:key for key in sample(1)[1]}
    cfg["extraction"]["previous_clear"]=False
    frontend=Path("frontend").resolve()
    now=1797095100
    with tempfile.TemporaryDirectory() as t,chdir(t):
        ledger=Ledger()
        with closing(ledger.sql):
            for offset,jobs in [(0,[4,3,2,1]),(86400,[5,3,5,4,6])]:
                with patch("time.time",return_value=now+offset):
                    batches.apply(ledger,"live","scope",[sample(i) for i in jobs],now+offset,cfg,False,True,ledger.save)
                ledger.save()
                checkpoint.verify(ledger.sql)
            src=dict(default_dataset="live",partial=False,last_success=now+86400,
                     saved={"records":[]},live={"records":list(ledger.rows("live"))})
            publish(frontend,source=src,config=cfg,runtime={"consecutive_failures":0},now=now+86400)
            digest=hashlib.sha256()
            for p in sorted(Path("dist").rglob("*.json")):
                digest.update(p.as_posix().encode()+b"\0"+p.read_bytes())
            return digest.hexdigest()


class Optimizations(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config("tests/fixtures/remotive-config.json")
        self.cfg["source"]["adapter"]="direct_jobs"
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.dict("os.environ",{"GITHUB_EVENT_NAME":"schedule"}))
        self.enterContext(patch("src.scheduler.subprocess.check_output",return_value=b"checkout"))
        self.state=scheduler.load()
        self.state.update(pending_digest="a"*64,published_digest="a"*64)
        self.now=1797095100
        self.ledger=Ledger()
        self.enterContext(closing(self.ledger.sql))
        self.ledger.accept("live",*sample(1),self.now,self.now,True,set())
        self.ledger.save()
        self.state["staged_inputs"]=scheduler.input_digest(self.state)

    def idle(self):
        return scheduler.idle_heartbeat(self.cfg,self.state,"normal",self.now)

    def test_idle_only_with_exact_acknowledged_checkout(self):
        self.assertTrue(self.idle())
        with patch("src.scheduler.subprocess.check_output",return_value=b"update"):
            self.assertFalse(self.idle())
        for flag in ("pending_publication","outstanding_request","partial"):
            with patch.dict(self.state,{flag:True}):
                self.assertFalse(self.idle())
        with patch.dict("os.environ",{"GITHUB_EVENT_NAME":"workflow_dispatch"}):
            self.assertFalse(self.idle())
        for mode in ("publication","immediate","recovery","cleanup"):
            self.assertFalse(scheduler.idle_heartbeat(self.cfg,self.state,mode,self.now))

    def test_upcoming_expiry_and_cleanup_both_require_rebuild(self):
        self.now+=172800-1200
        self.assertFalse(self.idle())
        self.ledger.expire(self.now+1200)
        self.ledger.save()
        self.assertFalse(self.idle())

    def test_migration_rollback_and_hash_equivalence(self):
        from src.ledger import compact_registry
        db=self.ledger.sql
        for table,cols in (("identities",["strong"]),("aliases",["hash"]),("source_ids",["kind","hash"])):
            db.execute("UPDATE "+table+" SET "+",".join(c+"=lower(hex("+c+"))" for c in cols))
        db.execute("PRAGMA user_version=2")
        db.commit()
        checkpoint.verify(db)
        saved=list(self.ledger.rows("live"))
        with patch("src.ledger.packed",side_effect=ValueError):
            import sqlite3
            with self.assertRaises(sqlite3.OperationalError):
                compact_registry(db)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone(),(2,))
        checkpoint.verify(db)
        compact_registry(db)
        self.assertEqual(db.execute("SELECT typeof(strong),length(strong) FROM identities").fetchone(),("blob",32))
        self.assertEqual(self.ledger.accept("live",*sample(1),self.now+1,self.now+1,True,set()),"duplicates")
        self.assertEqual(saved,list(self.ledger.rows("live")))
        checkpoint.verify(db)

class OutputParity(unittest.TestCase):
    def test_preoptimization_json_bytes(self):
        # Computed independently with 98e03e6 on this two-day replay.
        self.assertEqual(snapshot_digest(),"805433c4e61f4c6b1be79a81833cb3cd8ea1368f448097fdccfaf01b63defe05")

    def test_diagnostics_identify_fields_without_record_values(self):
        from src.saved_jobs import direct_job
        from src.errors import RecordValidationError
        fields=dict(title="Private sample",company_name="Example",skills=[],seniority="senior",
                    job_type="contract",locations="India",url="https://example.org/job")
        base=dict(is_blurred=True,_formatted=fields,discovered_on="2026-12-01 12:30:00")
        missing=fields.copy()
        del missing["skills"]
        for changes,field in [({"is_blurred":1},"is_blurred"),({"_formatted":None},"_formatted"),
                              ({"_formatted":missing},"skills"),({"_formatted":dict(fields,title="")},"title"),
                              ({"id":[]},"ID"),({"discovered_on":"Private sample"},"discovered_on"),
                              ({"_formatted":dict(fields,url="Private sample")},"url")]:
            with self.subTest(field=field),self.assertRaises(RecordValidationError) as failure:
                direct_job(dict(base,**changes))
            self.assertIn(field,failure.exception.safe_detail)
            self.assertNotIn("Private sample",str(failure.exception))
