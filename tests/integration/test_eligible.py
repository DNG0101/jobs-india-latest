"""Drive plan, fetch, merge and recovery without contacting a source."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from src import scheduler
from src.config import load_config
from src.main import main
from src.state import write_json


class EligibleRun(unittest.TestCase):
    def test_one_call_then_offline_republish_and_no_catchup(self):
        root=Path.cwd()
        c=load_config("tests/fixtures/remotive-config.json")
        c["source"].update(adapter="generic",api_url="https://example.org/data")
        c["scraping"]["enabled"]=True
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,{"GITHUB_RUN_ID":"mock"},clear=True):
            try:
                os.chdir(temp)
                write_json("config.json",c)
                write_json("build/direct-jobs.json",[])
                s=scheduler.load()
                self.assertTrue(scheduler.decide(c,s,"normal",123,"mock"))
                write_json(scheduler.PATH,s)
                rows=[{"title":v,"url":v,"company_name":"Acme"} for v in ("One","Two","Two")]
                def deliver(source,limits,decode):
                    with tempfile.TemporaryFile() as file:
                        file.write(json.dumps({"jobs":rows}).encode())
                        return decode(file)
                with patch("src.main.read_saved_batch",return_value=([],{})), patch("src.main.fetch_configured",side_effect=deliver) as fetch:
                    self.assertFalse(main(True))
                    self.assertFalse(main(False))
                    fetch.assert_called_once()
                result=json.loads(Path("build/records.json").read_text())
                self.assertEqual([(r["serial"],r["fields"]["title"]) for r in result["live"]["records"]],[(1,"Two"),(2,"One")])
                self.assertFalse(scheduler.decide(c,scheduler.load(),"normal",124,"next"))
            finally:
                os.chdir(root)
