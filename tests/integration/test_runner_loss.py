"""Exercise real process loss and Git persistence with an offline Pages destination."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from src import checkpoint, recovery, scheduler
from src.config import load_config
from src.ledger import Ledger
from src.main import main
from src.publisher import publish
from src.state import write_json
from src.watchdog import supervise

ROOT=Path(__file__).resolve().parents[2]


def git(*args):
    subprocess.run(["git",*args],check=True,capture_output=True,timeout=30)


def worker(kind):
    # Descending API order makes the reverse consumer visit 0 first.
    ids=[*range(500),*range(500),*range(500,9500)]
    def deliver(source,limits,decode):
        with open("calls","a") as out:
            print("request",file=out)
        with tempfile.TemporaryFile() as stream:
            stream.write(json.dumps({"jobs":[{"id":i,"title":str(i),"company_name":"Acme"}
                                             for i in reversed(ids)]}).encode())
            return decode(stream)
    original=Ledger.accept
    def fault(db,name,keys,fields,*args):
        outcome=original(db,name,keys,fields,*args)
        if fields["title"]=="6000":
            Path("reached").touch()
            if kind=="kill":
                os.kill(os.getpid(),signal.SIGKILL)
            time.sleep(120)
        return outcome
    with patch("src.main.fetch_configured",side_effect=deliver),patch.object(Ledger,"accept",fault):
        main(True)


def schedule(action):
    with patch.object(sys,"argv",["scheduler",action,"publication"]):
        scheduler.cli()


class RunnerLoss(unittest.TestCase):
    def simulate(self,kind,checkpoint_size,expected_new,fail_deploy=False):
        cfg=load_config(ROOT/"tests/fixtures/remotive-config.json")
        cfg["source"].update(adapter="generic",api_url="https://example.org/jobs")
        cfg["scraping"]["enabled"]=True
        cfg["recovery"]["checkpoint_batch_size"]=checkpoint_size
        cfg["recovery"]["checkpoint_interval_seconds"]=300
        cfg["extraction"].update(fields={"title":"title"},identity_fields={"job_id":"id"},required_fields=["title"])
        cfg["extraction"]["fields"]["company"]="company_name"
        cfg["deduplication"].update(identifier_priority=["job_id","fingerprint"],fingerprint_fields=["title","company"])
        with tempfile.TemporaryDirectory() as tmp,chdir(tmp),patch.dict(os.environ,
                {"GITHUB_RUN_ID":"acceptance","GITHUB_RUN_ATTEMPT":"1","GITHUB_ACTIONS":"true",
                 "PYTHONPATH":str(ROOT)},clear=False):
            write_json("config.json",cfg)
            git("init","--bare","--initial-branch=scraper-state","remote.git")
            git("clone","remote.git",".runtime-state")
            ledger=Ledger()
            first=int(time.time())-3600
            ledger.accept("live",("a"*64,None,None,None),{"title":"existing","company":"Acme"},first,first,True,set())
            ledger.save()
            ledger.sql.close()
            state=scheduler.load()
            write_json(scheduler.PATH,state)
            main(False)
            publish(ROOT/"frontend",destination=Path("online"))
            self.assertTrue(scheduler.decide(cfg,state,"immediate",int(time.time()),"acceptance"))
            write_json(scheduler.PATH,state)
            shutil.copytree("data",".runtime-state/data")
            git("-C",".runtime-state","add","data")
            git("-C",".runtime-state","-c","user.name=test","-c","user.email=test@example.org","commit","-m","seed")
            git("-C",".runtime-state","push","-u","origin","scraper-state")
            watch=Path("watch")
            watch.mkdir()
            rc=supervise([sys.executable,str(Path(__file__).resolve()),kind],watch,time.monotonic()+70,
                         4,1024,poll=.1,grace=.2)
            self.assertNotEqual(rc,0)
            self.assertTrue(Path("reached").exists(),"Worker must reach record 6501")
            if kind=="stall":
                self.assertTrue((watch/"stop").exists())
            expected_count=expected_new+1
            def clean_runner():
                for name in ("data","build","dist",".runtime-state"):
                    if Path(name).exists():
                        shutil.rmtree(name)
                git("clone","remote.git",".runtime-state")
                checkpoint.restore()
            def rebuild():
                with patch("src.main.fetch_configured",side_effect=AssertionError("Offline recovery contacted source")):
                    recovery.rebuild()
                    publish(ROOT/"frontend")
                # The push pipeline has already checked this frontend. Simulate
                # that event while exercising the real stamp and staging logic.
                with patch.dict(os.environ,GITHUB_EVENT_NAME="push"):
                    schedule("stage")
                self.assertRegex(scheduler.load()["verified_dashboard"],r"^[a-f0-9]{64}$")
                checkpoint.checkpoint()
            def contents(site):
                index=json.loads((site/"data/dates.json").read_bytes())
                return [r for d in index["dates"] for r in json.loads((site/"data"/(d+".json")).read_bytes())["records"]]
            clean_runner()
            progress=scheduler.load()["ingestion_progress"]["live"]
            self.assertEqual((progress["processed"],progress["duplicates"],progress["accepted"]),
                             (expected_new+500,500,expected_new))
            self.assertEqual(progress["total"]-progress["processed"],10000-expected_new-500)
            rebuild()
            before=contents(Path("dist"))
            if fail_deploy:
                schedule("nack")
                checkpoint.checkpoint()
                self.assertTrue(scheduler.load()["pending_publication"])
                self.assertEqual([r["fields"]["title"] for r in contents(Path("online"))],["existing"])
                clean_runner()
                rebuild()
                self.assertEqual(contents(Path("dist")),before)
            shutil.copytree("dist","online",dirs_exist_ok=True)
            schedule("ack")
            checkpoint.checkpoint()
            rows=contents(Path("online"))
            self.assertEqual(len(rows),expected_count)
            self.assertEqual({r["fields"]["title"] for r in rows},{"existing",*map(str,range(expected_new))})
            from datetime import datetime
            old=next(r for r in rows if r["fields"]["title"]=="existing")
            self.assertEqual(datetime.fromisoformat(old["first_scraped_at"]).timestamp(),first)
            self.assertEqual(datetime.fromisoformat(old["expires_at"]).timestamp(),first+172800)
            for day in {r["date"] for r in rows}:
                numbers=[r["serial_number"] for r in rows if r["date"]==day]
                self.assertEqual(numbers,list(range(1,len(numbers)+1)))
            self.assertEqual(Path("calls").read_text().splitlines(),["request"])
            self.assertFalse(scheduler.load()["pending_publication"])

    def test_stalled_worker_publishes_6500_durable_observations(self):
        self.simulate("stall",500,6000)

    def test_hard_kill_discards_uncheckpointed_tail(self):
        self.simulate("kill",1000,5500)

    def test_failed_deployment_retries_offline_after_loss(self):
        self.simulate("kill",500,6000,True)


if __name__=="__main__":
    worker(sys.argv[1])
