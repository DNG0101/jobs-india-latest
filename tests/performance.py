"""Offline, synthetic ingestion and replay benchmark."""
import hashlib
import resource
import tempfile
import time
from contextlib import chdir, closing

from src.batches import apply
from src.config import load_config
from src.ledger import Ledger
from src.reverse_batch import ReverseBatch


def measure(count, config):
    ledger = Ledger(":memory:")
    with closing(ledger.sql) as db, ReverseBatch() as batch:
        for index in range(count):
            key = hashlib.sha256(str(index).encode()).hexdigest()
            batch.append(([key, None, None, None], {"title": str(index)}))
        now = int(time.time())
        for phase in ("initial", "replay"):
            start = time.perf_counter()
            apply(ledger, "live", "scope", batch, now, config, False, True, db.commit)
            db.commit()
            elapsed = time.perf_counter() - start
            assert db.execute("SELECT count(*),max(serial_number) FROM active").fetchone() == (count, count)
            assert db.execute("SELECT count(*) FROM identities").fetchone()[0] == count
            assert next(ledger.rows("live"))["fields"]["title"] == str(count - 1)
            print(count, phase, round(elapsed, 3), "seconds", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, "KiB peak")


if __name__ == "__main__":
    config = load_config("tests/fixtures/remotive-config.json")
    with tempfile.TemporaryDirectory() as directory, chdir(directory):
        for count in (1000, 5000, 10000):
            measure(count, config)

    # Parsing and expiry are measured independently of network and Git latency.
    import json
    from src.extractor import project_response
    config["source"]["adapter"]="generic"
    with tempfile.TemporaryDirectory() as directory,chdir(directory):
        with tempfile.TemporaryFile() as source, ReverseBatch() as batch:
            source.write(b'{"jobs":[')
            for i in range(25000):
                if i:
                    source.write(b",")
                source.write(json.dumps({"id":i,"title":str(i),"company_name":"Acme"}).encode())
            source.write(b"]}")
            started=time.perf_counter()
            assert project_response(source,config,batch)==0 and len(batch)==25000
            print("Parsed and projected",len(batch),"rows in",round(time.perf_counter()-started,3),"seconds")
            ledger=Ledger(":memory:")
            with closing(ledger.sql) as db:
                now=int(time.time())
                apply(ledger,"live","benchmark",batch,now,config,False,True,db.commit)
                for sql,args in [("SELECT uid FROM identities WHERE strong=?",("id",)),
                                 ("DELETE FROM active WHERE expires_at<=?",(now,))]:
                    plan=db.execute("EXPLAIN QUERY PLAN "+sql,args).fetchall()
                    assert any("SEARCH" in row[-1] and "INDEX" in row[-1] for row in plan),plan
                started=time.perf_counter()
                ledger.expire(now+172800)
                assert db.execute("SELECT count(*) FROM active").fetchone()[0]==0
                assert db.execute("SELECT count(*) FROM identities").fetchone()[0]==25000
                print("Expired 25000 active rows in",round(time.perf_counter()-started,3),
                      "seconds. Peak RSS",resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,"KiB")

    # Same synthetic input, ordered public JSON hashes and median replay time.
    from replay_benchmark import benchmark
    benchmark()
