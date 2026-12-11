from contextlib import chdir
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest

from src.identity import canonical_url, evidence
from src.ledger import IST,Ledger
from src.state import TTL


class GlobalLifecycle(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory=chdir(temp.name)
        directory.__enter__()
        self.addCleanup(directory.__exit__,None,None,None)
        self.db=Ledger()
        self.addCleanup(lambda:self.db.sql.close())
        self.t=int(datetime(2026,12,2,6,tzinfo=IST).timestamp())
        self.fields={"title":"Engineer","company":"Example","location":"India"}

    def put(self,id=None,url=None,at=None,name="live",scope="origin",fields=None,seen=None):
        data=fields or self.fields
        keys=evidence(scope,[("job_id",id),("application_url",url)],data,["title","company","location"])
        stamp=self.t if at is None else at
        self.db.accept(name,keys,data,stamp,stamp,True,seen if seen is not None else set())

    def restart(self):
        self.db.sql.close()
        self.db=Ledger()

    def test_distinct_ids_and_ambiguous_url(self):
        for id in ("A","B","A"):self.put(id,"https://ats.example/jobs")
        self.put(None,"https://ats.example/jobs")
        self.put()
        self.assertEqual(self.db.conflicts,2)
        self.assertEqual([r["serial"] for r in self.db.rows("live")],[1,2])

    def test_id_promotion_namespacing_and_url_preservation(self):
        url="https://EXAMPLE.org:443/app?job=8&thread=a%2Fb&utm_source=news&ref=department#form"
        canonical="https://example.org/app?job=8&thread=a%2Fb&ref=department#form"
        self.assertEqual(canonical_url(url),canonical)
        self.put(None,url)
        self.put("7",canonical,at=self.t+3600)
        self.put("7","https://other.example/app?job=9",at=self.t+7200)
        self.put("7","https://second.example/jobs/7",scope="other source")
        self.assertEqual([(r["serial"],r["first_seen"]) for r in self.db.rows("live")],[(1,self.t),(2,self.t)])
        self.put(None,canonical.replace("job=8","job=9"))
        self.assertEqual(len(list(self.db.rows("live"))),3)
        with self.assertRaises(ValueError):
            evidence("origin",[],{"title":"Engineer"},["title","company"])

    def test_partial_restart_rollback_expiry_and_global_high_water(self):
        self.put("A","https://example.org/1")
        self.db.save()
        self.put("uncommitted","https://example.org/drop")
        self.restart()
        self.put("A","https://example.org/1",at=self.t+3600)
        self.put("B","https://example.org/2",at=self.t+10800,name="saved")
        self.assertEqual(next(self.db.rows("saved"))["serial"],2)
        self.db.expire(self.t+TTL-1)
        self.assertEqual(len(list(self.db.rows("live"))),1)
        self.db.expire(self.t+TTL)
        self.db.save()
        self.restart()
        self.put(None,"https://example.org/1?utm_medium=x",at=self.t+TTL,name="saved")
        self.assertEqual(list(self.db.rows("live")),[])
        b,=self.db.rows("saved")
        self.assertEqual((b["first_scraped_at"],b["expires_at"]),(self.t+10800,self.t+10800+TTL))
        self.db.expire(b["expires_at"])
        self.db.save()
        self.assertFalse(list(self.db.rows("saved")))
        self.assertEqual(self.db.sql.execute("SELECT last FROM counters").fetchone(),(2,))
        self.assertNotIn(b"Engineer",Path("data/ledger.sqlite3").read_bytes())

    def test_midnight_and_source_changes(self):
        before=int(datetime(2026,12,2,23,59,59,tzinfo=IST).timestamp())
        self.put("A","https://example.org/a",at=before)
        self.put("B","https://example.org/b",at=before,name="saved")
        self.put("A","https://example.org/a",at=before+1)
        self.put("C","https://example.org/c",at=before+1)
        self.assertEqual([(r["date"],r["serial"]) for r in self.db.rows("live")],[("2026-12-02",1),("2026-12-03",1)])
        self.db.finish_batch("live","old",set(),True,True)
        self.put("C","https://example.org/c",at=before+10)
        self.put("D","https://example.org/d",at=before+10)
        c,d=self.db.rows("live")
        self.assertEqual((c["serial"],c["first_seen"],c["expires"]),(1,before+1,before+1+TTL))
        self.assertEqual(d["serial"],2)

    def test_fingerprint_alone_remains_a_tombstone(self):
        self.put()
        self.db.expire(self.t+TTL)
        self.db.save()
        self.restart()
        self.put(at=self.t+TTL,fields={"title":" ENGINEER ","company":"example","location":"India"})
        self.assertFalse(list(self.db.rows("live")))
