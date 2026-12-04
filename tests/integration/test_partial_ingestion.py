import json
import os
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from src import scheduler
from src.config import load_config
from src.ledger import Ledger
from src.main import main
from src.publisher import publish
from src.state import write_json


class PartialPublication(unittest.TestCase):
    def test_interrupted_record_never_consumes_serial_or_clears_accepted_jobs(self):
        frontend = Path("frontend").resolve()
        cfg = load_config("tests/fixtures/remotive-config.json")
        cfg["scraping"]["enabled"] = True
        cfg["source"].update(adapter="generic", api_url="https://example.org/jobs")
        cfg["extraction"]["previous_clear"] = True
        # In processing order, the first 6,500 contain 6,000 unique jobs.
        ids = [*range(6000), *range(500), *range(6000, 9500)]
        rows = [dict(id=i, title=str(i), company_name="Acme", url=f"https://example.org/{i}")
                for i in reversed(ids)]
        def deliver(source, limits, decode):
            with tempfile.TemporaryFile() as stream:
                stream.write(json.dumps({"jobs": rows}).encode())
                return decode(stream)
        original = Ledger.accept
        def interrupt(ledger, name, keys, fields, *args):
            original(ledger, name, keys, fields, *args)
            if fields["title"] == "6000":
                raise RuntimeError("Injected interruption after writing this record")

        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch.dict(os.environ, {"GITHUB_RUN_ID":"test"},clear=True):
            write_json("config.json",cfg)
            state=scheduler.load()
            self.assertTrue(scheduler.decide(cfg,state,"normal",1,"test"))
            write_json(scheduler.PATH,state)
            with patch("src.main.fetch_configured",side_effect=deliver) as fetch, patch.object(Ledger,"accept",interrupt):
                self.assertTrue(main(True))
                fetch.assert_called_once()
            publish(frontend)
            data=Path("dist/data")
            self.assertTrue(json.loads((data/"status.json").read_text())["partial"])
            dates=json.loads((data/"dates.json").read_text())["dates"]
            records=json.loads((data/(dates[0]+".json")).read_text())["records"]
            self.assertEqual([r["serial_number"] for r in records],list(range(1,6001)))
            self.assertEqual([r["fields"]["title"] for r in records],[str(i) for i in range(6000)])
            ledger=Ledger()
            try:
                self.assertEqual(ledger.sql.execute("SELECT last FROM counters").fetchone(),(6000,))
                self.assertEqual(ledger.sql.execute("SELECT count(*) FROM identities").fetchone(),(6000,))
            finally:
                ledger.sql.close()
