import json
import os
import tempfile
import time
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from src import recovery, scheduler
from src.config import load_config
from src.errors import CheckpointError, JSONParsingError, SourceTimeoutError, classify
from src.ledger import Ledger
from src.publisher import publish
from src.state import TTL, write_json


class OfflineRecovery(unittest.TestCase):
    def test_interrupted_run_expires_and_republishes_only_valid_checkpoint_rows(self):
        cfg=load_config("tests/fixtures/remotive-config.json")
        frontend=Path("frontend").resolve()
        now=int(time.time())
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            write_json("config.json",cfg)
            ledger=Ledger()
            for key,stamp in [("expired",now-TTL),("keep",now-10)]:
                ledger.accept("live",(key,None,None,None),{"title":key},stamp,stamp,True,set())
            ledger.save()
            expected=list(ledger.rows("live"))[-1]
            ledger.sql.close()
            state=scheduler.load()
            state.update(outstanding_request=True,last_run="old",partial=True,pending_publication=True)
            self.assertFalse(scheduler.decide(cfg,state,"recovery",now,"new"))
            write_json(scheduler.PATH,state)
            with patch("src.main.fetch_configured",side_effect=AssertionError), patch("src.main.read_saved_batch",side_effect=AssertionError):
                recovery.rebuild()
            publish(frontend=frontend)
            self.assertTrue(scheduler.publication(cfg,state,"recovery",now))
            actual=json.loads(Path("dist/records.json").read_text())["live"]["records"]
            self.assertEqual([(r["serial_number"],r["first_scraped_at"],r["expires_at"]) for r in actual],
                             [(expected["serial"],expected["first_seen"],expected["expires"])])
            with patch.dict(os.environ,{"GITHUB_RUN_ID":"new"}), patch("src.recovery.checkpoint") as commit:
                self.assertEqual(recovery.record("failure","true"),"failed")
                commit.assert_called_once()
            self.assertEqual(scheduler.load()["last_recovery"]["result"],"failed")

    def test_diagnostics_exclude_raw_exception_data(self):
        for err in [CheckpointError("SECRET"), JSONParsingError("SECRET"), SourceTimeoutError("SECRET")]:
            public=str(classify(err,CheckpointError))
            self.assertIn(err.code,public)
            self.assertNotIn("SECRET",public)
            self.assertIn(err.strategy,public)
