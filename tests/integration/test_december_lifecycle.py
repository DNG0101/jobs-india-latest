import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import chdir
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from integrations.snapshot import records
from src import scheduler
from src.config import load_config
from src.ledger import IST, Ledger
from src.main import main
from src.publisher import publish
from src.state import write_json


class DecemberLifecycle(unittest.TestCase):
    def test_five_observations_and_permanent_registry(self):
        cfg=load_config("tests/fixtures/remotive-config.json")
        cfg["source"].update(adapter="generic",api_url="https://example.org/jobs")
        cfg["scraping"]["enabled"]=True
        frontend=Path("frontend").resolve()
        with tempfile.TemporaryDirectory() as tmp,chdir(tmp),patch.dict(os.environ,{},clear=True):
            write_json("config.json",cfg)
            def observe(day,hour,names,expected):
                now=datetime(2026,12,day,hour,tzinfo=IST)
                stamp=int(now.timestamp())
                def deliver(source,limits,decode):
                    with tempfile.TemporaryFile() as body:
                        body.write(json.dumps({"jobs":[{"id":n,"title":n,"company_name":"Example"} for n in names]}).encode())
                        return decode(body)
                state=scheduler.load()
                execution=f"{day}-{hour}"
                os.environ["GITHUB_RUN_ID"]=execution
                if names:
                    self.assertTrue(scheduler.decide(cfg,state,"immediate",stamp,execution))
                    write_json(scheduler.PATH,state)
                with patch("time.time",return_value=stamp),patch("src.main.fetch_configured",side_effect=deliver) as fetch:
                    self.assertFalse(main(bool(names)))
                    self.assertEqual(fetch.call_count,int(bool(names)))
                    if Path("dist").exists():
                        shutil.rmtree("dist")
                    publish(frontend)
                    with patch.object(sys,"argv",["scheduler","stage","publication"]):
                        scheduler.cli()
                    with patch.object(sys,"argv",["scheduler","ack"]):
                        scheduler.cli()
                index=json.loads(Path("dist/data/dates.json").read_bytes())
                self.assertEqual(index["counts"],{d:len(items) for d,items in expected.items()})
                self.assertEqual(index["dates"],sorted(expected,reverse=True))
                self.assertEqual({p.stem for p in Path("dist/data").glob("20*.json")},set(expected))
                for d,items in expected.items():
                    self.assertEqual([(r["serial_number"],r["fields"]["title"]) for r in records("dist",d,now=now)],items)
                self.assertEqual(len(records("dist",now.date().isoformat(),now=now)),len(expected.get(now.date().isoformat(),[])))
            d2,d3="2026-12-02","2026-12-03"
            initial=list(enumerate("EDCBA",1))
            later=[(6,"F"),(7,"G")]
            next_day=[(1,"H"),(2,"I")]
            observe(2,6,"ABCDE",{d2:initial})
            observe(2,9,"GFABCDE",{d2:initial+later})
            observe(3,6,"IHAF",{d2:initial+later,d3:next_day})
            observe(4,6,"",{d2:later,d3:next_day})
            observe(4,9,"",{d3:next_day})
            observe(5,6,"A",{})
            ledger=Ledger()
            self.addCleanup(ledger.sql.close)
            self.assertEqual(ledger.sql.execute("select count(*) from identities").fetchone(),(9,))
            self.assertEqual(dict(ledger.sql.execute("select date,last from counters")),{d2:7,d3:2})
