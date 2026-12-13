import json
import os
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from src.identity import digest
from src.ledger import Ledger
from src.config import load_config
from src.main import main
from src.scheduler import decide, load, publication
from src.state import STATE, TTL, ingest, write_json


class PausedMaintenance(unittest.TestCase):
    def test_expiry_and_pending_publication_without_source_input(self):
        cfg=load_config("tests/fixtures/remotive-config.json")
        cfg["scraping"]["enabled"]=False
        cfg["source"]["api_url"]=""
        now=200000
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            write_json("config.json",cfg)
            buckets={}
            for name in ("saved","live"):
                bucket=buckets[name]={"scope":"previous-scope","seen":{},"records":{},"counters":{}}
                for key,stamp in (("expired",now-TTL),("current",now-5)):
                    ingest(bucket,[(digest(key),{"title":key})],stamp,ZoneInfo("UTC"))
            write_json(STATE,{"version":1,"sources":buckets})
            with patch("src.main.read_saved_batch",side_effect=AssertionError("unexpected saved import")), \
                 patch("src.main.fetch_configured",side_effect=AssertionError("unexpected API request")), \
                 patch("src.main.time.time",return_value=now):
                for mode in ("normal","immediate","recovery","publication","cleanup"):
                    self.assertFalse(decide(cfg,load(),mode,now,mode))
                    main(False)
                with self.assertRaises(ValueError):
                    main(True)
            state=json.loads(STATE.read_text())
            site=json.loads(Path("build/records.json").read_text())
            self.assertEqual(state["version"],2)
            ledger=Ledger()
            try:
                for name in buckets:
                    current,=list(ledger.rows(name))
                    self.assertEqual(current["fields"],{"title":"current"})
                    self.assertEqual(current["serial"],buckets[name]["records"][digest("current")]["serial"])
                    self.assertEqual(site[name]["dates"],[current["day"]])
                self.assertTrue(ledger.hits("legacy",digest("expired")))
            finally:
                ledger.sql.close()
            Path("dist").mkdir()
            Path("dist/records.json").write_bytes(Path("build/records.json").read_bytes())
            pending=load()
            self.assertTrue(publication(cfg,pending,"recovery",now))
