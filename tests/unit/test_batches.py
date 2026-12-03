import unittest
from zoneinfo import ZoneInfo
from src.batches import apply
from src.config import load_config


class Checkpoints(unittest.TestCase):
    def test_intermediate_keeps_previous_and_final_removes_it(self):
        cfg=load_config("tests/fixtures/remotive-config.json")
        bucket={"seen":{},"records":{},"counters":{}}
        args=(1000000,ZoneInfo("Asia/Kolkata"),{},cfg)
        apply(bucket,[("old",{})],*args,False,lambda:None)
        rows=[(str(i),{"title":str(i)}) for i in range(150)]
        middle=[]
        apply(bucket,rows+[rows[0]],*args,True,lambda:middle.append(set(bucket["records"])))
        self.assertIn("old",middle[0])
        self.assertNotIn("old",bucket["records"])
        self.assertEqual(len(bucket["records"]),150)
