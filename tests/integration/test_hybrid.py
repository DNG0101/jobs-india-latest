import unittest
import tempfile
from contextlib import chdir
from src import scheduler
from src.config import load_config
from src.validation import scheduler_state


class Hybrid(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config("tests/fixtures/remotive-config.json")
        self.cfg["scraping"].update(enabled=True,interval_minutes=180)
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            self.state=scheduler.load()
        self.state.update(remotive_attempts=[100,200,300,400],last_attempt=400,last_run="previous")

    def admit(self,now,mode="immediate",run="manual"):
        return scheduler.decide(self.cfg,self.state,mode,now,run)

    def test_manual_full_daily_budget_and_interval(self):
        self.assertFalse(self.admit(459))
        self.assertTrue(self.admit(460))
        self.assertEqual(self.state["remotive_attempts"],[200,300,400,460])
        self.assertEqual(self.state["next_eligible"],86600)
        scheduler.finish(self.cfg,self.state,True,461)
        scheduler_state(self.state)
        self.assertFalse(self.admit(600))
        self.assertFalse(self.admit(86599,"normal","clock"))
        self.assertTrue(self.admit(86600,"normal","clock"))

    def test_server_cooldown_wins(self):
        self.state["source_retry_at"]=1000
        self.assertFalse(self.admit(999))
        self.assertEqual(self.state["remotive_attempts"],[100,200,300,400])
        self.assertTrue(self.admit(1000))

    def test_nonpublic_endpoint_retains_original_budget(self):
        self.cfg["source"]["api_url"]="https://remotive.com/other"
        self.assertFalse(self.admit(900))

    def test_repeated_new_manual_runs_keep_bounded_history(self):
        for t in range(500,1200,100):
            self.assertTrue(self.admit(t,run=str(t)))
            scheduler.finish(self.cfg,self.state,True,t+1)
            scheduler_state(self.state)
        self.assertEqual(self.state["remotive_attempts"],[800,900,1000,1100])

    def test_scheduled_check_slots_and_rolling_limit(self):
        from unittest.mock import patch
        self.cfg["scraping"].update(eligibility_minutes=60,interval_minutes=30,maximum_automatic_per_day=2)
        self.state["remotive_attempts"]=[]
        with patch.dict("os.environ",{"GITHUB_EVENT_NAME":"schedule"}):
            self.assertTrue(self.admit(4000,"normal","a"))
            scheduler.finish(self.cfg,self.state,True,4001)
            self.assertFalse(self.admit(6000,"normal","b"))
            self.assertTrue(self.admit(7600,"normal","c"))
            scheduler.finish(self.cfg,self.state,True,7601)
            self.assertFalse(self.admit(11200,"normal","d"))
            self.assertTrue(self.admit(90400,"normal","e"))

    def test_direct_search_budget_can_exceed_four(self):
        from src.remotive import SEARCH_API
        self.cfg["source"].update(adapter="direct_jobs",method="POST",api_url=SEARCH_API)
        self.cfg["scraping"]["maximum_automatic_per_day"]=5
        self.assertTrue(self.admit(12000,"normal","fifth"))
        scheduler.finish(self.cfg,self.state,True,12001)
        scheduler_state(self.state)
        self.assertFalse(self.admit(24000,"normal","sixth"))
