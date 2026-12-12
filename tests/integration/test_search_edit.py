import json
import unittest
from pathlib import Path
from src.search_edit import change
from src.remotive import SEARCH_API


class SearchEdit(unittest.TestCase):
    a="https://remotive.com/remote-jobs?location=India&lang=en&skills=sql"
    b=a.replace("sql","azure")
    c=a.replace("sql","python")

    def setUp(self):
        self.cfg=json.loads(Path("tests/fixtures/remotive-config.json").read_text())
        self.cfg["source"].update(adapter="direct_jobs",method="POST",api_url=SEARCH_API,search_url=[self.a])
        self.cfg["extraction"].update(records_path="result.results.*.hits",record_structure="array",
            fields=dict(title="title",company="company_name",location="locations",url="url",
                        discovered_on="discovered_on",seniority="seniority"))

    def edit(self,action,index,url="",revision="current"):
        return json.loads(change(json.dumps(self.cfg),"current",
            dict(operation=action,position=str(index),url=url,revision=revision)))

    def test_crud_preserves_config(self):
        old=json.dumps(self.cfg)
        self.cfg=self.edit("add",1,self.b)
        self.assertEqual(self.cfg["source"]["search_url"],[self.a,self.b])
        self.cfg=self.edit("edit",1,self.c)
        self.assertEqual(self.cfg["source"]["search_url"],[self.a,self.c])
        self.assertEqual(json.dumps(self.edit("delete",1)),old)

    def test_stale_config(self):
        with self.assertRaisesRegex(ValueError,"Configuration changed"):
            self.edit("add",1,self.b,"old")

    def test_invalid_operation_or_last_url(self):
        for action,index in [("delete",0),("edit",-1),("edit",1),("add",0),("clear",0)]:
            with self.subTest(action=action,index=index), self.assertRaises(ValueError):
                self.edit(action,index,self.b)

    def test_duplicates_and_unsafe_urls(self):
        for url in [self.a,self.a+"&skillsOperator=or",self.b+"&token=secret",self.c+"#x",
                    self.c.replace("remotive.com","example.com"),self.c+"&location=US","javascript:alert(1)"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.edit("add",1,url)
