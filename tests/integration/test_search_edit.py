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

    def test_schedule_commit_preserves_urls_and_safety(self):
        settings=dict(enabled=False,interval_minutes=360,eligibility_minutes=60,maximum_automatic_per_day=8)
        def save(values):
            return json.loads(change(json.dumps(self.cfg),"v",dict(operation="settings",revision="v",settings=json.dumps(values))))
        updated=save(settings)
        self.assertEqual(updated["scraping"],dict(self.cfg["scraping"],**settings))
        self.assertEqual(updated["source"],self.cfg["source"])
        for bad in (dict(eligibility_minutes=15),dict(maximum_automatic_per_day=49),dict(interval_minutes=50),
                    dict(enabled="false"),dict(maximum_source_requests_per_run=2)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                save(dict(settings,**bad))

    def test_discovery_date_roundtrip_and_validation(self):
        def save(value):
            settings=dict(enabled=True,interval_minutes=180,eligibility_minutes=30,
                          maximum_automatic_per_day=4,discovered_from=value)
            return json.loads(change(json.dumps(self.cfg),"v",dict(operation="settings",revision="v",settings=json.dumps(settings))))
        for value in ("2024-02-29",None):
            self.assertEqual(save(value)["scraping"]["discovered_from"],value)
        for bad in ("2025-02-29","",True,10,"20260101","01/01/2026","9999-12-31"):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                save(bad)

    def test_industry_search_alongside_skills(self):
        from src.remotive import search_body
        url=Path("tests/fixtures/industry-url.txt").read_text().strip()
        self.cfg=self.edit("add",1,url)
        urls=self.cfg["source"]["search_url"]
        self.assertEqual(urls,[self.a,url])
        first,second=search_body(urls)["requests"]
        self.assertEqual(first,search_body([self.a])["requests"][0])
        browser=json.loads(Path("tests/fixtures/industry-request.json").read_text())
        self.assertEqual(search_body(url),browser)
        self.assertEqual(second,browser["requests"][0])
        with self.assertRaisesRegex(ValueError,"already exists"):
            self.edit("add",2,url.replace("+","%20"))

    def test_industry_combines_with_required_skills(self):
        from src.remotive import search_entry
        url=self.a+"%2Cpython&skillsOperator=and&industry=Healthcare"
        self.assertEqual(search_entry(url)["params"]["facetFilters"],
                         [["location_filters:India"],["industry:Healthcare"],["lang:en"],
                          ["skills:sql"],["skills:python"]])

    def test_invalid_filter_values(self):
        for suffix in ("industry=IT%2C","employment-type=","experience=junior&experience=senior",
                       "industry=%GG","industry=%FF","industry=IT%00"):
            with self.subTest(suffix=suffix),self.assertRaises(ValueError):
                self.edit("add",1,self.a+"&"+suffix)

    def test_browser_payload_independent_of_query_order(self):
        from src.remotive import search_body
        base,query=Path("tests/fixtures/industry-url.txt").read_text().strip().split("?")
        reordered=base+"?"+"&".join(reversed(query.split("&")))
        expected=json.loads(Path("tests/fixtures/industry-request.json").read_text())
        self.assertEqual(search_body([reordered,base+"?"+query]),expected)

    def test_cybersecurity_without_language_matches_browser_payload(self):
        from src.remotive import search_body
        url="https://remotive.com/remote-jobs?location=India&experience=entry-level%2Cintern&industry=Cybersecurity"
        self.cfg=self.edit("add",1,url)
        expected={"requests":[{"indexName":"remotive_unlimited","params":{
            "facetFilters":[["seniority:entry-level","seniority:intern"],["location_filters:India"],["industry:Cybersecurity"]],
            "hitsPerPage":35,"page":0,"query":"","tagFilters":"","skillsOperator":"or","locationMode":"open"}}],
            "paywallProfile":"custom"}
        self.assertEqual(search_body(url),expected)
        combined=search_body(self.cfg["source"]["search_url"])["requests"]
        self.assertEqual(combined,search_body(self.a)["requests"]+expected["requests"])
        self.assertEqual(len(search_body([url,url+"&lang=en"])["requests"]),2)

    def test_optional_language_still_validates_provided_parameters(self):
        base="https://remotive.com/remote-jobs?"
        for query in ("location=India&lang=","location=India&lang=en&lang=fr"):
            with self.subTest(query=query),self.assertRaises(ValueError):
                self.edit("add",1,base+query)
        with self.assertRaises(ValueError):
            self.edit("add",1,"https://remotive.com/remote/jobs/software-development/software-engineer-no-id")

    def test_public_link_variants(self):
        from src.remotive import search_entry
        for query in ("","?industry=Cybersecurity","?q=data+engineer","?location=India&skillsOperator=and","?category=Data"):
            url="https://www.remotive.com/remote-jobs/"+query
            self.assertEqual(self.edit("add",1,url)["source"]["search_url"][-1],url)
        job="https://remotive.com/remote/jobs/software-development/software-engineer-1-6855025"
        self.cfg=self.edit("add",1,job)
        self.assertEqual(search_entry(job)["params"]["query"],"software engineer 1")
        with self.assertRaises(ValueError):
            self.edit("add",2,"https://remotive.com/remote-jobs/another-name-6855025")
        for bad in ("?session=a","?token=bad","?source=%00","?key=secret"):
            with self.assertRaises(ValueError):
                self.edit("add",2,job.replace("6855025","6855026")+bad)
