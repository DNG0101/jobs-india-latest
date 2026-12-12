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
