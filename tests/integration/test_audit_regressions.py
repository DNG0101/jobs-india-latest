"""Exercise scope switches, durable identifiers, migration and publication retries."""
import json
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import chdir, closing
from pathlib import Path
from unittest.mock import patch

from src import batches, checkpoint, scheduler
from src.config import load_config, validate
from src.errors import StateCorruptionError
from src.identity import evidence
from src.ledger import DB, Ledger, SCHEMA
from src.main import main
from src.publisher import publish
from src.state import TTL, write_json

ROOT=Path(__file__).resolve().parents[2]


class AuditRegressions(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config(ROOT/"tests/fixtures/remotive-config.json")
        self.cfg["source"].update(adapter="generic",api_url="https://example.org/jobs")
        self.cfg["scraping"]["enabled"]=True
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.dict(os.environ,{},clear=True))
        self.now=int(time.time())
        self.run_number=0

    def observe(self, response):
        self.run_number+=1
        run=str(self.run_number)
        os.environ["GITHUB_RUN_ID"]=run
        write_json("config.json",validate(self.cfg))
        state=scheduler.load()
        self.assertTrue(scheduler.decide(self.cfg,state,"immediate",self.now,run))
        write_json(scheduler.PATH,state)
        def deliver(source,limits,decode):
            with tempfile.TemporaryFile() as body:
                body.write(json.dumps(response).encode())
                return decode(body)
        with patch("src.main.fetch_configured",side_effect=deliver) as fetch, patch("time.time",return_value=self.now):
            self.assertFalse(main(True))
            fetch.assert_called_once()
        state=scheduler.load()
        state["pending_publication"]=False
        write_json(scheduler.PATH,state)
        self.now+=60
        return json.loads(Path("build/records.json").read_text())["live"]["records"]

    def jobs(self, names):
        return self.observe({"jobs":[dict(id=n,title=n,company_name="Acme") for n in names]})

    def test_same_source_empty_preserves_but_new_source_empty_hides(self):
        original=self.jobs("A")
        self.assertEqual(self.jobs(""),original)
        self.cfg["source"]["api_url"]="https://example.org/other"
        self.assertEqual(self.jobs(""),[])
        publish(ROOT/"frontend")
        self.assertEqual(json.loads(Path("dist/data/dates.json").read_bytes())["dates"],[])
        self.cfg["source"]["api_url"]="https://example.org/jobs"
        self.assertEqual(self.jobs("A"),original)

    def test_replacement_restores_until_exact_expiry(self):
        self.cfg["extraction"]["previous_clear"]=True
        self.cfg["deduplication"]["update_existing_records"]=False
        first=self.jobs("A")
        self.assertEqual(self.jobs("B")[0]["serial_number"],2)
        self.assertEqual(self.jobs("A"),first)
        self.jobs("B")
        self.now=first[0]["expires_at"]
        self.assertEqual(self.jobs("A"),[])
        self.assertEqual(scheduler.load()["ingestion_progress"]["live"]["accepted"],0)

    def test_append_keeps_existing_serial_and_expiry(self):
        self.cfg["extraction"]["previous_clear"]=False
        first=self.jobs("A")
        rows=self.jobs("BA")
        self.assertEqual(rows[0],first[0])
        self.assertEqual([r["serial_number"] for r in rows],[1,2])

    def test_secondary_id_replay_after_restart_and_expiry(self):
        self.cfg["extraction"]["identity_fields"]={"job_id":"id","second":"external"}
        self.cfg["deduplication"]["identifier_priority"]=["job_id","second","fingerprint"]
        row=dict(id="A",external="B",title="Engineer",company_name="Acme")
        first=self.observe({"jobs":[row]})
        del row["id"]
        self.assertEqual(self.observe({"jobs":[row]}),first)
        self.now=first[0]["expires_at"]
        self.assertFalse(self.observe({"jobs":[row]}))
        self.assertEqual(scheduler.load()["ingestion_progress"]["live"]["duplicates"],1)

    def test_conflicting_secondary_id_does_not_merge_or_consume_serial(self):
        ledger=Ledger()
        with closing(ledger.sql):
            def accept(primary,secondary):
                keys=evidence("test",[("id",primary),("external",secondary)],{},[])
                return ledger.accept("live",keys,{"title":primary},self.now,self.now,True,set())
            self.assertEqual(accept("A","one"),"accepted")
            self.assertEqual(accept("B","two"),"accepted")
            self.assertEqual(accept("A","two"),"conflicts")
            self.assertEqual(accept("C","one"),"conflicts")
            self.assertEqual([r["fields"]["title"] for r in ledger.rows("live")],["A","B"])
            checkpoint.verify(ledger.sql)

    def test_historical_counter_drift_after_cleanup_fails_closed(self):
        self.jobs("A")
        ledger=Ledger()
        with closing(ledger.sql) as db:
            ledger.expire(self.now+TTL)
            db.execute("DELETE FROM counters")
            with self.assertRaisesRegex(StateCorruptionError,"counter"):
                checkpoint.verify(db)

    def test_v1_restart_keeps_existing_ids_and_high_water_mark(self):
        DB.parent.mkdir()
        with closing(sqlite3.connect(DB)) as db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO counters VALUES ('2026-01-01',27)")
            db.execute("INSERT INTO identities(strong) VALUES (?)",("a"*64,))
            db.execute("PRAGMA user_version=1")
            db.commit()
            checkpoint.verify(db)
        for _ in range(2):
            with closing(Ledger().sql) as db:
                self.assertEqual(db.execute("SELECT * FROM serial_guard").fetchall(),[("2026-01-01",27)])
                self.assertEqual(db.execute("SELECT lower(hex(strong)) FROM identities").fetchone(),("a"*64,))
                checkpoint.verify(db)

    def test_one_delayed_probe_then_collection_can_continue(self):
        state=scheduler.load()
        state.update(pending_publication=True,pending_digest=scheduler.site_digest(),
                     publication_after=self.now,publication_failures=self.cfg["recovery"]["publication_max_retries"]+1)
        due=scheduler.probe_at(self.cfg,state)
        self.assertFalse(scheduler.publication(self.cfg,state,"normal",due-1))
        self.assertFalse(scheduler.decide(self.cfg,state,"normal",due,"probe"))
        self.assertTrue(scheduler.publication(self.cfg,state,"recovery",due))
        state["publication_failures"]+=1
        self.assertFalse(scheduler.publication(self.cfg,state,"normal",due+86400))
        self.assertTrue(scheduler.decide(self.cfg,state,"normal",due+86400,"next"))
        self.assertTrue(state["pending_publication"])

    def test_duplicate_only_progress_is_checkpointed(self):
        ledger=Ledger()
        with closing(ledger.sql):
            record=(["b"*64,None,None,None],{"title":"One"})
            offsets=[]
            progress={}
            def save():
                ledger.save()
                offsets.append(progress["processed"])
            batches.apply(ledger,"live","source",[record]*201,self.now,self.cfg,False,True,save,progress)
            self.assertEqual(offsets,[100,200])
            self.assertEqual(progress["duplicates"],200)

    def test_authorized_search_mapping_and_reverse_order(self):
        self.cfg["source"].update(adapter="direct_jobs",method="POST",request_body={"location":"India"})
        self.cfg["extraction"].update(records_path="result.results.*.hits",record_structure="array",
            fields={"title":"title","company":"company_name","location":"locations",
                    "discovered_on":"discovered_on","url":"url"})
        def hit(i,blurred=True,domain="jobs.example.org"):
            return dict(id=i,is_blurred=blurred,discovered_on="2026-12-11 10:00:00",
                        _formatted=dict(title=str(i),company_name="Example",skills="SQL",locations="India",
                                        seniority="Junior",job_type="full-time",url=f"https://{domain}/job/{i}"))
        rows=self.observe({"result":{"results":[{"hits":[hit(1),hit(2,False)]},
                                                  {"hits":[hit(3,True,"remotive.com"),hit(4)]}]}})
        self.assertEqual([r["fields"]["title"] for r in rows],["4","1"])
        self.assertEqual(rows[0]["fields"]["url"],"https://jobs.example.org/job/4")
        publish(ROOT/"frontend")
        self.assertTrue(json.loads(Path("dist/data/public_config.json").read_text())["live_discovery_filter"])

    def test_return_after_exact_expiry_is_once_with_fresh_serial_and_deadline(self):
        self.cfg["deduplication"]["allow_expired_jobs_to_reappear"]=True
        start=1797033600
        self.now=start
        original=self.jobs("A")[0]
        self.now=start+TTL-60
        self.assertEqual(self.jobs("BA")[0],original)
        rows=self.jobs("AAA")
        self.assertEqual([(r["fields"]["title"],r["serial"]) for r in rows],[("B",1),("A",2)])
        self.assertEqual(rows[-1]["first_scraped_at"],start+TTL)
        self.assertEqual(rows[-1]["expires_at"],start+2*TTL)
        progress=scheduler.load()["ingestion_progress"]["live"]
        self.assertEqual((progress["accepted"],progress["returned"],progress["duplicates"]),(0,1,2))
        self.assertEqual(self.jobs("A"),rows)
        with closing(Ledger().sql) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM identities").fetchone(),(2,))
            checkpoint.verify(db)

    def test_no_live_match_or_saved_replay_cannot_renew(self):
        self.cfg["deduplication"]["allow_expired_jobs_to_reappear"]=True
        self.jobs("A")
        self.now+=TTL
        self.assertEqual(self.jobs(""),[])
        ledger=Ledger()
        with closing(ledger.sql) as db:
            strong=db.execute("SELECT strong FROM identities").fetchone()[0]
            result=ledger.accept("saved",(strong,None,None,None),{"title":"A"},self.now,self.now,True,set(),True)
            self.assertEqual(result,"duplicates")
            self.assertEqual(list(ledger.rows("saved")),[])
        self.assertEqual(len(self.jobs("A")),1)

    def test_legacy_config_keeps_permanent_suppression_and_rejects_strings(self):
        self.cfg["deduplication"].pop("allow_expired_jobs_to_reappear",None)
        self.jobs("A")
        self.now+=TTL
        self.assertEqual(self.jobs("A"),[])
        self.cfg["deduplication"]["allow_expired_jobs_to_reappear"]="true"
        with self.assertRaises(ValueError):
            validate(self.cfg)

    def test_return_policy_never_renews_hidden_unexpired_job(self):
        self.cfg["deduplication"]["allow_expired_jobs_to_reappear"]=True
        self.cfg["extraction"]["previous_clear"]=True
        original=self.jobs("A")
        self.jobs("B")
        self.assertEqual(self.jobs("A"),original)

    def test_discovered_from_only_applies_to_new_direct_listings(self):
        self.cfg["source"].update(adapter="direct_jobs",method="POST",request_body={"location":"India"})
        self.cfg["extraction"].update(records_path="result.results.*.hits",record_structure="array",
            previous_clear=False,fields={"title":"title","company":"company_name","location":"locations",
                                        "discovered_on":"discovered_on","url":"url"})
        def hit(i,stamp):
            return dict(id=i,is_blurred=True,discovered_on=stamp,
                        _formatted=dict(title=str(i),company_name="Example",skills="SQL",locations="India",
                                        seniority="Junior",job_type="full-time",url=f"https://example.org/jobs/{i}"))
        def scrape(*hits):
            return self.observe({"result":{"results":[{"hits":hits}]}})
        older=hit(1,"2024-02-28 23:59:59")
        edge=hit(2,"2024-02-29 00:00:00")
        later=hit(3,"2024-03-01 12:30:00")
        self.cfg["scraping"]["discovered_from"]="2024-02-29"
        rows=scrape(older,edge,later,hit(4,"9999-12-30 12:00:00"))
        self.assertEqual([(r["serial"],r["fields"]["title"]) for r in rows],[(1,"3"),(2,"2")])
        self.assertTrue(all(r["fixed_discovery"] for r in rows))
        self.cfg["scraping"]["discovered_from"]=None
        combined=scrape(older,edge,later)
        self.assertEqual(combined[:2],rows)
        self.assertNotIn("fixed_discovery",combined[2])
        publish(ROOT/"frontend",now=self.now)
        data=json.loads(Path("dist/records.json").read_text())["live"]["records"]
        self.assertEqual([r.get("fixed_discovery",False) for r in data],[True,True,False])
        ledger=Ledger()
        with closing(ledger.sql) as db:
            ledger.expire(self.now+TTL)
            self.assertEqual(db.execute("SELECT count(*) FROM fixed_discovery").fetchone(),(0,))
            checkpoint.verify(db)
