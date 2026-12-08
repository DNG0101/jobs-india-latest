import unittest
from zoneinfo import ZoneInfo
from src.batches import apply
from src.config import load_config


class Checkpoints(unittest.TestCase):
    def test_intermediate_keeps_previous_and_final_removes_it(self):
        cfg=load_config("tests/fixtures/remotive-config.json")
        from src.ledger import Ledger
        import time
        ledger=Ledger(":memory:")
        self.addCleanup(ledger.sql.close)
        def row(key):
            return ([key,None,None,None],{"title":key})
        def titles():
            return {r["fields"]["title"] for r in ledger.rows("live")}
        now=int(time.time())
        apply(ledger,"live","scope",[row("old")],now,cfg,False,True,lambda:None)
        apply(ledger,"live","scope",[],now,cfg,True,True,lambda:None)
        self.assertEqual(titles(),{"old"})
        rows=[row(str(i)) for i in range(150)]
        middle=[]
        apply(ledger,"live","scope",rows+[rows[0]],now,cfg,True,True,lambda:middle.append(titles()))
        self.assertIn("old",middle[0])
        self.assertNotIn("old",titles())
        self.assertEqual(len(titles()),150)

    def test_time_threshold_precedes_record_threshold(self):
        from itertools import count
        from unittest.mock import patch
        from src.ledger import Ledger
        cfg=load_config("tests/fixtures/remotive-config.json")
        ledger=Ledger(":memory:")
        self.addCleanup(ledger.sql.close)
        progress={}
        offsets=[]
        rows=[([str(i),None,None,None],{"title":str(i)}) for i in range(10)]
        with patch("src.batches.time.monotonic",side_effect=count(0,10)):
            apply(ledger,"live","scope",rows,200000,cfg,False,True,
                  lambda: offsets.append(progress["processed"]),progress)
        self.assertTrue(0 < offsets[0] < 10)
        self.assertEqual((progress["processed"],progress["total"]),(10,10))
