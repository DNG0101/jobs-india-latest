import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src.watchdog import supervise


class Watchdog(unittest.TestCase):
    def test_stalled_worker_is_killed_and_open_transaction_rolls_back(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            db = root / "state.sqlite"
            worker = """
import sqlite3, sys, time
db = sqlite3.connect(sys.argv[1])
db.execute('create table jobs(id integer)')
db.execute('insert into jobs values(1)')
db.commit()
db.execute('insert into jobs values(2)')
time.sleep(120)
"""
            start = time.monotonic()
            result = supervise([sys.executable, "-c", worker, str(db)], root, start+15,
                               1, 1024, poll=0.05, grace=0.1)
            self.assertNotEqual(result, 0)
            self.assertLess(time.monotonic()-start, 10)
            with sqlite3.connect(db) as restored:
                self.assertEqual(restored.execute("select * from jobs").fetchall(), [(1,)])

    def test_cooperative_worker_flushes_before_deadline(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            worker = """
import os, time
from pathlib import Path
root = Path(os.environ['SCRAPER_WATCH_DIR'])
while not (root/'stop').exists():
    (root/'progress').touch()
    time.sleep(.02)
(root/'flushed').touch()
"""
            result = supervise([sys.executable,"-c",worker],root,time.monotonic()+1,
                               8,1024,poll=0.05,grace=1)
            self.assertNotEqual(result,0)
            self.assertTrue((root/"flushed").exists())

    def test_pressure_and_exhausted_job_budget(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            for reason in ("worker memory pressure","low disk space"):
                with patch("src.watchdog.pressure", return_value=reason):
                    self.assertNotEqual(supervise([sys.executable,"-c","import time;time.sleep(20)"],
                                                  root,time.monotonic()+10,10,1024,grace=.01),0)
            self.assertNotEqual(supervise(["never-launched"],root,time.monotonic()-1,10,1024),0)
