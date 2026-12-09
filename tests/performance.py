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
    config = load_config()
    with tempfile.TemporaryDirectory() as directory, chdir(directory):
        for count in (1000, 5000, 10000):
            measure(count, config)
