import unittest
from unittest.mock import patch
from src.config import load_config, validate
from src.scheduler import decide, finish, load



class Heartbeat(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config("tests/fixtures/remotive-config.json")
        with patch("src.scheduler.PATH") as path:
            path.exists.return_value=False
            self.state=load()
        self.state["remotive_attempts"]=[]
        self.cfg["source"].update(adapter="generic",api_url="https://example.org/jobs")
        self.cfg["scraping"]["enabled"]=True

    def test_interval_failure_no_catchup_and_breaker(self):
        for i in range(3):
            now=i*10800+100
            self.assertTrue(decide(self.cfg,self.state,"normal",now,str(i)))
            finish(self.cfg,self.state,False,now)
            self.assertFalse(decide(self.cfg,self.state,"normal",now+1,"other"))
        self.assertEqual(self.state["circuit"],"open")
        self.assertFalse(decide(self.cfg,self.state,"immediate",now+2,"extra"))
        self.assertTrue(decide(self.cfg,self.state,"normal",now+100000,"delayed"))
        finish(self.cfg,self.state,True,now+100000)
        self.assertFalse(decide(self.cfg,self.state,"normal",now+100001,"later"))

    def test_disabled_empty_and_manual(self):
        self.cfg["scraping"]["enabled"]=False
        self.cfg["source"]["api_url"]=""
        validate(self.cfg)
        for mode in ("immediate","normal","recovery","cleanup","publication","test","validate"):
            self.assertFalse(decide(self.cfg,self.state,mode,100,"manual"))
        self.cfg["scraping"]["enabled"]=True
        with self.assertRaises(ValueError):validate(self.cfg)

    def test_retry_after_survives_manual_requests_and_disabled_breaker(self):
        self.cfg["circuit_breaker"]["enabled"]=False
        finish(self.cfg,self.state,False,100,retry_at=90000)
        self.assertFalse(decide(self.cfg,self.state,"immediate",89999,"manual"))
        self.assertTrue(decide(self.cfg,self.state,"immediate",90000,"manual"))

    def test_initial_delay_and_crash(self):
        self.cfg["scraping"]["run_on_initial_setup"]=False
        self.assertFalse(decide(self.cfg,self.state,"normal",0,"one"))
        self.assertTrue(decide(self.cfg,self.state,"immediate",5,"two"))
        self.assertFalse(decide(self.cfg,self.state,"normal",6,"three"))
        self.assertEqual(self.state["consecutive_failures"],1)

    def test_validation_and_generic_identity(self):
        self.cfg["scraping"]["interval_minutes"]=31
        with self.assertRaises(ValueError):validate(self.cfg)
        self.cfg["scraping"]["interval_minutes"]=30
        self.cfg["safety"]["tls_verification"]=False
        with self.assertRaises(ValueError):validate(self.cfg)

    def test_pending_publication_precedes_fetch_and_unchanged_site_is_skipped(self):
        import os
        import tempfile
        from pathlib import Path
        from src.scheduler import publication
        original=Path.cwd()
        with tempfile.TemporaryDirectory() as temp:
            try:
                os.chdir(temp)
                Path("dist").mkdir()
                Path("dist/index.html").write_text("first")
                self.assertTrue(publication(self.cfg,self.state,"normal",100))
                self.assertFalse(decide(self.cfg,self.state,"immediate",101,"run"))
                self.state["published_digest"]=self.state["pending_digest"]
                self.assertFalse(publication(self.cfg,self.state,"cleanup",102))
                self.assertFalse(publication(self.cfg,self.state,"publication",102))
                Path("dist/index.html").write_text("changed")
                self.assertTrue(publication(self.cfg,self.state,"normal",103))
                self.state["publication_failures"]=4
                self.state["publication_after"]=10000
                self.assertFalse(publication(self.cfg,self.state,"normal",9999))
                self.assertFalse(publication(self.cfg,self.state,"normal",10000))
                self.assertTrue(publication(self.cfg,self.state,"publication",10000))
                self.state["publication_failures"]=1
                self.assertTrue(publication(self.cfg,self.state,"recovery",10000))
                self.cfg["publishing"]["enabled"]=False
                self.assertFalse(publication(self.cfg,self.state,"publication",10000))
            finally:
                os.chdir(original)
