"""Synthetic direct jobs. Compare the exact same payload on two code revisions."""
import hashlib
import json
import statistics
import tempfile
import time
from contextlib import chdir, closing
from pathlib import Path

from src.batches import apply
from src.config import load_config
from src.identity import evidence
from src.ledger import Ledger
from src.publisher import publish
from src.reverse_batch import ReverseBatch
from src.validation import RecordFaults


def benchmark(count=5000):
    config=load_config("tests/fixtures/remotive-config.json")
    config["source"].update(adapter="direct_jobs",api_url="https://remotive.com/api/v2/jobs/search/",
                            search_url=["https://remotive.com/remote-jobs?location=India"])
    config["extraction"]["fields"]={k:k for k in ("title","company","url","location","seniority","job_type","discovered_on")}
    config["deduplication"]["allow_expired_jobs_to_reappear"]=False
    frontend=Path("frontend").resolve()
    # Use a fixed future timestamp so all replays have the same display date.
    first=2208988800
    with tempfile.TemporaryDirectory() as directory, chdir(directory), ReverseBatch() as batch:
        ledger=Ledger(":memory:")
        with closing(ledger.sql) as db:
            for i in range(count):
                fields=dict(title=f"Engineer {i}",company="Example",url=f"https://example.org/jobs/{i}",
                            location="India",seniority="junior",job_type="full-time",discovered_on="2040-01-01 00:00:00")
                batch.append((evidence("synthetic",[("job_id",i),("application_url",fields["url"])],
                                       fields,["company","title"]),fields))
            faults=RecordFaults("live")
            faults.origins=[(hashlib.sha256(config["source"]["search_url"][0].encode()).hexdigest(),)]*count
            timings=[]
            for i in range(6):
                progress={}
                start=time.perf_counter()
                apply(ledger,"live","benchmark",batch,first,config,False,True,db.commit,progress,faults)
                db.commit()
                timings.append(time.perf_counter()-start)
                assert progress["duplicates" if i else "accepted"]==count
            rows=list(ledger.rows("live"))
            assert len(rows)==count and rows[0]["serial_number"]==1 and rows[-1]["serial_number"]==count
            source=dict(default_dataset="live",partial=False,last_success=first,
                        live={"records":rows},saved={"records":[]})
            publish(frontend=frontend,source=source,config=config,runtime={"consecutive_failures":0},now=first)
            files={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path("dist").rglob("*.json"))}
            print("rows",count,"initial",round(timings[0],4),"median replay",round(statistics.median(timings[1:]),4))
            print("JSON",len(files),hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest())


if __name__=="__main__":
    benchmark()
