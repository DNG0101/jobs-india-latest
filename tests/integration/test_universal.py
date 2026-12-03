import json
import tempfile
import unittest
from zoneinfo import ZoneInfo

from src.batches import apply
from src.ledger import Ledger
import time
from src.config import load_config, validate
from src.extractor import project_response
from src.reverse_batch import ReverseBatch


class UniversalExtraction(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config("tests/fixtures/remotive-config.json")
        self.cfg["source"]["adapter"]="generic"
        self.ex=self.cfg["extraction"]
        self.ex.update(records_path="", fields={"Title":"title","Company":"company.name","Optional":"experience"},
                       identity_fields={"job_id":"id"}, required_fields=["Title"], missing_value=None)
        self.cfg["deduplication"].update(identifier_priority=["job_id","fingerprint"],fingerprint_fields=["Title","Company"])
        validate(self.cfg)

    def stage(self,response,batch):
        with tempfile.TemporaryFile() as file:
            file.write(response if isinstance(response,bytes) else json.dumps(response).encode())
            return project_response(file,self.cfg,batch)

    def test_reverse_new_rows_keep_previous_serials(self):
        ledger=Ledger(":memory:")
        self.addCleanup(ledger.sql.close)
        for names,expected in [("ABCDE","EDCBA"),("FBGG","EDCBAGF")]:
            rows=[{"id":n,"title":n,"company":{"name":"Example Company"}} for n in names]
            with ReverseBatch() as batch:
                self.assertEqual(self.stage(rows,batch),0)
                apply(ledger,"live","scope",batch,int(time.time()),self.cfg,False,True,lambda:None)
            self.assertEqual([(r["serial"],r["fields"]["Title"]) for r in ledger.rows("live")],
                             list(enumerate(expected,1)))
        first=next(ledger.rows("live"))["fields"]
        self.assertEqual(list(first),["Title","Company","Optional"])
        self.assertEqual(first["Company"],"Example Company")
        self.assertIsNone(first["Optional"])

    def test_objects_and_nested_arrays(self):
        row={"id":"J101","title":"Java Developer","company":{"name":"Example Company"}}
        for payload,path,mode in [(row,"","object"),({"data":{"job":row}},"data.job","auto"),
                                  ({"data":{"jobs":[row]}},"data.jobs","array"),
                                  ([[row]],"0","array")]:
            with self.subTest(path=path), ReverseBatch() as batch:
                self.ex.update(records_path=path,record_structure=mode)
                self.assertEqual(self.stage(payload,batch),0)
                self.assertEqual(next(iter(batch))[1]["Company"],"Example Company")

    def test_maps_scalar_values_literal_paths_and_wildcard_groups(self):
        self.ex.update(record_structure="map",records_path="groups.*.prices",fields={"Title":"$key","Rate":"$value"},
                       identity_fields={"job_id":"$key"})
        payload={"groups":{"b":{"prices":{"z":0,"a":False}},"a":{"prices":{"m":123}}}}
        with ReverseBatch() as batch:
            self.stage(payload,batch)
            self.assertEqual([r for _,r in batch],[{"Title":"m","Rate":123},{"Title":"a","Rate":False},{"Title":"z","Rate":0}])
        self.ex.update(records_path="/key.with.dot/~1",fields={"Title":"$key","Rate":"/odd.key/~0"})
        with ReverseBatch() as batch:
            self.stage({"key.with.dot":{"/":{"District":{"odd.key":{"~":4}}}}},batch)
            self.assertEqual(next(iter(batch))[1],{"Title":"District","Rate":4})

    def test_validation_invalid_rows_empty_and_malformed_document(self):
        self.ex["records_path"]="data.jobs"
        for bad in ({}, {"data":{"jobs":42}}, b'{"data":{"jobs":[{"title":"A"}]}} trailing',
                    b'{"data":{"jobs":[{"title":"A"},]}}', {"data":{"jobs":[{}]}}):
            with self.subTest(bad=bad), ReverseBatch() as batch, self.assertRaises(ValueError):
                self.stage(bad,batch)
        with ReverseBatch() as batch:
            self.assertEqual(self.stage({"data":{"jobs":[]}},batch),0)
            self.assertEqual(len(batch),0)
        with ReverseBatch() as batch:
            self.assertEqual(self.stage({"data":{"jobs":[{},{"id":"1","title":"Good"}]}},batch),1)
            self.assertEqual(len(batch),1)
        self.ex["skip_invalid_records"]=False
        with ReverseBatch() as batch,self.assertRaises(ValueError):
            self.stage({"data":{"jobs":[{"id":"1","title":"Good"},{}]}},batch)

    def test_reverse_spool_crosses_many_batch_boundaries(self):
        with tempfile.TemporaryFile() as file, ReverseBatch() as batch:
            file.write(b"[")
            for i in range(25000):
                if i: file.write(b",")
                file.write(json.dumps({"id":str(i),"title":str(i)}).encode())
            file.write(b"]")
            self.assertEqual(project_response(file,self.cfg,batch),0)
            self.assertEqual(len(batch),25000)
            for expected,(_,fields) in zip(range(24999,-1,-1),batch,strict=True):
                self.assertEqual(fields["Title"],str(expected))
