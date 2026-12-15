"""Exercise the one-response search with a fake origin and no network access."""
from contextlib import chdir
from email.message import Message
from io import BytesIO
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from src.api_client import fetch_configured
from src.config import load_config, validate
from src.errors import SourceAuthenticationError
from src.extractor import project_response
from src.remotive import SEARCH_API, search_body
from src.reverse_batch import ReverseBatch
from src.scheduler import decide, load


class SearchPOST(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config("tests/fixtures/remotive-config.json")
        self.source=self.cfg["source"]
        self.source.update(adapter="direct_jobs",api_url=SEARCH_API,method="POST",
                           authentication_secret_name="SOURCE_TEST")
        self.cfg["extraction"].update(records_path="result.results.*.hits",record_structure="array",
            fields=dict(title="title",company="company_name",location="locations",url="url",
                        discovered_on="discovered_on",seniority="seniority"))
        self.cfg["scraping"]["enabled"]=True
        self.source["search_url"]="https://remotive.com/remote-jobs?location=India&lang=en&skills=sql%2Cdata+analysis%2Cai%2Fml"
        validate(self.cfg)

    def test_location_language_skills_single_post_one_response(self):
        fields=dict(title="Engineer",company_name="Example",locations="India",skills="SQL",
                    seniority="senior",job_type="full-time",url="https://example.org/a")
        first=dict(id=1,is_blurred=True,_formatted=fields,discovered_on="2026-12-12 07:00:00")
        hits=[first,dict(first,id=2,is_blurred=False),dict(first,id=3,_formatted=dict(fields,url="https://example.org/b"))]
        response=BytesIO(json.dumps({"result":{"results":[{"hits":hits,"nbPages":20}]}}).encode())
        response.status=200
        response.headers=Message()
        response.headers["Content-Type"]="application/json"
        with patch("src.api_client.build_opener") as opener, patch.dict(os.environ,{"SOURCE_TOKEN":"fixture-service-token"}), ReverseBatch() as batch:
            opener.return_value.open.return_value=response
            self.assertEqual(fetch_configured(self.source,self.cfg["safety"],lambda f:project_response(f,self.cfg,batch)),0)
            opener.return_value.open.assert_called_once()
            req=opener.return_value.open.call_args.args[0]
            self.assertEqual((req.get_method(),req.full_url),("POST",SEARCH_API))
            self.assertEqual(req.get_header("Content-type"),"application/json")
            self.assertNotIn(b"fixture-service-token",req.data)
            body=json.loads(req.data)
            self.assertEqual(len(body["requests"]),1)
            params=body["requests"][0]["params"]
            self.assertEqual((params["page"],params["hitsPerPage"],params["skillsOperator"],params["locationMode"]),(0,35,"or","open"))
            self.assertEqual(params["facetFilters"],[["location_filters:India"],["lang:en"],["skills:sql","skills:data analysis","skills:ai/ml"]])
            self.assertEqual([r["url"] for _,r in batch],["https://example.org/b","https://example.org/a"])

    def test_anonymous_search_has_no_session_or_token_even_with_environment_secret(self):
        self.source["authentication_secret_name"]=None
        validate(self.cfg)
        with tempfile.TemporaryDirectory() as d, chdir(d), patch.dict(os.environ,
                {"HAS_SOURCE_CREDENTIAL":"false","SOURCE_TOKEN":"unused-test-secret"},clear=True):
            for mode in ("normal","immediate"):
                self.assertTrue(decide(self.cfg,load(),mode,1000,"1"))
            response=BytesIO(b'{"result":{"results":[{"hits":[]}]}}')
            response.status=200
            response.headers=Message()
            response.headers["Content-Type"]="application/json"
            with patch("src.api_client.build_opener") as opener:
                opener.return_value.open.return_value=response
                result=fetch_configured(self.source,self.cfg["safety"],json.load)
                self.assertEqual(result["result"]["results"][0]["hits"],[])
                opener.return_value.open.assert_called_once()
                req=opener.return_value.open.call_args.args[0]
                self.assertEqual((req.get_method(),req.full_url),("POST",SEARCH_API))
                self.assertIsNone(req.get_header("Authorization"))
                self.assertIsNone(req.get_header("Cookie"))
                self.assertNotIn(b"unused-test-secret",req.data)
                self.assertEqual(json.loads(req.data),search_body(self.source["search_url"]))

    def test_explicit_auth_still_requires_its_secret(self):
        with tempfile.TemporaryDirectory() as d, chdir(d), patch.dict(os.environ,{"HAS_SOURCE_CREDENTIAL":"false"},clear=True):
            state=load()
            for mode in ("normal","immediate"):
                self.assertFalse(decide(self.cfg,state,mode,1000,"1"))
            self.assertIsNone(state["last_attempt"])
            self.assertEqual(state["remotive_attempts"],[])
            with patch("src.api_client.build_opener") as opener, self.assertRaises(SourceAuthenticationError):
                fetch_configured(self.source,self.cfg["safety"],json.load)
            opener.assert_not_called()

    def test_invalid_query_or_conflicting_body(self):
        self.source["request_body"]={"page":3}
        with self.assertRaises(ValueError):
            validate(self.cfg)
        self.source["request_body"]=None
        self.source["search_url"]+="&location=Worldwide"
        with self.assertRaises(ValueError):
            validate(self.cfg)

    def test_manual_search_respects_retry_after(self):
        with tempfile.TemporaryDirectory() as d, chdir(d), patch.dict(os.environ,{"HAS_SOURCE_CREDENTIAL":"true"}):
            state=load()
            state.update(remotive_attempts=[1,101,201,301],source_retry_at=501)
            self.assertFalse(decide(self.cfg,state,"immediate",500,"1"))
            self.assertTrue(decide(self.cfg,state,"immediate",501,"2"))
            self.assertFalse(decide(self.cfg,state,"immediate",502,"2"))

    def test_many_urls_and_repeated_filters(self):
        url=self.source["search_url"]
        urls=[url+"&skillsOperator=or",url]+[url.replace("sql",f"skill{i}") for i in range(40)]
        self.source["search_url"]=urls
        validate(self.cfg)
        body=search_body(urls)
        self.assertEqual(len(body["requests"]),41)
        self.assertEqual(body["requests"][-1]["params"]["facetFilters"][2][0],"skills:skill39")
        self.assertEqual(search_body([url]),search_body(url))

    def test_bad_list_rejected_before_request(self):
        url=self.source["search_url"]
        for value in ([],[url,3],[url,""],[url,"https://example.org"],[url,url+"&lang=en"]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.source["search_url"]=value
                validate(self.cfg)

    def test_combined_search_lifecycle(self):
        from src.main import main
        from src.publisher import publish
        from src.ledger import IST
        from datetime import datetime
        from src import scheduler
        from src.state import write_json
        from pathlib import Path
        import time
        frontend=Path("frontend").resolve()
        a=self.source["search_url"]
        b=a.replace("India","Canada")+"&skillsOperator=and"
        c=a.replace("sql","python")
        self.source["authentication_secret_name"]=None
        self.cfg["extraction"]["previous_clear"]=True

        # Repeated hits must carry the same discovery time across second boundaries.
        discovered=datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S")
        def hit(key):
            fields=dict(title=key,company_name="Example",locations="Worldwide",skills="SQL",
                        seniority="senior",job_type="full-time",url="https://example.org/"+key)
            if key in ("X","Y"):
                fields.update(title="C",url="https://example.org/C?"+("utm_source=other" if key=="X" else "job=2"))
            return dict(id=key,is_blurred=True,_formatted=fields,discovered_on=discovered)

        def run(urls,groups=None):
            self.source["search_url"]=urls
            Path("config.json").write_text(json.dumps(self.cfg))
            if groups is not None:
                state=scheduler.load()
                state.update(outstanding_request=True,last_run="123",last_attempt=int(time.time()))
                write_json(scheduler.PATH,state)
                results=[dict(hits=[hit(k) for k in group]) if group is not None else {"error":"unavailable"} for group in groups]
                response=BytesIO(json.dumps(dict(result=dict(results=results))).encode())
                response.status=200
                response.headers=Message()
                response.headers["Content-Type"]="application/json"
                opener.return_value.open.return_value=response
            opener.reset_mock()
            self.assertFalse(main(live=groups is not None))
            if groups is None:
                opener.return_value.open.assert_not_called()
            else:
                opener.return_value.open.assert_called_once()
                body=json.loads(opener.return_value.open.call_args.args[0].data)
                self.assertEqual(body,search_body(urls))
            return [(r["serial"],r["fields"]["title"]) for r in
                    json.loads(Path("build/records.json").read_text())["live"]["records"]]

        with tempfile.TemporaryDirectory() as tmp, chdir(tmp), patch.dict(os.environ,{"GITHUB_RUN_ID":"123"},clear=True), patch("src.api_client.build_opener") as opener:
            self.assertEqual(run(a,["AB"]),[(1,"B"),(2,"A")])
            self.assertEqual(run([a,b]),[(1,"B"),(2,"A")])
            merged=[(1,"B"),(2,"A"),(3,"D"),(4,"C")]
            self.assertEqual(run([a,b],["ABC","BD"]),merged)
            self.assertEqual(scheduler.load()["ingestion_progress"]["live"]["duplicates"],3)
            publish(frontend=frontend)
            from src.search_status import url_id
            rows=json.loads(Path("dist/records.json").read_text())["live"]["records"]
            self.assertEqual({r["fields"]["title"]:r["origins"] for r in rows},
                             {"A":[url_id(a)],"B":sorted([url_id(a),url_id(b)]),
                              "C":[url_id(a)],"D":[url_id(b)]})
            marks=json.loads(Path("dist/data/status.json").read_text())["search_checks"]
            self.assertEqual(sorted((v["state"],v["hits"]) for v in marks.values()),[("working",2),("working",3)])
            self.assertEqual([r["title"] for r in json.loads(Path("dist/jobs.json").read_text())],[title for _,title in merged])
            self.assertEqual(sum(json.loads(Path("dist/data/dates.json").read_text())["counts"].values()),4)
            self.assertEqual(run([b,a]),merged)
            self.assertEqual(run([b,a,c]),merged)
            self.assertEqual(run([b,a,c],["E"]),merged+[(5,"E")])
            self.assertTrue(scheduler.load()["partial"])
            self.assertEqual(run([b,a,c],["E",None,"C"]),merged+[(5,"E")])
            self.assertTrue(scheduler.load()["partial"])
            self.assertEqual(run([b,a,c],["E","","C"]),[(4,"C"),(5,"E")])
            self.assertFalse(scheduler.load()["partial"])
            self.assertEqual(run([c]),[])
            self.assertEqual(run([c],["C"]),[(4,"C")])

            # Distinct source IDs may carry identical public job details.
            # Keep identity evidence intact while publishing a single representative.
            from src.ledger import Ledger, public_counts
            from contextlib import closing
            run([c,a],["CX","YC"])
            publish(frontend=frontend,destination=Path("combined"))
            root=Path("combined")
            index=json.loads((root/"data/dates.json").read_text())
            with closing(Ledger().sql) as db:
                self.assertEqual(index["counts"],public_counts(db,self.cfg))
            self.assertEqual(sum(index["counts"].values()),2)
            for alias in ("jobs.json","direct-jobs.json"):
                self.assertEqual([r["url"] for r in json.loads((root/alias).read_text())],
                                 ["https://example.org/C","https://example.org/C?job=2"])
            rows=json.loads((root/"records.json").read_text())["live"]["records"]
            self.assertEqual([r["serial_number"] for r in rows],[4,6])
            partition=json.loads((root/"data"/(index["dates"][0]+".json")).read_text())
            self.assertEqual([r["serial_number"] for r in partition["records"]],[4,6])

    def test_exact_match_across_dates_keeps_oldest_active_serial(self):
        from pathlib import Path
        from src.publisher import publish
        frontend=Path("frontend").resolve()
        first=1796169600  # 2 December 2026 UTC
        fields={"title":"Engineer","company":"Example","url":"https://example.org/job"}
        def record(start,day,serial):
            return dict(date=day,serial_number=serial,first_scraped_at=start,
                        expires_at=start+172800,fields=fields)
        source=dict(default_dataset="live",partial=False,last_success=None,
                    saved={"records":[]},live={"records":[record(first+86400,"2026-12-03",1),
                                                          record(first,"2026-12-02",9)]})
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            for age,day,serial in [(86400,"2026-12-02",9),(172800,"2026-12-03",1)]:
                target=Path(str(age))
                publish(frontend=frontend,destination=target,config=self.cfg,source=source,
                        runtime={"consecutive_failures":0},now=first+age)
                self.assertEqual(json.loads((target/"data/dates.json").read_text())["counts"],{day:1})
                rows=json.loads((target/"records.json").read_text())["live"]["records"]
                self.assertEqual([r["serial_number"] for r in rows],[serial])

    def test_first_date_sticks_across_midnight_restart_and_expiry(self):
        from datetime import datetime
        from src import batches, checkpoint
        from src.identity import evidence
        from src.ledger import Ledger
        cfg=self.cfg
        cfg["deduplication"]["allow_expired_jobs_to_reappear"]=False
        start=int(datetime.fromisoformat("2026-12-02T23:59:00+05:30").timestamp())

        def observation(job,identifier):
            fields=dict(title=job,company="Example",url="https://example.org/"+job,
                        discovered_on="2026-12-02 21:00:00")
            return evidence("test",[("job_id",identifier),("application_url",fields["url"])],
                            fields,["title","company"]),fields

        def scrape(seconds,*rows):
            now=start+seconds
            ledger=Ledger()
            try:
                ledger.expire(now)
                with patch("src.batches.time.time",return_value=now):
                    from src.validation import RecordFaults
                    faults=RecordFaults("live")
                    faults.origins=[(f"{seconds:064x}",)]*len(rows)
                    batches.apply(ledger,"live","scope",rows,now,cfg,False,True,ledger.save,faults=faults)
                if seconds==60:
                    self.assertEqual(next(ledger.rows("live"))["origins"],[f"{n:064x}" for n in (0,60)])
                if seconds>=172800:
                    self.assertFalse(ledger.sql.execute("SELECT 1 FROM job_origins WHERE origin=?",(bytes(32),)).fetchone())
                ledger.save()
                checkpoint.verify(ledger.sql)
                return [(r["date"],r["serial"],r["fields"]["title"],r["first_scraped_at"])
                        for r in ledger.rows("live")]
            finally:
                ledger.sql.close()

        a=observation("A",1)
        copy=observation("A",101)
        b=observation("B",2)
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            first=[("2026-12-02",1,"A",start)]
            self.assertEqual(scrape(0,a),first)
            self.assertEqual(scrape(60,a,copy),first)
            second=first+[("2026-12-03",1,"B",start+120)]
            self.assertEqual(scrape(120,copy,b),second)
            third=second+[("2026-12-03",2,"C",start+180)]
            self.assertEqual(scrape(180,a,b,observation("C",3)),third)
            self.assertEqual(scrape(172800,a,copy,observation("A",201)),third[1:])
            self.assertEqual(scrape(259200,a,copy,observation("D",4)),
                             [("2026-12-05",1,"D",start+259200)])

    def test_multi_search_group_isolation_and_reporting(self):
        from src.validation import RecordFaults
        from src.metrics import observations
        from src.summary import outcomes
        from pathlib import Path
        from itertools import permutations
        url=self.source["search_url"]
        self.source["search_url"]=[url,url.replace("sql","aws"),url.replace("sql","python")]
        fields=dict(title="Test",company_name="Example",skills=[],seniority="junior",
                    job_type="full-time",locations="India",url="https://example.org/job")
        hit=dict(is_blurred=True,id=1,_formatted=fields,discovered_on="2026-12-12 07:00:00")
        good=dict(hits=[hit,dict(hit,is_blurred=False),dict(hit,_formatted=dict(fields,url="invalid"))])
        empty=dict(hits=[])
        for bad in (None,{},{"error":"blocked"},{"hits":None},{"hits":{}},{"hits":[hit],"error":"failed"}):
            for groups in permutations((good,empty,bad)):
                pos=groups.index(good)
                with self.subTest(bad=bad,pos=pos), tempfile.TemporaryDirectory() as tmp, \
                     patch.dict(os.environ,{"SCRAPER_METRICS":str(Path(tmp)/"metrics")}), \
                     tempfile.TemporaryFile() as file, ReverseBatch() as batch:
                    file.write(json.dumps(dict(result=dict(results=groups))).encode())
                    faults=RecordFaults("live")
                    self.assertEqual(project_response(file,self.cfg,batch,faults),1)
                    self.assertTrue(faults.incomplete)
                    self.assertEqual(len(batch),1)
                    metrics=observations()
                    self.assertEqual(metrics["search_expected"],3)
                    stats=metrics["search_groups"]
                    self.assertEqual(stats[pos],dict(ok=True,hits=3,valid=1,invalid=1,filtered=1))
                    self.assertFalse(stats[groups.index(bad)]["ok"])
                    self.assertTrue(stats[groups.index(empty)]["ok"])
                    self.assertEqual(outcomes({"PROCESS":"0"},metrics,{},{} )[1],"PARTIAL_SUCCESS")

    def test_search_envelope_must_be_valid(self):
        for raw in (b'[]',b'[null]',b'{"0":{"hits":[]}}',b'[{"hits":[]},{"hits":[]}]',
                    b'[{"hits":[]},{"hits":',b'[{"hits":[],"hits":[]}]'):
            with self.subTest(raw=raw),tempfile.TemporaryFile() as file,ReverseBatch() as batch:
                file.write(b'{"result":{"results":'+raw+b'}}')
                with self.assertRaises(ValueError):
                    project_response(file,self.cfg,batch)

    def test_all_filter_subsets_and_operators(self):
        from itertools import combinations
        base="https://remotive.com/remote-jobs?location=India&lang=en"
        choices={"employment-type=full-time":["job_type:full-time"],
                 "experience=junior%2Csenior":["seniority:junior","seniority:senior"],
                 "industry=IT%2CAI":["industry:IT","industry:AI"]}
        urls=[]
        for size in range(4):
            for subset in combinations(choices,size):
                for skills in ("","&skills=sql,aws&skillsOperator=and","&skills=sql,aws&skillsOperator=or"):
                    url=base+skills+"".join("&"+k for k in subset)
                    urls.append(url)
                    params=search_body(url)["requests"][0]["params"]
                    expected=[["location_filters:India"],["lang:en"]]+[choices[k] for k in subset]
                    if skills:
                        expected+=([["skills:sql"],["skills:aws"]] if skills.endswith("and")
                                   else [["skills:sql","skills:aws"]])
                    self.assertCountEqual(params["facetFilters"],expected)
        self.assertEqual(len(search_body(urls+urls[::-1])["requests"]),24)

    def test_job_page_requires_exact_identity_in_shared_query(self):
        from src.search_status import checks,url_id
        from src.validation import RecordFaults
        job="https://remotive.com/remote/jobs/software-development/software-engineer-1-"
        urls=[job+str(i) for i in (6855025,6855026,6855027)]
        self.source["search_url"]=urls
        validate(self.cfg)
        self.assertEqual(len(search_body(urls)["requests"]),1)
        fields=dict(title="Engineer",company_name="Example",locations="India",skills="SQL",
                    seniority="senior",job_type="full-time",url="https://example.org/a")
        hit=dict(id=6855025,is_blurred=True,_formatted=fields,discovered_on="2026-12-12 07:00:00")
        hits=[hit,dict(hit,id=6855026,is_blurred=False),dict(hit,id=6855027,remotive_com_url=job+"99999")]
        with tempfile.TemporaryFile() as file,ReverseBatch() as batch:
            file.write(json.dumps(dict(result=dict(results=[dict(hits=hits)]))).encode())
            faults=RecordFaults("live")
            project_response(file,self.cfg,batch,faults)
            self.assertEqual(len(batch),1)
            self.assertEqual(faults.origins,[(url_id(urls[0]),)])
            marks=checks(urls,100,faults.search_groups)
            self.assertEqual([marks[url_id(u)]["state"] for u in urls],["working","filtered","empty"])

    def test_missing_and_failed_group_status(self):
        from src.search_status import checks,public_checks,url_id
        a=self.source["search_url"]
        b=a.replace("sql","aws")
        group=dict(ok=True,hits=0,valid=0,invalid=0)
        for groups,states in [([group],["unconfirmed"]*2),([group,dict(ok=False)],["empty","error"]),
                              (None,["limited"]*2),([dict(group,hits=2,valid=1,invalid=1),group],["partial","empty"])]:
            marks=checks([a,b],100,groups,"limited")
            self.assertEqual([marks[url_id(u)]["state"] for u in [a,b]],states)
            marks[url_id(a)]["debug"]="private"
            safe=public_checks([a],dict(search_checks=marks))
            self.assertEqual(list(safe),[url_id(a)])
            self.assertNotIn("debug",safe[url_id(a)])
