import time
import unittest
from unittest.mock import patch

from src import batches, checkpoint, scheduler
from src.config import load_config, validate
from src.errors import ConfigurationValidationError, RecordValidationError, StateCorruptionError
from src.ledger import Ledger
from src.saved_jobs import matching_jobs
from src.validation import RecordFaults, scheduler_state


class PreventiveChecks(unittest.TestCase):
    def test_invalid_configuration_reports_the_setting(self):
        for path,value,detail in [
            (("source","api_url"),"https://example.org:bad/jobs","source.api_url"),
            (("source","headers"),{"Accept":"a\x00b"},"source.headers"),
            (("safety","maximum_json_depth"),True,"maximum_json_depth"),
        ]:
            cfg=load_config("tests/fixtures/remotive-config.json")
            cfg[path[0]][path[1]]=value
            with self.subTest(path=path),self.assertRaisesRegex(ConfigurationValidationError,detail):
                validate(cfg)

    def test_malformed_saved_hit_isolated(self):
        fields=dict(title="Engineer",company_name="Acme",skills=[],seniority="senior",
                    job_type="contract",locations="India",url="https://example.org/job")
        valid=dict(is_blurred=True,discovered_on="2026-12-04 00:00:00",_formatted=fields)
        hits=[valid,dict(valid,discovered_on="impossible"),dict(valid,id="second")]
        faults=RecordFaults("saved")
        self.assertEqual(len(list(matching_jobs({"result":{"results":[{"hits":hits}]}},faults))),2)
        self.assertEqual(faults.count,1)

    def test_record_savepoint_rollback_and_safe_continuation(self):
        cfg=load_config("tests/fixtures/remotive-config.json")
        ledger=Ledger(":memory:")
        self.addCleanup(ledger.sql.close)
        original=ledger.accept
        def accept(name,keys,fields,*args):
            original(name,keys,fields,*args)
            if fields["title"]=="broken":
                raise RecordValidationError()
        rows=[([c*64,None,None,None],{"title":title}) for c,title in
              [("a","first"),("b","broken"),("c","last")]]
        faults=RecordFaults("live")
        with patch.object(ledger,"accept",accept):
            batches.apply(ledger,"live","scope",rows,int(time.time()),cfg,True,True,ledger.save,faults=faults)
        self.assertEqual(faults.count,1)
        self.assertEqual([(r["serial"],r["fields"]["title"]) for r in ledger.rows("live")],[(1,"first"),(2,"last")])
        self.assertIsNone(ledger.sql.execute("SELECT uid FROM identities WHERE strong=?",("b"*64,)).fetchone())
        checkpoint.verify(ledger.sql)
        ledger.sql.execute("UPDATE counters SET last=1")
        with self.assertRaisesRegex(StateCorruptionError,"counter"):
            checkpoint.verify(ledger.sql)

    def test_scheduler_type_confusion_fails_closed(self):
        with self.assertRaisesRegex(StateCorruptionError,"pending_publication"):
            scheduler_state(dict(scheduler.load(),pending_publication="false"))
